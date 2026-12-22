"""
Time limits for every queued engine job, and the clean-up after a restart
(job-time-limits-and-restart-cleanup).

One engine job runs at a time, so a job that never ends holds the queue for
everybody. Support generation already had a limit; hollow generation (alone and
as the first step of the ortho pipeline) and slicing had none. A job the agent
ends reports JOB_TIMEOUT. A job that a restart cut off reports JOB_INTERRUPTED.

No real engine runs here: the CLI is stubbed. Async code is driven with
asyncio.run (pytest-asyncio is not installed).
"""

import asyncio
import json

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from agent import jobs, ortho_pipeline, sla_operations
from agent.api_v2 import router
from agent.models import JobStatus, SLAConfig
from agent.sla_operations import EngineTimeoutError, time_limit

JOB = "limit-job"


@pytest.fixture
def job_dir(tmp_path, monkeypatch):
    monkeypatch.setattr(jobs, "JOBS_DIR", tmp_path)
    monkeypatch.delenv(sla_operations.TIME_LIMIT_OVERRIDE_ENV, raising=False)
    d = tmp_path / JOB
    (d / "input").mkdir(parents=True)
    (d / "output").mkdir()
    (d / "input" / "model.stl").write_bytes(b"solid model\nendsolid\n")
    return d


def _status(job_dir):
    return json.loads((job_dir / "status.json").read_text())


# --- the test switch ---------------------------------------------------------


class TestTimeLimitOverride:
    def test_without_the_switch_the_default_applies(self, monkeypatch):
        monkeypatch.delenv(sla_operations.TIME_LIMIT_OVERRIDE_ENV, raising=False)
        assert time_limit(120) == 120

    def test_the_switch_replaces_every_limit(self, monkeypatch):
        monkeypatch.setenv(sla_operations.TIME_LIMIT_OVERRIDE_ENV, "5")
        assert time_limit(120) == 5
        assert time_limit(300) == 5

    @pytest.mark.parametrize("raw", ["", "abc", "0", "-3", "nan"])
    def test_an_unusable_value_is_ignored(self, monkeypatch, raw):
        monkeypatch.setenv(sla_operations.TIME_LIMIT_OVERRIDE_ENV, raw)
        assert time_limit(120) == 120


_GUIDE = SLAConfig(supports_enable=True, support_avoid_guide_holes=True)


# --- hollow generation -------------------------------------------------------


def _timing_out_cli(monkeypatch, seen):
    async def fake_run_prusa_cli(cmd, stderr_file=None, stdout_file=None, timeout_sec=None):
        seen["timeout_sec"] = timeout_sec
        raise EngineTimeoutError(timeout_sec)

    monkeypatch.setattr(sla_operations, "run_prusa_cli", fake_run_prusa_cli)


class TestHollowLimit:
    def test_hollow_runs_with_a_120_second_limit_and_reports_timeout(self, job_dir, monkeypatch):
        seen = {}
        _timing_out_cli(monkeypatch, seen)

        asyncio.run(jobs.run_hollow_generation(JOB, SLAConfig(hollowing_enable=True)))

        assert seen["timeout_sec"] == 120
        status = _status(job_dir)
        assert status["status"] == JobStatus.FAILED.value
        assert status["error_code"] == "JOB_TIMEOUT"
        assert "120 seconds" in status["error"]

    def test_the_switch_shortens_the_hollow_limit(self, job_dir, monkeypatch):
        seen = {}
        _timing_out_cli(monkeypatch, seen)
        monkeypatch.setenv(sla_operations.TIME_LIMIT_OVERRIDE_ENV, "2")

        asyncio.run(jobs.run_hollow_generation(JOB, SLAConfig(hollowing_enable=True)))

        assert seen["timeout_sec"] == 2

    def test_ortho_pipeline_reports_timeout_when_its_hollow_step_is_killed(self, job_dir, monkeypatch):
        seen = {}
        _timing_out_cli(monkeypatch, seen)
        # Everything before the hollow step needs a real mesh; it is not under test.
        monkeypatch.setattr(ortho_pipeline, "clean_input_for_manifold", lambda src, dst: {})
        monkeypatch.setattr(ortho_pipeline, "load_trimesh", lambda path: object())
        monkeypatch.setattr(ortho_pipeline, "_is_u_arch_from_low_sections", lambda mesh: False)

        asyncio.run(ortho_pipeline.run_ortho_pipeline(JOB))

        assert seen["timeout_sec"] == 120
        status = _status(job_dir)
        assert status["status"] == JobStatus.FAILED.value
        assert status["error_code"] == "JOB_TIMEOUT"


# --- slicing: no progress ----------------------------------------------------


