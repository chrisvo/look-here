"""One GPU worker, a bounded waiting list, and short-lived results."""

import logging
import secrets
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass
from typing import Literal

Progress = Callable[[str, int, int], None]
Status = Literal["queued", "running", "done", "failed", "cancelled"]
TERMINAL = {"done", "failed", "cancelled"}
logger = logging.getLogger(__name__)


class QueueFull(Exception):
    pass


class JobFailure(Exception):
    def __init__(self, message: str, code: int = 500):
        super().__init__(message)
        self.code = code


@dataclass
class Job:
    id: str
    number: int
    work: Callable[[Progress], bytes] | None
    status: Status = "queued"
    phase: str = "Waiting"
    step: int = 0
    total: int = 4
    result: bytes | None = None
    error: str | None = None
    error_code: int = 500
    finished: float | None = None


class CorrectionQueue:
    def __init__(self, max_waiting: int = 8, ttl: float = 600):
        self.max_waiting = max_waiting
        self.ttl = ttl
        self._jobs: dict[str, Job] = {}
        self._number = 0
        self._closed = False
        self._condition = threading.Condition()
        self._worker = threading.Thread(target=self._run, name="photo-corrections", daemon=True)
        self._worker.start()

    def _prune(self):
        finished = [j for j in self._jobs.values() if j.status in TERMINAL]
        count = len(finished)
        total_bytes = sum(len(j.result or b"") for j in finished)
        for job in finished:
            expired = time.monotonic() - job.finished > self.ttl
            if expired or count > 12 or total_bytes > 128 * 1024 * 1024:
                total_bytes -= len(job.result or b"")
                self._jobs.pop(job.id)
                count -= 1

    def _snapshot(self, job: Job, private: bool = False):
        waiting = [j.id for j in self._jobs.values() if j.status == "queued"]
        result = {"number": job.number, "status": job.status, "phase": job.phase,
                  "step": job.step, "total": job.total,
                  "position": waiting.index(job.id) + 1 if job.status == "queued" else None}
        if private:
            result.update(id=job.id, error=job.error)
        return result

    def submit(self, work: Callable[[Progress], bytes]):
        with self._condition:
            self._prune()
            if self._closed or sum(j.status == "queued" for j in self._jobs.values()) >= self.max_waiting:
                raise QueueFull
            self._number += 1
            job = Job(secrets.token_urlsafe(24), self._number, work)
            self._jobs[job.id] = job
            self._condition.notify()
            return self._snapshot(job, private=True)

    def snapshot(self, job_id: str):
        with self._condition:
            self._prune()
            return self._snapshot(self._jobs[job_id], private=True)

    def summary(self):
        with self._condition:
            self._prune()
            jobs = list(self._jobs.values())
            return {"running": next((self._snapshot(j) for j in jobs if j.status == "running"), None),
                    "waiting": [self._snapshot(j) for j in jobs if j.status == "queued"],
                    "recent": [self._snapshot(j) for j in jobs if j.status in TERMINAL][-5:][::-1]}

    def result(self, job_id: str) -> bytes:
        with self._condition:
            self._prune()
            job = self._jobs[job_id]
            if job.status == "failed":
                raise JobFailure(job.error, job.error_code)
            if job.status != "done":
                raise JobFailure("This correction has not finished or was cancelled.", 409)
            return job.result

    def cancel(self, job_id: str):
        with self._condition:
            job = self._jobs[job_id]
            if job.status == "running":
                raise JobFailure("This correction is running and will finish before the next one starts.", 409)
            if job.status == "queued":
                job.status, job.phase, job.work, job.finished = "cancelled", "Cancelled", None, time.monotonic()
            return self._snapshot(job, private=True)

    def clear_waiting(self):
        with self._condition:
            waiting = [j for j in self._jobs.values() if j.status == "queued"]
            for job in waiting:
                job.status, job.phase, job.work, job.finished = "cancelled", "Cancelled", None, time.monotonic()
            return len(waiting)

    def close(self):
        with self._condition:
            self.clear_waiting()
            self._closed = True
            self._condition.notify()
        self._worker.join()
        self._jobs.clear()

    def _run(self):
        while True:
            with self._condition:
                self._prune()
                if self._closed:
                    return
                job = next((j for j in self._jobs.values() if j.status == "queued"), None)
                if job is None:
                    self._condition.wait(timeout=30)
                    continue
                job.status, job.phase = "running", "Preparing photo"

            def progress(phase: str, step: int = 0, total: int = 4):
                with self._condition:
                    job.phase, job.step, job.total = phase, step, total

            try:
                result = job.work(progress)
                with self._condition:
                    job.result, job.status, job.phase, job.finished = result, "done", "Finished", time.monotonic()
                    result = None
            except Exception as exc:
                if not isinstance(exc, JobFailure):
                    logger.exception("Correction #%s failed", job.number)
                with self._condition:
                    job.status, job.phase = "failed", "Failed"
                    job.finished = time.monotonic()
                    job.error = str(exc) if isinstance(exc, JobFailure) else "Correction failed. Check the server terminal, then try again."
                    job.error_code = exc.code if isinstance(exc, JobFailure) else 500
            finally:
                with self._condition:
                    job.work, job.finished = None, time.monotonic()
