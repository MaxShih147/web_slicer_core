"""Cancelling a job, and the time limits the remaining work got
(openspec: job-limits-and-cancel).

A job can be ended while it waits or runs; a waiting job whose page is gone is
not started; the computations outside the engine queue and slicing as a whole
each have a limit. Async code is driven with asyncio.run.
"""
import asyncio
import json
import os

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from agent import api_v2, engine_job_queue, jobs, sla_operations
from agent.engine_job_queue import ABANDONED_AFTER_SEC, get_engine_job_queue
from agent.errors import APIError
from agent.models import JobStatus
from agent.sla_operations import EngineTimeoutError


@pytest.fixture
def jobs_dir(tmp_path, monkeypatch):
    monkeypatch.setattr(jobs, "JOBS_DIR", tmp_path)
    monkeypatch.setattr(api_v2, "JOBS_DIR", tmp_path)
    monkeypatch.delenv(sla_operations.TIME_LIMIT_OVERRIDE_ENV, raising=False)
    return tmp_path


def _status(jobs_dir, job_id):
    return json.loads((jobs_dir / job_id / "status.json").read_text())


def _queued(names, order, hold):
    """Job "a" holds the queue until ``hold`` is set; the others record their turn."""
    queue = get_engine_job_queue()

    async def first():
        await hold.wait()

    def later(name):
        async def work():
            order.append(name)
        return work

    for name in names:
        jobs.create_job(name)
    return [asyncio.ensure_future(queue.run(n, first if n == "a" else later(n))) for n in names]


class TestCancel:
    def test_a_waiting_job_leaves_the_queue_and_the_rest_keep_their_order(self, jobs_dir):
        order = []

        async def scenario():
            hold = asyncio.Event()
            tasks = _queued("abcd", order, hold)
            await asyncio.sleep(0.01)
            assert await get_engine_job_queue().cancel("c") is True
            assert get_engine_job_queue().snapshot()["pending_job_ids"] == ["b", "d"]
            hold.set()
            await asyncio.gather(*tasks)

        asyncio.run(scenario())
        assert order == ["b", "d"]
        assert _status(jobs_dir, "c")["status"] == JobStatus.FAILED.value
        assert _status(jobs_dir, "c")["error_code"] == "JOB_CANCELLED"

    def test_a_running_job_is_ended_and_the_next_one_starts(self, jobs_dir):
        order = []

        async def scenario():
            tasks = _queued("ab", order, asyncio.Event())  # "a" never ends by itself
            await asyncio.sleep(0.01)
            jobs.write_job_status("a", JobStatus.PROCESSING)
            assert await get_engine_job_queue().cancel("a") is True
            await asyncio.gather(*tasks)  # the caller of run() is not cancelled itself

        asyncio.run(scenario())
        assert order == ["b"]
        assert _status(jobs_dir, "a")["error_code"] == "JOB_CANCELLED"

    def test_a_job_that_is_over_is_left_as_it_is(self, jobs_dir):
        async def scenario():
            tasks = _queued("b", [], asyncio.Event())
            await asyncio.gather(*tasks)
            jobs.write_job_status("b", JobStatus.COMPLETED)
            return await get_engine_job_queue().cancel("b"), await get_engine_job_queue().cancel("never")

        assert asyncio.run(scenario()) == (False, False)
        assert _status(jobs_dir, "b")["status"] == JobStatus.COMPLETED.value

    def test_cancelling_kills_the_engine_of_a_running_job(self, jobs_dir, monkeypatch, tmp_path):
        pid_file = tmp_path / "engine.pid"

        async def stuck_engine(job_dir, config):
            await sla_operations.run_engine_cli(
                ["/bin/sh", "-c", f"echo $$ > {pid_file}; exec sleep 100"], timeout_sec=300
            )

        monkeypatch.setattr(sla_operations, "generate_supports", stuck_engine)

        async def scenario():
            jobs.create_job("s")
            task = asyncio.ensure_future(jobs.run_support_generation("s"))
            for _ in range(200):
                if pid_file.exists() and pid_file.read_text().strip():
                    break
                await asyncio.sleep(0.01)
            pid = int(pid_file.read_text())
            response = await api_v2.cancel_job("s")
            await task
            return pid, response.data

        pid, data = asyncio.run(scenario())
        assert data == {"jobId": "s", "cancelled": True}
        with pytest.raises(ProcessLookupError):
            os.kill(pid, 0)
        assert _status(jobs_dir, "s")["error_code"] == "JOB_CANCELLED"


