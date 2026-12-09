"""Rebuild bundled CC0 example photos from their recorded public sources."""

import hashlib
import io
import json
import urllib.request
from pathlib import Path

from PIL import Image, ImageOps

ROOT = Path(__file__).resolve().parents[1] / "src/look_here/static/examples"


def main():
    manifest = ROOT / "examples.json"
    examples = json.loads(manifest.read_text())
    for example in examples:
        request = urllib.request.Request(example["download_url"], headers={
            "User-Agent": "LookHere/0.1 (https://github.com/chrisvo/look-here)",
        })
        with urllib.request.urlopen(request, timeout=30) as response:
            original = response.read()
        if hashlib.sha256(original).hexdigest() != example["source_sha256"]:
            raise ValueError(f"The public source changed: {example['file']}. Review its provenance before updating it.")
        with Image.open(io.BytesIO(original)) as image:
            image = ImageOps.exif_transpose(image).convert("RGB")
            image.thumbnail((1200, 1200), Image.Resampling.LANCZOS)
            output = ROOT / example["file"]
            image.save(output, format="JPEG", quality=90, optimize=True)
            example.update(width=image.width, height=image.height,
                           sha256=hashlib.sha256(output.read_bytes()).hexdigest())
        print(f"Updated {example['file']}")
    manifest.write_text(json.dumps(examples, indent=2) + "\n")


if __name__ == "__main__":
    main()
