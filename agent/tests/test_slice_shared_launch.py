"""
Slicing starts the engine through the same launcher as supports and hollowing
(sla_operations.run_prusa_cli), so a timeout, a cancelled caller and a service
shutdown all end the engine in one place and all keep its output.

Before this, run_slicing had its own launch code: a stalled slice was killed
without its stderr being saved, and a cancelled slice left the engine running.

Fake processes stand in for the engine. Driven synchronously via asyncio.run
(pytest-asyncio is not installed).
"""

import asyncio
import json

import pytest

from agent import jobs, sla_operations
from agent.models import JobStatus
from agent.sla_operations import EngineTimeoutError

JOB = "launch-job"


@pytest.fixture
def job_dir(tmp_path, monkeypatch):
    monkeypatch.setattr(jobs, "JOBS_DIR", tmp_path)
    monkeypatch.delenv(sla_operations.TIME_LIMIT_OVERRIDE_ENV, raising=False)
    monkeypatch.setattr(sla_operations, "notify_launcher_if_prusa_crashed", lambda rc: None)
    d = tmp_path / JOB
    (d / "input").mkdir(parents=True)
    (d / "output").mkdir()
    (d / "input" / "model.stl").write_bytes(b"solid model\nendsolid\n")
    return d


class _Pipe:
    """One output pipe: hands out ``chunks`` ``gap`` seconds apart, then EOF, or
    (``hang=True``) nothing more until the process is killed."""

    def __init__(self, chunks, killed, gap=0.0, hang=False):
        self._chunks = list(chunks)
        self._killed = killed
        self._gap = gap
        self._hang = hang

    async def _next(self):
        if self._chunks:
            await asyncio.sleep(self._gap)
            return self._chunks.pop(0)
        if self._hang:
            await self._killed.wait()
        return b""

    async def readline(self):
        return await self._next()

    async def read(self, n=-1):
        return await self._next()


class _Engine:
    def __init__(self, stdout=(), stderr=(), gap=0.0, hang=False):
        self.pid = 4242
        self.returncode = None
        self.kill_calls = 0
        self._killed = asyncio.Event()
        self.stdout = _Pipe(stdout, self._killed, gap, hang)
        self.stderr = _Pipe(stderr, self._killed, 0.0, hang)

    def kill(self):
        self.kill_calls += 1
        self._killed.set()

    async def wait(self):
        self.returncode = -9 if self.kill_calls else 0
        return self.returncode


def _patch_exec(monkeypatch, engine, seen=None):
    async def fake_exec(*args, **kwargs):
        if seen is not None:
            seen.update(cmd=list(args), env=kwargs.get("env"))
        return engine

    monkeypatch.setattr(asyncio, "create_subprocess_exec", fake_exec)


async def _read_lines(stream, on_activity):
    lines = []
    while raw := await stream.readline():
        lines.append(raw)
        on_activity()
    return b"".join(lines)


# --- the launcher, reading line by line ---------------------------------------