class TestAbandonedJobs:
    def test_a_waiting_job_nobody_asks_about_is_not_started(self, jobs_dir, monkeypatch):
        clock = [1000.0]
        monkeypatch.setattr(engine_job_queue, "_now", lambda: clock[0])
        order = []

        async def scenario():
            queue = get_engine_job_queue()
            hold = asyncio.Event()
            tasks = _queued("abc", order, hold)
            jobs.create_job("slice")

            async def slice_work():
                order.append("slice")

            tasks.append(asyncio.ensure_future(queue.run("slice", slice_work, needs_page=False)))
            await asyncio.sleep(0.01)
            clock[0] += ABANDONED_AFTER_SEC + 1
            jobs.read_job_status("c")  # what a status poll does: "c" still has a page
            hold.set()
            await asyncio.gather(*tasks)

        asyncio.run(scenario())
        assert order == ["c", "slice"]
        assert _status(jobs_dir, "b")["error_code"] == "JOB_CANCELLED"
        assert "No page asked" in _status(jobs_dir, "b")["error"]

    def test_only_slicing_goes_on_without_a_page(self):
        assert jobs.run_slicing.needs_page is False
        for job in (jobs.run_support_generation, jobs.run_hollow_generation):
            assert job.needs_page is True


@pytest.fixture
def client(jobs_dir):
    app = FastAPI()
    app.include_router(api_v2.router)

    @app.exception_handler(APIError)
    async def _handler(request, exc):
        from fastapi.responses import JSONResponse
        return JSONResponse(status_code=exc.http_status, content={"success": False, "code": exc.code})

    return TestClient(app)


class TestCancelEndpoint:
    def test_an_unknown_job_is_not_found(self, client):
        assert client.post("/api/v2/slices/nope/cancel").json()["code"] == "JOB_NOT_FOUND"

    def test_a_job_that_is_not_queued_answers_false(self, client):
        jobs.create_job("idle")
        body = client.post("/api/v2/slices/idle/cancel").json()
        assert body["data"] == {"jobId": "idle", "cancelled": False}

    def test_a_cancelled_job_reports_its_code_and_can_be_sent_again(self, client):
        jobs.create_job("gone")
        jobs.mark_job_cancelled("gone")
        body = client.get("/api/v2/slices/gone").json()
        assert (body["success"], body["code"], body["data"]["retryable"]) == (False, "JOB_CANCELLED", True)


class _Caller:
    """A request whose caller leaves after ``stays_sec``."""

    def __init__(self, stays_sec):
        self.stays_sec = stays_sec

    async def receive(self):
        await asyncio.sleep(self.stays_sec)
        return {"type": "http.disconnect"}


class TestCallerGone:
    def test_work_is_cancelled_when_the_caller_leaves(self):
        ended = []

        async def work():
            try:
                await asyncio.sleep(100)
            except asyncio.CancelledError:
                ended.append("cancelled")
                raise

        with pytest.raises(APIError) as caught:
            asyncio.run(api_v2._for_caller(_Caller(0.01), work()))
        assert caught.value.code == "JOB_CANCELLED"
        assert ended == ["cancelled"]

    def test_a_caller_that_stays_gets_the_result(self):
        async def work():
            return 7

        assert asyncio.run(api_v2._for_caller(_Caller(100), work())) == 7

    def test_a_run_past_its_limit_answers_job_timeout(self):
        async def work():
            raise EngineTimeoutError(150)

        with pytest.raises(APIError) as caught:
            asyncio.run(api_v2._for_caller(None, work()))
        assert caught.value.code == "JOB_TIMEOUT"

    def test_the_caller_leaving_is_seen_behind_the_origin_guard(self):
        """The guard is a BaseHTTPMiddleware: behind it ``is_disconnected()``
        never turns true, so the request's ``receive`` is what is watched."""
        from starlette.applications import Starlette
        from starlette.responses import PlainTextResponse
        from starlette.routing import Route

        from agent.origin_write_guard import OriginWriteGuardMiddleware

        ended = []

        async def work():
            try:
                await asyncio.sleep(100)
            except asyncio.CancelledError:
                ended.append("cancelled")
                raise

        async def endpoint(request):
            await request.body()
            try:
                await api_v2._for_caller(request, work())
            except APIError as exc:
                ended.append(exc.code)
            return PlainTextResponse("")

        app = Starlette(routes=[Route("/", endpoint, methods=["POST"])])
        app.add_middleware(OriginWriteGuardMiddleware)

        async def drive():
            messages = [{"type": "http.request", "body": b"", "more_body": False}]

            async def receive():
                if messages:
                    return messages.pop()
                await asyncio.sleep(0.05)
                return {"type": "http.disconnect"}

            async def send(message):
                pass

            scope = {"type": "http", "method": "POST", "path": "/", "raw_path": b"/", "query_string": b"",
                     "headers": [], "http_version": "1.1", "scheme": "http", "server": ("127.0.0.1", 1), "client": ("127.0.0.1", 2)}
            await asyncio.wait_for(app(scope, receive, send), 5)

        asyncio.run(drive())
        assert ended == ["cancelled", "JOB_CANCELLED"]