class _Engine:
    """A slicing engine that prints ``lines`` ``gap`` seconds apart, then either
    exits or (``hang=True``) prints nothing more until it is killed."""

    def __init__(self, lines=(), gap=0.0, hang=False):
        self.pid = 4242
        self.returncode = None
        self.kill_calls = 0
        self._lines = list(lines)
        self._gap = gap
        self._hang = hang
        self._killed = asyncio.Event()
        self.stdout = self
        self.stderr = self

    async def readline(self):
        if self._lines:
            await asyncio.sleep(self._gap)
            return self._lines.pop(0)
        if self._hang:
            await self._killed.wait()
        return b""

    async def read(self, n):
        if self._hang:
            await self._killed.wait()
        return b""

    def kill(self):
        self.kill_calls += 1
        self._killed.set()

    async def wait(self):
        self.returncode = -9 if self.kill_calls else 0
        return self.returncode


def _run_slicing_with(monkeypatch, engine, limit):
    async def fake_exec(*args, **kwargs):
        return engine

    monkeypatch.setattr(asyncio, "create_subprocess_exec", fake_exec)
    monkeypatch.setattr(sla_operations, "notify_launcher_if_prusa_crashed", lambda rc: None)
    # The silence limit alone: the test switch would shorten the total limit too.
    monkeypatch.setattr(jobs, "SLICE_STALL_TIMEOUT_SEC", limit)
    asyncio.run(asyncio.wait_for(jobs.run_slicing(JOB), timeout=5))


class TestSlicingStall:
    def test_the_default_stall_limit_is_120_seconds(self):
        assert sla_operations.SLICE_STALL_TIMEOUT_SEC == 120

    def test_a_silent_engine_is_killed_and_the_job_reports_timeout(self, job_dir, monkeypatch):
        engine = _Engine(lines=[b"  5% => Slicing model\n"], hang=True)

        _run_slicing_with(monkeypatch, engine, limit=0.05)

        assert engine.kill_calls == 1
        status = _status(job_dir)
        assert status["status"] == JobStatus.FAILED.value
        assert status["error_code"] == "JOB_TIMEOUT"
        assert "no progress" in status["error"]
        assert jobs.get_job_progress(JOB) is None

    def test_an_engine_that_keeps_reporting_outlives_the_limit(self, job_dir, monkeypatch):
        # 8 lines 0.05 s apart = 0.4 s in total, four times the 0.1 s limit.
        lines = [f"{p:3d}% => Slicing model\n".encode() for p in range(10, 90, 10)]
        engine = _Engine(lines=lines, gap=0.05)

        _run_slicing_with(monkeypatch, engine, limit=0.1)

        assert engine.kill_calls == 0
        # The fake writes no .sl1, so the job still fails, but not for time.
        assert _status(job_dir).get("error_code") != "JOB_TIMEOUT"


# --- the guide-hole stage of support generation -------------------------------


class TestGuideHoleStage:
    """Keeping supports out of a guide's drill holes runs before the engine, so
    the engine's limit never covered it: a stage that hung held the queue."""

    def test_the_default_stage_limit_is_660_seconds(self):
        assert sla_operations.GUIDE_HOLE_KEEPOUT_TIMEOUT_SEC == 660

    def test_a_stage_that_never_ends_reports_timeout(self, job_dir, monkeypatch):
        # The stage runs in a compute process, which enforces the limit and kills
        # it (test_compute_process.py); here: the limit is passed, and the job reports it.
        seen = {}

        async def killed_at_the_limit(fn, *args, timeout_sec=None):
            seen["timeout_sec"] = timeout_sec
            raise EngineTimeoutError(timeout_sec)

        async def engine_must_not_run(*args, **kwargs):
            raise AssertionError("the engine ran after the stage timed out")

        monkeypatch.setattr(sla_operations, "run_in_process", killed_at_the_limit)
        monkeypatch.setattr(sla_operations, "run_prusa_cli", engine_must_not_run)
        monkeypatch.setenv(sla_operations.TIME_LIMIT_OVERRIDE_ENV, "0.05")

        asyncio.run(jobs.run_support_generation(JOB, _GUIDE))

        assert seen["timeout_sec"] == 0.05
        status = _status(job_dir)
        assert status["status"] == JobStatus.FAILED.value
        assert status["error_code"] == "JOB_TIMEOUT"

    def test_a_stage_that_ends_in_time_records_how_long_it_took(self, job_dir, monkeypatch):
        async def quick(job_dir, config, input_file):
            return {"applied": False}

        seen = {}
        monkeypatch.setattr(sla_operations, "keep_supports_out_of_guide_holes", quick)
        _timing_out_cli(monkeypatch, seen)  # stops the run right after the stage

        asyncio.run(jobs.run_support_generation(JOB, _GUIDE))

        assert seen["timeout_sec"] == 300  # the engine keeps its own limit
        recorded = json.loads((job_dir / "config.json").read_text())["guide_hole_keepout"]
        assert recorded["seconds"] >= 0

    def test_a_model_that_is_not_a_guide_starts_no_compute_process(self, job_dir, monkeypatch):
        async def must_not_run(*args, **kwargs):
            raise AssertionError("a compute process was started with the setting off")

        seen = {}
        monkeypatch.setattr(sla_operations, "run_in_process", must_not_run)
        _timing_out_cli(monkeypatch, seen)

        asyncio.run(jobs.run_support_generation(JOB, SLAConfig(supports_enable=True)))

        assert seen["timeout_sec"] == 300


