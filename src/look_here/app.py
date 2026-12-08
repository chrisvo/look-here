import argparse
import os
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Annotated

from fastapi import FastAPI, File, Form, HTTPException, UploadFile
from fastapi.responses import FileResponse, Response
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, ConfigDict, Field, ValidationError
from starlette.concurrency import run_in_threadpool

from .images import MAX_BYTES, EyeSelection, blend_eyes, face_crop, open_photo, png_bytes
from .model import GazeCorrector, ModelUnavailable, dependencies_installed
from .jobs import CorrectionQueue, JobFailure, QueueFull

STATIC = Path(__file__).parent / "static"
@asynccontextmanager
async def lifespan(app):
    app.state.jobs = CorrectionQueue()
    try:
        yield
    finally:
        await run_in_threadpool(app.state.jobs.close)


app = FastAPI(title="Look here", docs_url=None, redoc_url=None, lifespan=lifespan)
app.mount("/static", StaticFiles(directory=STATIC), name="static")
app.state.corrector = GazeCorrector()

Coordinate = Annotated[float, Field(ge=0, le=1, allow_inf_nan=False)]


class Selection(BaseModel):
    model_config = ConfigDict(extra="forbid")
    eyes: tuple[tuple[Coordinate, Coordinate], tuple[Coordinate, Coordinate]]
    target: tuple[Coordinate, Coordinate] = (0.5, 0.5)
    seed: Annotated[int, Field(ge=0, le=2**32 - 1, strict=True)] | None = None


@app.get("/")
def index():
    return FileResponse(STATIC / "index.html")


@app.get("/api/status")
async def status():
    return {"installed": dependencies_installed(),
            "loaded": app.state.corrector.pipeline is not None,
            "busy": app.state.jobs.summary()["running"] is not None}


def render(data: bytes, selection: EyeSelection, target: tuple[float, float], seed: int | None, progress) -> bytes:
    photo = open_photo(data)
    crop, box = face_crop(photo, selection)
    try:
        generated = app.state.corrector.correct(crop, target=target, seed=seed, on_progress=progress)
    except ModelUnavailable as exc:
        raise JobFailure(str(exc), 503) from exc
    progress("Blending eyes", 4, 4)
    return png_bytes(blend_eyes(photo, generated, selection, box))


@app.post("/api/jobs", status_code=202)
async def correct(photo: Annotated[UploadFile, File()], selection: Annotated[str, Form()]):
    try:
        parsed = Selection.model_validate_json(selection)
    except ValidationError as exc:
        raise HTTPException(422, "Select the center of two eyes inside the photo.") from exc

    try:
        data = await photo.read(MAX_BYTES + 1)
    finally:
        await photo.close()
    try:
        def validate():
            image = open_photo(data)
            EyeSelection(parsed.eyes).geometry(image.size)
        await run_in_threadpool(validate)
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from exc
    try:
        return app.state.jobs.submit(lambda progress: render(data, EyeSelection(parsed.eyes), parsed.target, parsed.seed, progress))
    except QueueFull as exc:
        raise HTTPException(429, "The queue is full. Wait for a correction to finish or clear the waiting list.") from exc


@app.get("/api/queue")
async def queue_status():
    return app.state.jobs.summary()


@app.delete("/api/queue")
async def clear_queue():
    return {"cleared": app.state.jobs.clear_waiting()}


@app.get("/api/jobs/{job_id}")
async def job_status(job_id: str):
    try:
        return app.state.jobs.snapshot(job_id)
    except KeyError as exc:
        raise HTTPException(404, "This correction expired or the server restarted. Submit the photo again.") from exc


@app.delete("/api/jobs/{job_id}")
async def cancel_job(job_id: str):
    try:
        return app.state.jobs.cancel(job_id)
    except KeyError as exc:
        raise HTTPException(404, "Correction not found.") from exc
    except JobFailure as exc:
        raise HTTPException(exc.code, str(exc)) from exc


@app.get("/api/jobs/{job_id}/result")
async def job_result(job_id: str):
    try:
        result = app.state.jobs.result(job_id)
    except KeyError as exc:
        raise HTTPException(404, "This result expired or the server restarted.") from exc
    except JobFailure as exc:
        raise HTTPException(exc.code, str(exc)) from exc
    return Response(result, media_type="image/png", headers={
        "Content-Disposition": 'attachment; filename="look-here.png"',
        "Cache-Control": "no-store",
    })


@app.middleware("http")
async def no_cached_jobs(request, call_next):
    response = await call_next(request)
    if request.url.path.startswith("/api/"):
        response.headers["Cache-Control"] = "no-store"
    return response


def main():
    parser = argparse.ArgumentParser(description="A simple self-hosted eye-contact photo editor.")
    parser.add_argument(
        "--host", default=os.environ.get("LOOK_HERE_HOST", "127.0.0.1"),
        help="Bind address. Use 0.0.0.0 for all IPv4 interfaces. Defaults to LOOK_HERE_HOST or 127.0.0.1.",
    )
    parser.add_argument(
        "--port", default=os.environ.get("LOOK_HERE_PORT", "7860"), type=int,
        help="Listening port. Defaults to LOOK_HERE_PORT or 7860.",
    )
    args = parser.parse_args()
    import uvicorn
    uvicorn.run("look_here.app:app", host=args.host, port=args.port)
