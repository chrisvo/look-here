"""Run a real correction and verify original pixels outside the eye selections.

Usage: uv run --extra model python scripts/verify_model.py photo.jpg \
    --eyes 0.35,0.4 0.65,0.4

Review artifacts/model/corrected.png to judge eye contact and visual quality.
"""

import argparse
import io
import json
import time
from pathlib import Path

import numpy as np
from fastapi.testclient import TestClient
from PIL import Image

from look_here.app import app
from look_here.images import EyeSelection, eye_mask, face_crop, open_photo


def run():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("photo", type=Path)
    parser.add_argument("--eyes", nargs=2, required=True, help="Two normalized x,y centers")
    parser.add_argument("--target", default="0.5,0.5", help="Normalized gaze reference x,y")
    parser.add_argument("--seed", type=int, default=23, help="Keep fixed when comparing gaze targets")
    args = parser.parse_args()
    points = tuple(tuple(map(float, point.split(","))) for point in args.eyes)
    target = tuple(map(float, args.target.split(",")))
    data = args.photo.read_bytes()
    source = open_photo(data)
    started = time.perf_counter()
    with TestClient(app) as client:
        response = client.post("/api/jobs", files={"photo": (args.photo.name, data)},
                               data={"selection": json.dumps({"eyes": points, "target": target, "seed": args.seed})})
        if response.status_code == 202:
            job_id = response.json()["id"]
            while client.get(f"/api/jobs/{job_id}").json()["status"] in {"queued", "running"}:
                time.sleep(.5)
            response = client.get(f"/api/jobs/{job_id}/result")
    if response.status_code != 200:
        raise RuntimeError(f"Correction returned {response.status_code}: {response.text}")
    result = Image.open(io.BytesIO(response.content))
    selection = EyeSelection(points)
    crop, box = face_crop(source, selection)
    mask = np.zeros((source.height, source.width), dtype=np.float32)
    x0, y0, x1, y1 = box
    mask[y0:y1, x0:x1] = eye_mask(source.size, selection, box)
    before, after = np.asarray(source), np.asarray(result)
    assert result.size == source.size
    assert np.array_equal(before[mask == 0], after[mask == 0])
    changed_pixels = int(np.count_nonzero(np.any(before != after, axis=2)))
    assert changed_pixels > 0, "The model did not change any pixels"
    output = Path("artifacts/model")
    output.mkdir(parents=True, exist_ok=True)
    (output / "corrected.png").write_bytes(response.content)
    source.save(output / "original.png")
    crop.save(output / "before-crop.png")
    result.crop(box).save(output / "after-crop.png")
    report = {"size": result.size, "changed_pixels": changed_pixels, "target": target, "seed": args.seed,
              "outside_selection_changed_pixels": 0, "elapsed_seconds": round(time.perf_counter() - started, 1)}
    (output / "report.json").write_text(json.dumps(report, indent=2) + "\n")
    print(json.dumps(report))


if __name__ == "__main__":
    run()
