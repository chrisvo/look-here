import io
import json
import threading
import time

import numpy as np
import pytest
from fastapi.testclient import TestClient
from PIL import Image

from look_here.app import app
from look_here.images import EyeSelection, blend_eyes, eye_mask, face_crop, open_photo, png_bytes
from look_here.model import GazeCorrector, ModelUnavailable, camera_reference


class SolidCorrector:
    pipeline = None

    def correct(self, crop, **kwargs):
        return Image.new("RGB", crop.size, (24, 180, 90))


@pytest.fixture
def client(monkeypatch):
    monkeypatch.setitem(app.state._state, "corrector", SolidCorrector())
    with TestClient(app) as client:
        yield client


@pytest.fixture
def photo():
    # Vary every pixel so accidental resizing or copying the wrong region is visible.
    rng = np.random.default_rng(12)
    return Image.fromarray(rng.integers(0, 256, (480, 640, 3), dtype=np.uint8))


def request_correction(client, photo, eyes=((.36, .38), (.64, .42))):
    response = client.post("/api/jobs", files={"photo": ("photo.png", png_bytes(photo), "image/png")},
                           data={"selection": json.dumps({"eyes": eyes})})
    return finished_result(client, response)


def finished_result(client, response):
    if response.status_code != 202:
        return response
    job_id = response.json()["id"]
    for _ in range(300):
        status = client.get(f"/api/jobs/{job_id}").json()["status"]
        if status in {"done", "failed", "cancelled"}:
            return client.get(f"/api/jobs/{job_id}/result")
        time.sleep(.01)
    raise AssertionError("Correction did not finish")


@pytest.mark.parametrize("points", [((.36, .38), (.64, .42)), ((.64, .42), (.36, .38)),
                                    ((.04, .07), (.25, .12)), ((.5, .2), (.5, .7))])
def test_only_selected_eyes_change(photo, points):
    selection = EyeSelection(points)
    crop, box = face_crop(photo, selection)
    result = blend_eyes(photo, Image.new("RGB", crop.size, "red"), selection, box)
    mask = np.zeros((photo.height, photo.width), dtype=np.float32)
    x0, y0, x1, y1 = box
    mask[y0:y1, x0:x1] = eye_mask(photo.size, selection, box)
    before, after = np.asarray(photo), np.asarray(result)
    assert result.size == photo.size
    assert np.array_equal(before[mask == 0], after[mask == 0])
    assert np.any(before[mask > 0] != after[mask > 0])


def test_alpha_is_preserved(photo):
    photo = photo.convert("RGBA")
    photo.putalpha(Image.linear_gradient("L").resize(photo.size))
    selection = EyeSelection(((.36, .38), (.64, .42)))
    crop, box = face_crop(photo, selection)
    result = blend_eyes(photo, Image.new("RGB", crop.size, "red"), selection, box)
    assert np.array_equal(np.asarray(photo)[..., 3], np.asarray(result)[..., 3])


def test_exif_orientation_matches_display():
    photo = Image.new("RGB", (120, 80), "white")
    exif = photo.getexif()
    exif[274] = 6
    output = io.BytesIO()
    photo.save(output, format="JPEG", exif=exif)
    assert open_photo(output.getvalue()).size == (80, 120)


def test_palette_png_transparency_is_preserved():
    photo = Image.new("P", (32, 32), 0)
    photo.info["transparency"] = 0
    decoded = open_photo(png_bytes(photo))
    assert decoded.mode == "RGBA"
    assert decoded.getpixel((0, 0))[3] == 0


def test_complete_api_exports_full_resolution_png(client, photo):
    response = request_correction(client, photo)
    assert response.status_code == 200, response.text[:200] if response.status_code != 200 else ""
    assert response.headers["content-type"] == "image/png"
    assert response.headers["cache-control"] == "no-store"
    result = Image.open(io.BytesIO(response.content))
    assert result.size == photo.size
    assert result.getpixel((0, 0)) == photo.getpixel((0, 0))
    assert result.getpixel((230, 182)) == (24, 180, 90)


@pytest.mark.parametrize("eyes", [[], [[.3, .4]], [[-1, .4], [.7, .4]],
                                  [[.3, .4], [1.01, .4]], [[float("nan"), .4], [.7, .4]],
                                  [[.3, .4], [.3, .4]], [[.3, .4], [.301, .4]]])
def test_invalid_selection_is_rejected(client, photo, eyes):
    assert request_correction(client, photo, eyes).status_code == 422


