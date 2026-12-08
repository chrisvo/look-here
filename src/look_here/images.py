"""Image coordinates are measured after applying EXIF orientation."""

import io
import math
import warnings
from dataclasses import dataclass

import numpy as np
from PIL import Image, ImageOps, UnidentifiedImageError

MAX_BYTES = 20 * 1024 * 1024
MAX_PIXELS = 25_000_000


@dataclass(frozen=True)
class EyeSelection:
    points: tuple[tuple[float, float], tuple[float, float]]

    def geometry(self, size: tuple[int, int]):
        w, h = size
        (ax, ay), (bx, by) = [(x * w, y * h) for x, y in self.points]
        distance = math.hypot(bx - ax, by - ay)
        if distance < 8:
            raise ValueError("Choose the center of each eye, at least 8 pixels apart.")
        return (ax, ay), (bx, by), distance, math.atan2(by - ay, bx - ax)


def open_photo(data: bytes) -> Image.Image:
    if not data or len(data) > MAX_BYTES:
        raise ValueError("Choose a photo smaller than 20 MB.")
    try:
        with warnings.catch_warnings():
            warnings.simplefilter("error", Image.DecompressionBombWarning)
            with Image.open(io.BytesIO(data)) as image:
                if image.format not in {"JPEG", "PNG", "WEBP"}:
                    raise ValueError("Choose a JPG, PNG, or WebP photo.")
                if getattr(image, "n_frames", 1) != 1:
                    raise ValueError("Choose a still photo rather than an animation.")
                if image.width * image.height > MAX_PIXELS:
                    raise ValueError("Choose a photo with at most 25 megapixels.")
                has_alpha = "A" in image.getbands() or "transparency" in image.info
                image = ImageOps.exif_transpose(image)
                return image.convert("RGBA" if has_alpha else "RGB")
    except (UnidentifiedImageError, OSError, Image.DecompressionBombError,
            Image.DecompressionBombWarning) as exc:
        raise ValueError("This photo could not be opened. Try a JPG, PNG, or WebP.") from exc


def face_crop(photo: Image.Image, selection: EyeSelection):
    """Retain face context around the selected eyes, including in group photos."""
    a, b, distance, _ = selection.geometry(photo.size)
    mx, my = (a[0] + b[0]) / 2, (a[1] + b[1]) / 2
    half = distance * 1.8
    center_y = my + distance * 0.5
    box = (
        max(0, math.floor(mx - half)),
        max(0, math.floor(center_y - half)),
        min(photo.width, math.ceil(mx + half)),
        min(photo.height, math.ceil(center_y + half)),
    )
    return photo.crop(box).convert("RGB"), box


def eye_mask(size: tuple[int, int], selection: EyeSelection,
             box: tuple[int, int, int, int]) -> np.ndarray:
    """Two rotated ellipses, feathered inward with a strictly zero exterior."""
    a, b, distance, angle = selection.geometry(size)
    x0, y0, x1, y1 = box
    yy, xx = np.ogrid[y0:y1, x0:x1]
    mask = np.zeros((y1 - y0, x1 - x0), dtype=np.float32)
    cosine, sine = math.cos(angle), math.sin(angle)
    for cx, cy in (a, b):
        dx, dy = xx - cx, yy - cy
        u, v = dx * cosine + dy * sine, -dx * sine + dy * cosine
        radius = np.sqrt((u / (distance * 0.31)) ** 2 +
                         (v / (distance * 0.19)) ** 2)
        fade = np.clip((1 - radius) / 0.28, 0, 1)
        mask = np.maximum(mask, fade * fade * (3 - 2 * fade))
    return mask


def blend_eyes(photo: Image.Image, generated: Image.Image,
               selection: EyeSelection, box: tuple[int, int, int, int]) -> Image.Image:
    x0, y0, x1, y1 = box
    original = np.asarray(photo.crop(box)).copy()
    edited = np.asarray(generated.convert("RGB").resize(
        (x1 - x0, y1 - y0), Image.Resampling.LANCZOS))
    alpha = eye_mask(photo.size, selection, box)[..., None]
    original[..., :3] = np.rint(original[..., :3] * (1 - alpha) + edited * alpha).astype(np.uint8)
    result = photo.copy()
    result.paste(Image.fromarray(original), (x0, y0))
    return result


def png_bytes(photo: Image.Image) -> bytes:
    output = io.BytesIO()
    photo.save(output, format="PNG")
    return output.getvalue()
