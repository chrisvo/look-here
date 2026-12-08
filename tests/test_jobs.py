import threading
import time

import pytest

from look_here.jobs import CorrectionQueue, JobFailure, QueueFull


def finished(queue, job):
    for _ in range(200):
        snapshot = queue.snapshot(job["id"])
        if snapshot["status"] in {"done", "failed", "cancelled"}:
            return snapshot
        time.sleep(.005)
    raise AssertionError("Worker did not finish")


def test_fifo_progress_and_failed_job_do_not_block_following_jobs():
    queue = CorrectionQueue()
    entered, release = threading.Event(), threading.Event()
    order = []
    def first(progress):
        order.append(1)
        progress("Generating", 2, 4)
        entered.set()
        assert release.wait(3)
        return b"first"
    def fail(progress):
        order.append(2)
        raise JobFailure("Model unavailable", 503)
    def third(progress):
        order.append(3)
        return b"third"
    try:
        a = queue.submit(first)
        assert entered.wait(1)
        assert queue.snapshot(a["id"])["step"] == 2
        b, c = queue.submit(fail), queue.submit(third)
        assert queue.snapshot(c["id"])["position"] == 2
        release.set()
        assert finished(queue, c)["status"] == "done"
        assert order == [1, 2, 3]
        assert queue.result(a["id"]) == b"first"
        with pytest.raises(JobFailure, match="Model unavailable"):
            queue.result(b["id"])
    finally:
        release.set()
        queue.close()


def test_waiting_limit_cancellation_and_private_result_tokens():
    queue = CorrectionQueue(max_waiting=1)
    entered, release = threading.Event(), threading.Event()
    def block(progress):
        entered.set()
        release.wait(3)
        return b"private-photo"
    try:
        a = queue.submit(block)
        assert entered.wait(1)
        b = queue.submit(lambda progress: b"second")
        with pytest.raises(QueueFull):
            queue.submit(lambda progress: b"overflow")
        assert queue.cancel(b["id"])["status"] == "cancelled"
        c = queue.submit(lambda progress: b"third")
        summary = str(queue.summary())
        assert a["id"] not in summary and b["id"] not in summary
        assert "private-photo" not in summary
        with pytest.raises(JobFailure, match="running"):
            queue.cancel(a["id"])
        release.set()
        assert finished(queue, c)["status"] == "done"
        queue.ttl = -1
        with pytest.raises(KeyError):
            queue.result(c["id"])
    finally:
        release.set()
        queue.close()