def test_bad_upload_is_rejected(client):
    response = client.post("/api/jobs", files={"photo": ("bad.png", b"not a photo")},
                           data={"selection": '{"eyes":[[0.3,0.4],[0.7,0.4]]}'})
    assert response.status_code == 422


def test_unavailable_model_is_actionable_and_retryable(client, photo, monkeypatch):
    class Unavailable(SolidCorrector):
        def correct(self, crop, **kwargs):
            raise ModelUnavailable("Check the GPU driver.")
    monkeypatch.setitem(app.state._state, "corrector", Unavailable())
    response = request_correction(client, photo)
    assert response.status_code == 503
    assert response.json()["detail"] == "Check the GPU driver."
    assert client.get("/api/queue").json()["running"] is None


def test_queue_accepts_waiting_jobs_and_clears_only_waiting(client, photo, monkeypatch):
    entered, release = threading.Event(), threading.Event()
    calls = []
    class Blocked(SolidCorrector):
        def correct(self, crop, **kwargs):
            calls.append(1)
            entered.set()
            assert release.wait(timeout=5)
            return super().correct(crop, **kwargs)
    monkeypatch.setitem(app.state._state, "corrector", Blocked())
    def submit():
        return client.post("/api/jobs", files={"photo": ("photo.png", png_bytes(photo))},
                           data={"selection": '{"eyes":[[0.36,0.38],[0.64,0.42]]}'})
    first = submit()
    assert first.status_code == 202
    assert entered.wait(timeout=2)
    try:
        second, third = submit(), submit()
        assert second.status_code == third.status_code == 202
        public = client.get("/api/queue").json()
        assert public["running"]["number"] == first.json()["number"]
        assert [job["position"] for job in public["waiting"]] == [1, 2]
        assert "id" not in public["running"]
        assert client.delete("/api/queue").json() == {"cleared": 2}
        assert client.get("/api/queue").json()["waiting"] == []
        assert client.get(f'/api/jobs/{second.json()["id"]}').json()["status"] == "cancelled"
        assert client.get(f'/api/jobs/{first.json()["id"]}').json()["status"] == "running"
    finally:
        release.set()
    assert finished_result(client, first).status_code == 200
    assert len(calls) == 1


def test_missing_dependencies_are_reported_without_importing_torch(client, photo, monkeypatch):
    monkeypatch.setitem(app.state._state, "corrector", GazeCorrector())
    monkeypatch.setattr("look_here.model.dependencies_installed", lambda: False)
    response = request_correction(client, photo)
    assert response.status_code == 503
    assert "uv run --extra model look-here" in response.json()["detail"]


def test_camera_reference_matches_training_geometry():
    reference = camera_reference()
    assert reference.size == (1024, 1024)
    assert reference.getpixel((512, 512)) == (255, 0, 0)
    assert reference.getpixel((222, 222)) == (0, 0, 0)
    assert reference.getpixel((228, 228)) == (255, 255, 255)
    assert reference.getpixel((0, 0)) == (255, 255, 255)


def test_target_reference_moves_without_leaving_the_center_dot():
    reference = camera_reference(.65, .35)
    assert reference.getpixel((666, 358)) == (255, 0, 0)
    assert reference.getpixel((512, 512)) == (255, 255, 255)


def test_gaze_target_and_seed_reach_the_model(client, photo, monkeypatch):
    calls = []
    class RecordingCorrector(SolidCorrector):
        def correct(self, crop, **kwargs):
            calls.append(kwargs)
            return super().correct(crop, **kwargs)
    monkeypatch.setitem(app.state._state, "corrector", RecordingCorrector())
    response = client.post("/api/jobs", files={"photo": ("photo.png", png_bytes(photo))},
                           data={"selection": json.dumps({"eyes": [[.36,.38],[.64,.42]],
                                                          "target": [.53,.47], "seed": 123})})
    assert finished_result(client, response).status_code == 200
    assert [{key: value for key, value in call.items() if key != "on_progress"} for call in calls] == [{"target": (.53,.47), "seed": 123}]


@pytest.mark.parametrize("overrides", [{"target": [-.1,.5]}, {"target": [.5,float('nan')]},
                                       {"seed": -1}, {"seed": 2**32}, {"seed": 3.5}])
def test_invalid_gaze_controls_are_rejected(client, photo, overrides):
    response = client.post("/api/jobs", files={"photo": ("photo.png", png_bytes(photo))},
                           data={"selection": json.dumps({"eyes": [[.36,.38],[.64,.42]], **overrides})})
    assert response.status_code == 422