class TestOrthoPipelineProcess:
    def test_the_default_limit_is_240_seconds(self):
        assert ortho_pipeline.ORTHO_PIPELINE_TIMEOUT_SEC == 240

    def test_a_pipeline_killed_at_its_limit_reports_timeout_and_keeps_its_step(self, job_dir, monkeypatch):
        (job_dir / "status.json").write_text(json.dumps(
            {"status": "processing", "ortho_progress": {"step": 6, "total_steps": 10}}
        ))

        async def killed_at_the_limit(fn, *args, timeout_sec=None):
            raise EngineTimeoutError(timeout_sec)

        monkeypatch.setattr(ortho_pipeline, "run_in_process", killed_at_the_limit)

        asyncio.run(ortho_pipeline.run_ortho_pipeline(JOB))

        status = _status(job_dir)
        assert status["status"] == JobStatus.FAILED.value
        assert status["error_code"] == "JOB_TIMEOUT"
        assert status["ortho_progress"]["step"] == 6

    def test_a_pipeline_whose_process_died_reports_failure(self, job_dir, monkeypatch):
        async def died(fn, *args, timeout_sec=None):
            raise RuntimeError("compute process ended without a result")

        monkeypatch.setattr(ortho_pipeline, "run_in_process", died)

        asyncio.run(ortho_pipeline.run_ortho_pipeline(JOB))

        status = _status(job_dir)
        assert status["status"] == JobStatus.FAILED.value
        assert status["error_code"] is None


# --- restart clean-up --------------------------------------------------------


def _write(tmp_path, job_id, data):
    d = tmp_path / job_id
    d.mkdir()
    (d / "status.json").write_text(json.dumps(data))
    return d


class TestInterruptUnfinishedJobs:
    def test_pending_and_processing_jobs_become_interrupted(self, tmp_path, monkeypatch):
        monkeypatch.setattr(jobs, "JOBS_DIR", tmp_path)
        waiting = _write(tmp_path, "waiting", {"status": "pending"})
        running = _write(
            tmp_path,
            "running",
            {"status": "processing", "has_support_mesh": True, "ortho_progress": {"step": 3}},
        )

        assert jobs.interrupt_unfinished_jobs() == 2

        for d in (waiting, running):
            status = _status(d)
            assert status["status"] == JobStatus.FAILED.value
            assert status["error_code"] == "JOB_INTERRUPTED"
        # What the job had already produced is kept.
        assert _status(running)["has_support_mesh"] is True

    def test_finished_jobs_and_broken_folders_are_left_alone(self, tmp_path, monkeypatch):
        monkeypatch.setattr(jobs, "JOBS_DIR", tmp_path)
        done = _write(tmp_path, "done", {"status": "completed", "layer_count": 7})
        failed = _write(tmp_path, "failed", {"status": "failed", "error_code": "SLICING_FAILED"})
        (tmp_path / "no-status").mkdir()
        broken = tmp_path / "broken"
        broken.mkdir()
        (broken / "status.json").write_text("{half")

        assert jobs.interrupt_unfinished_jobs() == 0

        assert _status(done) == {"status": "completed", "layer_count": 7}
        assert _status(failed)["error_code"] == "SLICING_FAILED"
        assert (broken / "status.json").read_text() == "{half"


# --- what the status endpoint says -------------------------------------------


@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.setattr(jobs, "JOBS_DIR", tmp_path)
    app = FastAPI()
    app.include_router(router)
    return TestClient(app)


class TestStatusEndpoint:
    def test_a_queued_job_reads_as_pending_not_missing(self, client):
        # execute / ortho-process drop the job from the in-memory pending table
        # and leave status.json at "pending" until the queue reaches it.
        jobs.create_job("queued")

        body = client.get("/api/v2/slices/queued").json()

        assert body["success"] is True
        assert body["data"]["status"] == "pending"

    def test_a_queued_support_or_hollow_job_reads_as_pending_not_created(self, client):
        # generate-supports / generate-hollow keep the job in the in-memory
        # table (it can still be sliced later), so that table must not hide the
        # "pending" that create_job wrote to disk.
        job_id = client.post("/api/v2/slices", json={}).json()["data"]["jobId"]
        assert client.get(f"/api/v2/slices/{job_id}").json()["data"]["status"] == "created"

        jobs.create_job(job_id)

        assert client.get(f"/api/v2/slices/{job_id}").json()["data"]["status"] == "pending"

    @pytest.mark.parametrize(
        "code, retryable",
        [("JOB_TIMEOUT", False), ("JOB_INTERRUPTED", True)],
    )
    def test_the_two_new_codes_reach_the_client(self, client, code, retryable):
        jobs.create_job("ended")
        jobs.write_job_status("ended", JobStatus.FAILED, error="why", error_code=code)

        body = client.get("/api/v2/slices/ended").json()

        assert body["success"] is False
        assert body["code"] == code
        assert body["data"]["retryable"] is retryable
