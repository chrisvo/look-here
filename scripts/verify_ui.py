"""Exercise the real editor with a deterministic test model, not a gaze model.

Run: uv run --with playwright python scripts/verify_ui.py
Uses an existing Chrome/Chromium installation. No model download or GPU needed.
"""

import json
import shutil
import socket
import threading
import time
from pathlib import Path

import numpy as np
import httpx
import uvicorn
from PIL import Image, ImageDraw
from playwright.sync_api import sync_playwright

from look_here.app import app
from look_here.images import EyeSelection, eye_mask, face_crop

ARTIFACTS = Path("artifacts/ui")


class TestCorrector:
    pipeline = None

    def __init__(self):
        self.calls = []

    def correct(self, crop, **kwargs):
        self.calls.append({key: value for key, value in kwargs.items() if key != "on_progress"})
        result = Image.new("RGB", crop.size, (24, 180, 90))
        painter = ImageDraw.Draw(result)
        for fraction in (.3573, .6573):
            x, y = round(crop.width * fraction), round(crop.height * .4)
            painter.ellipse((x-2,y-2,x+2,y+2), fill=(5,5,5))
        return result


def run():
    ARTIFACTS.mkdir(parents=True, exist_ok=True)
    source = Image.new("RGB", (960, 640), (180, 160, 140))
    source_path = ARTIFACTS / "input.png"
    source.save(source_path)
    app.state.corrector = TestCorrector()
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
    server = uvicorn.Server(uvicorn.Config(app, host="127.0.0.1", port=port, log_level="error"))
    thread = threading.Thread(target=server.run, daemon=True)
    thread.start()
    for _ in range(100):
        if server.started:
            break
        time.sleep(.05)
    assert server.started, "Test server did not start"
    try:
        with sync_playwright() as playwright:
            executable = shutil.which("google-chrome") or shutil.which("chromium")
            browser = playwright.chromium.launch(executable_path=executable, headless=True)
            page = browser.new_page(viewport={"width": 1280, "height": 1000})
            errors = []
            page.on("pageerror", lambda error: errors.append(str(error)))
            page.goto(f"http://127.0.0.1:{port}")
            page.get_by_role("button", name="Choose a photo").wait_for()
            page.screenshot(path=str(ARTIFACTS / "empty.png"), full_page=True)
            examples = json.loads((Path(__file__).parents[1] / "src/look_here/static/examples/examples.json").read_text())
            for example in examples:
                page.get_by_role("button", name=f"Try {example['label'].lower()}", exact=True).click()
                page.wait_for_function("size => { const photo = document.getElementById('photo'); return photo.width === size[0] && photo.height === size[1] && !document.getElementById('correct').disabled; }", arg=[example["width"], example["height"]])
                page.get_by_text("2 of 2 eyes selected").wait_for()
                assert page.get_by_role("button", name="Look at camera", exact=True).is_enabled()
                assert page.locator("#photo").evaluate("el => [el.width, el.height]") == [example["width"], example["height"]]
            page.screenshot(path=str(ARTIFACTS / "example-loaded.png"), full_page=True)
            page.locator("#file-input").set_input_files(source_path)
            photo = page.locator("#photo")
            photo.wait_for(state="visible")
            page.screenshot(path=str(ARTIFACTS / "uploaded.png"), full_page=True)
            fit_box = photo.bounding_box()
            photo.focus()
            for _ in range(7):
                photo.press("+")
            assert page.locator("#zoom-level").inner_text() == "800%"
            assert page.get_by_role("button", name="Zoom in", exact=True).is_disabled()
            photo.press("0")
            page.get_by_role("button", name="Zoom in", exact=True).click()
            page.get_by_role("button", name="Zoom in", exact=True).click()
            assert page.locator("#zoom-level").inner_text() == "225%"
            assert abs(photo.bounding_box()["width"] / fit_box["width"] - 2.25) < .01
            page.screenshot(path=str(ARTIFACTS / "zoomed.png"), full_page=True)
            page.get_by_role("button", name="Move photo", exact=True).click()
            frame = page.locator("#photo-viewport").bounding_box()
            previous_scroll = page.locator("#photo-viewport").evaluate("el => el.scrollLeft")
            page.mouse.move(frame["x"] + frame["width"] / 2, frame["y"] + 120)
            page.mouse.down()
            page.mouse.move(frame["x"] + frame["width"] / 2 - 60, frame["y"] + 80, steps=4)
            page.mouse.up()
            assert page.locator("#photo-viewport").evaluate("el => el.scrollLeft") > previous_scroll + 50
            assert page.locator("#selection-count").inner_text() == "0 of 2 eyes selected"
            page.get_by_role("button", name="Move photo", exact=True).click()
            box = photo.bounding_box()
            for x in (.35, .65):
                page.mouse.click(box["x"] + box["width"] * x, box["y"] + box["height"] * .4)
                page.screenshot(path=str(ARTIFACTS / f"selected-{x}.png"), full_page=True)
            assert page.locator("#selection-count").inner_text() == "2 of 2 eyes selected"
            assert page.get_by_role("button", name="Look at camera").is_enabled()

            # A dragged marker moves the actual selection, rather than adding a third.
            page.mouse.move(box["x"] + box["width"] * .35, box["y"] + box["height"] * .4)
            page.mouse.down()
            page.mouse.move(box["x"] + box["width"] * .36, box["y"] + box["height"] * .4, steps=3)
            page.mouse.up()
            assert page.locator("#selection-count").inner_text() == "2 of 2 eyes selected"
            page.mouse.move(box["x"] + box["width"] * .36, box["y"] + box["height"] * .4)
            page.mouse.down()
            page.mouse.move(box["x"] + box["width"] * .35, box["y"] + box["height"] * .4, steps=3)
            page.mouse.up()

            page.get_by_role("button", name="Fit", exact=True).click()
            assert page.locator("#zoom-level").inner_text() == "100%"
            assert abs(photo.bounding_box()["width"] - fit_box["width"]) < 1
            page.get_by_role("button", name="Look at camera").click()
            page.get_by_role("link", name="Download photo").wait_for()
            page.screenshot(path=str(ARTIFACTS / "corrected.png"), full_page=True)
            pixel = "Array.from(document.getElementById('photo').getContext('2d').getImageData(336,256,1,1).data).slice(0,3)"
            assert page.evaluate(pixel) == [24, 180, 90]
            page.get_by_role("button", name="Zoom in", exact=True).click()
            assert page.locator("#zoom-level").inner_text() == "150%"
            page.get_by_role("button", name="Show original").click()
            assert page.evaluate(pixel) == [180, 160, 140]
            page.get_by_role("button", name="Show correction").click()
            with page.expect_download() as download_info:
                page.get_by_role("link", name="Download photo").click()
            output = ARTIFACTS / "download.png"
            download_info.value.save_as(output)
            result = Image.open(output)
            assert result.size == source.size
            selection = EyeSelection(((.35, .4), (.65, .4)))
            _, crop_box = face_crop(source, selection)
            x0, y0, x1, y1 = crop_box
            mask = np.zeros((640, 960), dtype=np.float32)
            mask[y0:y1, x0:x1] = eye_mask(source.size, selection, crop_box)
            assert np.array_equal(np.asarray(source)[mask == 0], np.asarray(result)[mask == 0])

            # The corrected eye moves immediately under the pointer without inference.
            calls_before_drag = len(app.state.corrector.calls)
            page.screenshot(path=str(ARTIFACTS / "before-eye-drag.png"), full_page=True)
            box = photo.bounding_box()
            page.mouse.move(box["x"] + box["width"] * 343/960, box["y"] + box["height"] * .4)
            page.mouse.down()
            page.mouse.move(box["x"] + box["width"] * 355/960, box["y"] + box["height"] * .4, steps=4)
            moved_pixel = "document.getElementById('photo').getContext('2d').getImageData(355,256,1,1).data[0]"
            page.wait_for_function(moved_pixel + " < 20")
            right_pixel = "document.getElementById('photo').getContext('2d').getImageData(643,256,1,1).data[0]"
            assert page.evaluate(right_pixel) < 20
            assert len(app.state.corrector.calls) == calls_before_drag
            page.screenshot(path=str(ARTIFACTS / "dragging-eye.png"), full_page=True)
            page.mouse.up()
            page.get_by_role("button", name="Undo drag", exact=True).wait_for()
            page.wait_for_function("!document.getElementById('undo-drag').disabled")
            with page.expect_download() as manual_download:
                page.get_by_role("link", name="Download photo").click()
            manual_path = ARTIFACTS / "manual-drag.png"
            manual_download.value.save_as(manual_path)
            manual = np.asarray(Image.open(manual_path).convert("RGB"))
            baseline = np.asarray(result.convert("RGB"))
            assert np.any(manual != baseline)
            assert np.array_equal(manual[mask == 0], baseline[mask == 0])
            assert manual.shape == baseline.shape
            assert len(app.state.corrector.calls) == calls_before_drag
            page.get_by_role("button", name="Undo drag", exact=True).click()
            page.get_by_role("button", name="Undo drag", exact=True).wait_for(state="hidden")
            assert page.evaluate(moved_pixel) == 24
            assert page.evaluate(right_pixel) == 24
            assert len(app.state.corrector.calls) == calls_before_drag

            # Independent adjustments remain available for an existing mismatch.
            page.locator("#fine-tune summary").click()
            page.get_by_role("checkbox", name="Move both eyes together when dragging").uncheck()
            box = photo.bounding_box()
            page.screenshot(path=str(ARTIFACTS / "before-independent-drag.png"), full_page=True)
            page.mouse.move(box["x"] + box["width"] * 343/960, box["y"] + box["height"] * .4)
            page.mouse.down()
            page.mouse.move(box["x"] + box["width"] * 355/960, box["y"] + box["height"] * .4, steps=3)
            page.wait_for_function(moved_pixel + " < 20")
            assert page.evaluate(right_pixel) == 24
            page.mouse.up()
            page.wait_for_function("!document.getElementById('undo-drag').hidden && !document.getElementById('undo-drag').disabled")
            page.get_by_role("button", name="Undo drag", exact=True).click()
            page.get_by_role("button", name="Undo drag", exact=True).wait_for(state="hidden")
            page.get_by_role("checkbox", name="Move both eyes together when dragging").check()
            page.locator("#fine-tune summary").click()

            # Escape cancels an in-progress warp rather than exporting it.
            box = photo.bounding_box()
            page.screenshot(path=str(ARTIFACTS / "before-cancel.png"), full_page=True)
            page.mouse.move(box["x"] + box["width"] * 343/960, box["y"] + box["height"] * .4)
            page.mouse.down()
            page.mouse.move(box["x"] + box["width"] * 355/960, box["y"] + box["height"] * .4, steps=3)
            page.wait_for_function(moved_pixel + " < 20")
            page.keyboard.press("Escape")
            page.mouse.up()
            assert page.evaluate(moved_pixel) == 24
            assert page.get_by_role("button", name="Undo drag", exact=True).is_hidden()
            assert len(app.state.corrector.calls) == calls_before_drag

            # Nudges retain the seed for a meaningful comparison. Retry varies it.
            first = app.state.corrector.calls[-1]
            page.locator("#fine-tune summary").click()
            page.get_by_role("slider", name="Nudge gaze up or down").fill("-0.03")
            page.get_by_role("button", name="Update gaze", exact=True).click()
            page.get_by_role("button", name="Try again", exact=True).wait_for()
            adjusted = app.state.corrector.calls[-1]
            assert adjusted == {"target": (.5,.47), "seed": first["seed"]}
            page.get_by_role("button", name="Try again", exact=True).click()
            page.get_by_role("link", name="Download photo").wait_for()
            retried = app.state.corrector.calls[-1]
            assert retried["target"] == adjusted["target"]
            assert retried["seed"] != adjusted["seed"]

            # Error recovery and keyboard placement in a narrow viewport.
            page.set_viewport_size({"width": 390, "height": 844})
            page.locator("#file-input").set_input_files(source_path)
            page.get_by_text("0 of 2 eyes selected").wait_for()
            assert page.locator("#zoom-level").inner_text() == "100%"
            assert page.locator("#gaze-y").input_value() == "0"
            photo.focus()
            photo.press("+")
            assert page.locator("#zoom-level").inner_text() == "150%"
            photo.press("0")
            assert page.locator("#zoom-level").inner_text() == "100%"
            photo.press("Enter")
            photo.press("Enter")
            page.get_by_text("2 of 2 eyes selected").wait_for()
            page.get_by_role("button", name="Reselect eyes").click()
            assert page.locator("#selection-count").inner_text() == "0 of 2 eyes selected"
            page.screenshot(path=str(ARTIFACTS / "mobile.png"), full_page=True)
            assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")

            page.route("**/api/jobs", lambda route: route.fulfill(status=503, content_type="application/json", body=json.dumps({"detail": "The GPU is unavailable."})))
            photo.focus()
            photo.press("Enter")
            photo.press("Enter")
            page.get_by_role("button", name="Look at camera").click()
            page.get_by_role("alert").wait_for()
            assert page.get_by_role("alert").inner_text() == "The GPU is unavailable."
            assert page.get_by_role("button", name="Look at camera").is_enabled()
            assert not errors, errors

            # A second client waits visibly; clearing removes waiting work only.
            page.unroute("**/api/jobs")
            entered, release = threading.Event(), threading.Event()
            class BlockedCorrector(TestCorrector):
                def correct(self, crop, **kwargs):
                    kwargs["on_progress"]("Generating", 2, 4)
                    entered.set()
                    assert release.wait(20), "Queue test was not released"
                    return super().correct(crop, **kwargs)
            app.state.corrector = BlockedCorrector()
            with httpx.Client(base_url=f"http://127.0.0.1:{port}", trust_env=False) as client:
                def submit_other():
                    return client.post("/api/jobs", files={"photo": ("private-photo.png", source_path.read_bytes())},
                                       data={"selection": '{"eyes":[[0.35,0.4],[0.65,0.4]]}'}).json()
                first_job = submit_other()
                assert entered.wait(2)
                try:
                    page.locator("#file-input").set_input_files(source_path)
                    page.get_by_text("0 of 2 eyes selected").wait_for()
                    photo.focus()
                    photo.press("Enter")
                    photo.press("Enter")
                    page.get_by_role("button", name="Look at camera", exact=True).click()
                    page.wait_for_function("document.getElementById('job-message').textContent.includes('position 1')")
                    third_job = submit_other()
                    assert len(client.get("/api/queue").json()["waiting"]) == 2
                    page.wait_for_function("!document.getElementById('clear-queue').disabled")
                    page.screenshot(path=str(ARTIFACTS / "queue-waiting.png"), full_page=True)
                    page.get_by_role("button", name="Clear waiting", exact=True).click()
                    page.get_by_role("alert").wait_for()
                    assert "cancelled" in page.get_by_role("alert").inner_text()
                    queue = client.get("/api/queue").json()
                    assert queue["waiting"] == []
                    assert queue["running"]["number"] == first_job["number"]
                    assert client.get(f'/api/jobs/{third_job["id"]}').json()["status"] == "cancelled"
                    page.screenshot(path=str(ARTIFACTS / "queue-cleared.png"), full_page=True)
                finally:
                    release.set()
                for _ in range(100):
                    if client.get(f'/api/jobs/{first_job["id"]}').json()["status"] == "done":
                        break
                    time.sleep(.01)
                assert client.get(f'/api/jobs/{first_job["id"]}/result').status_code == 200
            browser.close()
            print("PASS: queued corrections, clear-waiting with active job preserved, zoom, manual dragging, full-resolution export, unchanged exterior, undo, gaze nudges, and error recovery.")
            print("The UI check uses a test model. It does not verify AI gaze quality.")
    finally:
        server.should_exit = True
        thread.join(timeout=5)


if __name__ == "__main__":
    run()