# A binary STL of one triangle: enough to pass the upload checks.
_STL = b"\0" * 80 + (1).to_bytes(4, "little") + b"\0" * 50


class TestComputeLimits:
    """Each computation outside the engine queue runs under its own limit."""

    @pytest.fixture
    def seen(self, monkeypatch):
        seen = {}

        async def fake_run_in_process(fn, *args, timeout_sec=None, **kwargs):
            seen[fn.__name__] = timeout_sec
            raise EngineTimeoutError(timeout_sec)

        monkeypatch.setattr(api_v2, "run_in_process", fake_run_in_process)
        monkeypatch.setattr(sla_operations, "run_in_process", fake_run_in_process)
        return seen

    @pytest.mark.parametrize(
        "path, form, fn, limit",
        [
            ("/api/v2/generate-base", {}, "generate_base", 310),
            ("/api/v2/detect-boundary", {}, "detect_boundary", 310),
            ("/api/v2/classify-model", {}, "_classify_file", 120),
            ("/api/v2/confirm-model-type", {"target_type": "intraoral_scan"}, "_confirm_file", 120),
            ("/api/v2/auto-orient", {}, "_auto_orient_file", 250),
        ],
    )
    def test_an_upload_computation_has_a_limit_and_reports_timeout(self, client, seen, path, form, fn, limit):
        response = client.post(path, files={"file": ("m.stl", _STL)}, data=form)
        assert seen == {fn: limit}
        assert (response.status_code, response.json()["code"]) == (409, "JOB_TIMEOUT")

    def test_text_emboss_has_a_limit_and_its_job_says_timeout(self, client, seen, jobs_dir):
        response = client.post(
            "/api/v2/boolean", files={"mesh_a": ("a.stl", _STL), "mesh_b": ("b.stl", _STL)}, data={"operation": "union"}
        )
        assert seen == {"boolean_operation": 150}
        assert response.json()["code"] == "JOB_TIMEOUT"
        (job,) = [d.name for d in jobs_dir.iterdir() if d.is_dir()]
        assert _status(jobs_dir, job)["error_code"] == "JOB_TIMEOUT"

    def test_slicing_has_a_total_limit_beside_the_silence_limit(self, jobs_dir, monkeypatch):
        seen = {}

        async def fake_launcher(cmd, stderr_file=None, stdout_file=None, timeout_sec=None, **kwargs):
            seen.update(timeout_sec=timeout_sec, stall=kwargs["stall_timeout_sec"])
            raise EngineTimeoutError(timeout_sec)

        monkeypatch.setattr(jobs, "run_engine_cli", fake_launcher)
        job_dir = jobs.create_job("slice")
        (job_dir / "input" / "model.stl").write_bytes(b"solid\nendsolid\n")

        asyncio.run(jobs.run_slicing("slice"))

        assert seen == {"timeout_sec": 1800, "stall": 120}
        status = _status(jobs_dir, "slice")
        assert status["error_code"] == "JOB_TIMEOUT"
        assert "1800 seconds" in status["error"] and "no progress" not in status["error"]
