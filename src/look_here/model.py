"""The model is loaded on the first correction and reused for later photos."""

import importlib.util
import math
import secrets
from collections.abc import Callable

import numpy as np
from PIL import Image, ImageDraw

BASE_MODEL = "black-forest-labs/FLUX.2-klein-4B"
LORA_MODEL = "eric-venti-seeds/Eyes_Direction_Lora_Flux2Klein4B"
LORA_FILE = "Eyes_direction_Flux2Klein_4B_v1.safetensors"


class ModelUnavailable(RuntimeError):
    pass


def dependencies_installed() -> bool:
    return all(importlib.util.find_spec(name) is not None
               for name in ("torch", "diffusers", "transformers", "peft", "accelerate"))


def camera_reference(x: float = 0.5, y: float = 0.5) -> Image.Image:
    """The LoRA's direction reference: a red center dot inside a black frame.

    Geometry follows the reference format documented by Eric Venti, rendered
    independently here with Pillow. This image is never drawn on the photo.
    """
    image = Image.new("RGB", (1024, 1024), "white")
    draw = ImageDraw.Draw(image)
    draw.rectangle((222, 222, 801, 801), outline="black", width=6)
    yy, xx = np.ogrid[:1024, :1024]
    pixels = np.asarray(image).copy()
    pixels[(xx - x * 1024) ** 2 + (yy - y * 1024) ** 2 <= 85 ** 2] = (255, 0, 0)
    return Image.fromarray(pixels)


class GazeCorrector:
    def __init__(self):
        self.pipeline = None

    def load(self):
        if self.pipeline is not None:
            return self.pipeline
        if not dependencies_installed():
            raise ModelUnavailable("Model dependencies are missing. Stop the app, then run: uv run --extra model look-here")

        import torch
        from diffusers import Flux2KleinPipeline

        if not torch.cuda.is_available():
            raise ModelUnavailable("The photo is ready, but the NVIDIA GPU is unavailable. Check nvidia-smi and your NVIDIA driver, then restart the app.")

        pipeline = Flux2KleinPipeline.from_pretrained(BASE_MODEL, dtype=torch.bfloat16)
        pipeline.load_lora_weights(LORA_MODEL, weight_name=LORA_FILE, adapter_name="eyes")
        pipeline.set_adapters("eyes", 1.0)
        pipeline.enable_model_cpu_offload()
        pipeline.vae.enable_slicing()
        self.pipeline = pipeline
        return pipeline

    def correct(self, crop: Image.Image, *, target: tuple[float, float] = (0.5, 0.5),
                seed: int | None = None, on_progress: Callable[[str, int, int], None] | None = None) -> Image.Image:
        if on_progress:
            on_progress("Loading model" if self.pipeline is None else "Preparing eyes", 0, 4)
        pipeline = self.load()
        import torch

        scale = math.sqrt(1024 * 1024 / (crop.width * crop.height))
        width = max(16, round(crop.width * scale / 16) * 16)
        height = max(16, round(crop.height * scale / 16) * 16)
        source = crop.resize((width, height), Image.Resampling.LANCZOS)
        def step_done(pipe, step, timestep, kwargs):
            if on_progress:
                on_progress("Generating", step + 1, 4)
            return kwargs

        if on_progress:
            on_progress("Generating", 0, 4)
        with torch.inference_mode():
            result = pipeline(
                image=[source, camera_reference(*target)],
                prompt="change the eyes to match the reference dot direction",
                width=width,
                height=height,
                num_inference_steps=4,
                guidance_scale=1.0,
                generator=torch.Generator(device="cpu").manual_seed(seed if seed is not None else secrets.randbits(32)),
                callback_on_step_end=step_done,
            ).images[0]
        return result