class TestLauncherReadsLineByLine:
    def test_a_normal_run_returns_and_logs_both_streams(self, tmp_path, monkeypatch):
        engine = _Engine(stdout=[b"10% => a\n", b"20% => b\n"], stderr=[b"warn\n"])
        _patch_exec(monkeypatch, engine)
        out, err = tmp_path / "stdout.log", tmp_path / "stderr.log"

        result = asyncio.run(
            sla_operations.run_prusa_cli(["engine"], err, out, read_stdout=_read_lines)
        )

        assert result == (0, b"10% => a\n20% => b\n", b"warn\n")
        assert out.read_bytes() == b"10% => a\n20% => b\n"
        assert err.read_bytes() == b"warn\n"
        assert engine.kill_calls == 0

    def test_a_silent_engine_is_killed_and_its_output_is_kept(self, tmp_path, monkeypatch):
        engine = _Engine(stdout=[b"5% => a\n"], stderr=[b"stuck in clustering\n"], hang=True)
        _patch_exec(monkeypatch, engine)
        out, err = tmp_path / "stdout.log", tmp_path / "stderr.log"

        with pytest.raises(EngineTimeoutError) as exc_info:
            asyncio.run(
                sla_operations.run_prusa_cli(
                    ["engine"], err, out, read_stdout=_read_lines, stall_timeout_sec=0.05
                )
            )

        assert exc_info.value.stalled is True
        assert exc_info.value.timeout_sec == 0.05
        assert engine.kill_calls == 1
        assert out.read_bytes() == b"5% => a\n"
        stderr = err.read_bytes()
        assert stderr.startswith(b"stuck in clustering\n")
        assert b"killed after 0.05s with no output" in stderr

    def test_output_keeps_a_slow_engine_alive(self, monkeypatch):
        # 6 lines 0.05 s apart = 0.3 s in total, three times the 0.1 s limit.
        engine = _Engine(stdout=[b"line\n"] * 6, gap=0.05)
        _patch_exec(monkeypatch, engine)

        rc, stdout, _ = asyncio.run(
            sla_operations.run_prusa_cli(["engine"], read_stdout=_read_lines, stall_timeout_sec=0.1)
        )

        assert (rc, stdout, engine.kill_calls) == (0, b"line\n" * 6, 0)

    def test_the_total_limit_ends_an_engine_that_keeps_printing(self, tmp_path, monkeypatch):
        engine = _Engine(stdout=[b"line\n"] * 100, gap=0.02, hang=True)
        _patch_exec(monkeypatch, engine)
        err = tmp_path / "stderr.log"

        with pytest.raises(EngineTimeoutError) as exc_info:
            asyncio.run(
                sla_operations.run_prusa_cli(
                    ["engine"], err, read_stdout=_read_lines, timeout_sec=0.1, stall_timeout_sec=5
                )
            )

        assert exc_info.value.stalled is False
        assert engine.kill_calls == 1
        assert b"killed after 0.1s timeout" in err.read_bytes()

    def test_a_cancelled_caller_kills_the_engine_and_keeps_its_output(self, tmp_path, monkeypatch):
        engine = _Engine(stdout=[b"5% => a\n"], stderr=[b"half way\n"], hang=True)
        _patch_exec(monkeypatch, engine)
        err = tmp_path / "stderr.log"

        async def main():
            task = asyncio.create_task(
                sla_operations.run_prusa_cli(["engine"], err, read_stdout=_read_lines)
            )
            await asyncio.sleep(0.05)
            task.cancel()
            await task

        with pytest.raises(asyncio.CancelledError):
            asyncio.run(main())

        assert engine.kill_calls == 1
        assert err.read_bytes().startswith(b"half way\n")

    def test_output_so_far_is_kept_when_the_shutdown_cuts_the_wait_short(self, tmp_path, monkeypatch):
        """At shutdown the server cancels the job, then the closing event loop
        cancels it again while it waits for the killed engine's pipes."""
        engine = _Engine(stdout=[b"5% => a\n"], stderr=[b"half way\n"], hang=True)
        engine.kill = lambda: setattr(engine, "kill_calls", engine.kill_calls + 1)  # pipes stay open
        _patch_exec(monkeypatch, engine)
        err = tmp_path / "stderr.log"

        async def main():
            task = asyncio.create_task(
                sla_operations.run_prusa_cli(["engine"], err, read_stdout=_read_lines)
            )
            await asyncio.sleep(0.05)
            task.cancel()
            await asyncio.sleep(0.05)
            task.cancel()
            await task

        with pytest.raises(asyncio.CancelledError):
            asyncio.run(main())

        assert engine.kill_calls == 1
        assert err.read_bytes() == b"half way\n"

    def test_extra_environment_reaches_the_engine_with_the_english_locale(self, monkeypatch):
        seen = {}
        _patch_exec(monkeypatch, _Engine(), seen)

        asyncio.run(
            sla_operations.run_prusa_cli(["engine"], read_stdout=_read_lines, env={"SLA_LAYER_RLE": "1"})
        )

        assert seen["env"]["SLA_LAYER_RLE"] == "1"
        assert seen["env"].items() >= sla_operations._english_locale_env().items()


# --- slicing goes through the launcher ----------------------------------------


def _status(job_dir):
    return json.loads((job_dir / "status.json").read_text())


class TestSlicingUsesTheLauncher:
    def test_slicing_starts_the_engine_through_the_shared_launcher(self, job_dir, monkeypatch):
        seen = {}

        async def fake_launcher(cmd, stderr_file=None, stdout_file=None, timeout_sec=None, **kwargs):
            seen.update(cmd=cmd, stderr_file=stderr_file, timeout_sec=timeout_sec, **kwargs)
            return 1, b"", b"engine said no\n"

        monkeypatch.setattr(jobs, "run_prusa_cli", fake_launcher)

        asyncio.run(jobs.run_slicing(JOB))

        assert "--export-sla" in seen["cmd"]
        assert seen["stderr_file"] == job_dir / "stderr.log"
        assert seen["stall_timeout_sec"] == 120
        assert seen["timeout_sec"] is None
        assert seen["env"] == {"SLA_LAYER_RLE": "1"}
        assert callable(seen["read_stdout"])
        assert _status(job_dir)["status"] == JobStatus.FAILED.value

    def test_a_stalled_slice_keeps_the_engine_stderr(self, job_dir, monkeypatch):
        engine = _Engine(stdout=[b"  5% => Slicing model\n"], stderr=[b"stuck here\n"], hang=True)
        _patch_exec(monkeypatch, engine)
        monkeypatch.setenv(sla_operations.TIME_LIMIT_OVERRIDE_ENV, "0.05")

        asyncio.run(asyncio.wait_for(jobs.run_slicing(JOB), timeout=5))

        assert engine.kill_calls == 1
        status = _status(job_dir)
        assert status["error_code"] == "JOB_TIMEOUT"
        assert "no progress" in status["error"]
        stderr = (job_dir / "stderr.log").read_bytes()
        assert stderr.startswith(b"stuck here\n")
        assert b"with no output" in stderr

    def test_a_cancelled_slice_leaves_no_engine_behind(self, job_dir, monkeypatch):
        engine = _Engine(stdout=[b"  5% => Slicing model\n"], hang=True)
        _patch_exec(monkeypatch, engine)

        async def main():
            task = asyncio.create_task(jobs.run_slicing(JOB))
            await asyncio.sleep(0.05)
            task.cancel()
            await task

        with pytest.raises(asyncio.CancelledError):
            asyncio.run(main())

        assert engine.kill_calls == 1
        assert jobs.get_job_progress(JOB) is None
