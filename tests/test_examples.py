import hashlib
import json
from pathlib import Path
from urllib.parse import urlparse

import pytest
from PIL import Image

ROOT = Path(__file__).parents[1] / "src/look_here/static/examples"
EXAMPLES = json.loads((ROOT / "examples.json").read_text())


@pytest.mark.parametrize("example", EXAMPLES, ids=lambda item: item["id"])
def test_bundled_examples_have_public_provenance_and_valid_eye_presets(example):
    assert example["license"] == "CC0-1.0"
    assert urlparse(example["source"]).hostname == "commons.wikimedia.org"
    assert urlparse(example["download_url"]).hostname == "upload.wikimedia.org"
    assert example["author"]
    photo = ROOT / example["file"]
    assert hashlib.sha256(photo.read_bytes()).hexdigest() == example["sha256"]
    with Image.open(photo) as image:
        assert image.format == "JPEG"
        assert image.size == (example["width"], example["height"])
        assert max(image.size) <= 1200
        assert not image.getexif()
    assert len(example["eyes"]) == 2
    assert all(0 <= coordinate <= 1 for point in example["eyes"] for coordinate in point)
