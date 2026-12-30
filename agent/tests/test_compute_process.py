"""Heavy computations run in a process of their own (agent/compute_process.py).

These tests start real processes: what matters is that the agent's event loop
keeps running, that a computation past its limit is really gone, and that a
result or an error comes back as it was.
"""
import asyncio
import os
import subprocess
import sys
import time

import pytest

from agent import compute_process
from agent.compute_process import ComputeProcessError, run_in_process
from agent.errors import APIError, invalid_model
from agent.sla_operations import EngineTimeoutError


@pytest.fixture(autouse=True)
def _real_processes(monkeypatch):
    monkeypatch.delenv(compute_process.INLINE_ENV, raising=False)
    yield
    compute_process._kill_all()
    compute_process._spare = None


# --- what the compute process runs (module level: it imports them by name) ---

def _add(a, b=0):
    return a + b


def _pid():
    return os.getpid()


def _busy(seconds):
    """Pure-Python work that holds the interpreter, like the ortho steps do."""
    end = time.perf_counter() + seconds
    n = 0
    while time.perf_counter() < end:
        n += 1
    return n


def _raise_api_error():
    raise invalid_model("not a model")


def _die():
    os._exit(3)


def _sleep_with_a_child(pid_file):
    """Start a child (stands for an engine run), say who both are, never finish."""
    child = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(600)"])
    with open(pid_file, "w") as f:
        f.write(f"{os.getpid()} {child.pid}")
    time.sleep(600)


def _alive(pid):
    try:
        os.kill(pid, 0)
    except OSError:
        return False
    return True


# -----------------------------------------------------------------------------

def test_the_result_comes_back_from_another_process():
    assert asyncio.run(run_in_process(_add, 2, b=3)) == 5
    assert asyncio.run(run_in_process(_pid)) != os.getpid()


def test_an_api_error_comes_back_with_its_code():
    with pytest.raises(APIError) as caught:
        asyncio.run(run_in_process(_raise_api_error))
    assert caught.value.code == "INVALID_MODEL"
    assert caught.value.http_status == 422


def test_a_process_that_dies_is_reported():
    with pytest.raises(ComputeProcessError, match="exit code 3"):
        asyncio.run(run_in_process(_die))


def test_the_event_loop_keeps_running_during_the_computation():
    """A thread would let the 10 ms ticker starve; a process must not."""

    async def scenario():
        compute_process.warm_up()
        await asyncio.sleep(3)  # let the spare finish its imports: they load the machine
        ticks = []
        done = asyncio.Event()

        async def ticker():
            while not done.is_set():
                ticks.append(time.perf_counter())
                await asyncio.sleep(0.01)

        task = asyncio.create_task(ticker())
        await run_in_process(_busy, 1.0)
        done.set()
        await task
        return max(b - a for a, b in zip(ticks, ticks[1:]))

    assert asyncio.run(scenario()) < 0.2


@pytest.mark.skipif(os.name != "posix", reason="pid checks are POSIX; Windows uses taskkill /T")
def test_past_the_limit_the_process_and_what_it_started_are_killed(tmp_path):
    pid_file = tmp_path / "pids"

    async def scenario():
        with pytest.raises(EngineTimeoutError):
            await run_in_process(_sleep_with_a_child, str(pid_file), timeout_sec=8)

    asyncio.run(scenario())
    worker, child = (int(x) for x in pid_file.read_text().split())
    time.sleep(0.2)
    assert not _alive(worker)
    assert not _alive(child)


@pytest.mark.skipif(os.name != "posix", reason="on Windows the Launcher kills the whole tree")
def test_a_killed_agent_takes_its_compute_process_with_it(tmp_path):
    pid_file = tmp_path / "pids"
    agent = subprocess.Popen([sys.executable, "-c", (
        "import asyncio\n"
        "from agent.compute_process import run_in_process\n"
        "from agent.tests.test_compute_process import _sleep_with_a_child\n"
        f"asyncio.run(run_in_process(_sleep_with_a_child, {str(pid_file)!r}))\n"
    )])
    try:
        deadline = time.time() + 30
        while not (pid_file.exists() and pid_file.read_text().count(" ")) and time.time() < deadline:
            time.sleep(0.1)
        worker, child = (int(x) for x in pid_file.read_text().split())
    finally:
        agent.kill()  # SIGKILL: no atexit, no cleanup of its own
        agent.wait()
    time.sleep(3)
    assert not _alive(worker)
    assert not _alive(child)


def test_a_spare_process_is_ready_after_a_call():
    asyncio.run(run_in_process(_add, 1))
    proc, _conn = compute_process._spare
    assert proc.is_alive()


def test_the_escape_hatch_runs_in_the_agent_process(monkeypatch):
    monkeypatch.setenv(compute_process.INLINE_ENV, "1")
    assert asyncio.run(run_in_process(_pid)) == os.getpid()


def test_an_error_keeps_its_code_and_values_across_the_process_border():
    import pickle

    from agent.errors import ProcessingError, invalid_model

    known = pickle.loads(pickle.dumps(ProcessingError("BASE_BOUNDARY_NOT_FOUND", "no loops")))
    assert (type(known), known.code, str(known)) == (ProcessingError, "BASE_BOUNDARY_NOT_FOUND", "no loops")
    answer = pickle.loads(pickle.dumps(invalid_model("bad").with_context(reason="TRUNCATED")))
    assert (answer.code, answer.log_detail, answer.context) == ("INVALID_MODEL", "bad", {"reason": "TRUNCATED"})
