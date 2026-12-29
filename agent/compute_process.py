"""Run a heavy Python computation in a process of its own.

The agent answers every request from one process. A long computation in that
process - even on a worker thread - competes with the status polls for the
interpreter, and nothing can stop it once it has started. A process of its own
has neither problem: the agent stays responsive, and the computation can be
killed (time limit, shutdown, later: cancel).

Use ``await run_in_process(fn, *args, timeout_sec=...)`` where ``fn`` is a
module-level function with picklable arguments and result (paths, not meshes).

One idle process is kept ready with the heavy libraries already imported, so a
call does not pay the ~1 s import each time. ponytail: one spare, replaced as it
is used; make it a pool if calls ever arrive faster than a spare can start.
"""
from __future__ import annotations

import asyncio
import atexit
import logging
import multiprocessing
import os
import signal
import subprocess
import threading
import time
from typing import Any, Callable

logger = logging.getLogger(__name__)

# Escape hatch: "1" runs the computation on a thread of the agent, as before.
# For a machine whose runtime cannot start a second Python, and for tests that
# monkeypatch what the computation calls (a patch does not cross a process).
INLINE_ENV = "AGENT_COMPUTE_INLINE"

# spawn on every platform: the same behaviour on macOS and Windows, and no
# forking of a process that runs an event loop and threads. spawn hands the
# child the parent's sys.path, so it also works on the Windows embeddable
# Python, where neither the working directory nor PYTHONPATH reach sys.path.
_CTX = multiprocessing.get_context("spawn")

# How long to wait for a killed process to be gone.
_REAP_TIMEOUT_SEC = 10

_live: set = set()   # every process started here that may still be running
_spare = None        # (process, connection) waiting for work, or None


class ComputeProcessError(RuntimeError):
    """The process ended without returning a result (crashed or was killed)."""


def _end_with_the_agent(agent_pid: int) -> None:
    """Kill this process group once the agent that started it is gone."""
    while os.getppid() == agent_pid:
        time.sleep(1)
    os.killpg(0, signal.SIGKILL)


def _child(conn) -> None:
    """Body of the process: import the heavy modules, wait for one call, run it."""
    if hasattr(os, "setsid"):
        os.setsid()  # own process group: killing it takes an engine it started too
        # The Launcher SIGKILLs an agent that is slow to stop; atexit never runs
        # then. (On Windows it kills the whole tree, so nothing is needed there.)
        threading.Thread(target=_end_with_the_agent, args=(os.getppid(),), daemon=True).start()
    # The agent's log handler is set up in agent.main, which is not imported here.
    agent_logger = logging.getLogger("agent")
    if not agent_logger.handlers:
        handler = logging.StreamHandler()
        handler.setFormatter(logging.Formatter("%(levelname)s:     [%(name)s] %(message)s"))
        agent_logger.addHandler(handler)
        agent_logger.setLevel(logging.INFO)
        agent_logger.propagate = False
    try:
        import agent.api_v2  # noqa: F401  (pulls numpy, trimesh, manifold3d, ...)
        import agent.ortho_pipeline  # noqa: F401
    except Exception:  # the call itself will report what is missing
        logger.warning("compute process could not preload", exc_info=True)

    try:
        fn, args, kwargs = conn.recv()
    except (EOFError, OSError):
        return  # the agent went away, or this spare was never used
    try:
        out = (True, fn(*args, **kwargs))
    except Exception as exc:
        out = (False, exc)
    try:
        conn.send(out)
    except Exception as exc:  # a result or an error that cannot be pickled
        conn.send((False, ComputeProcessError(f"{exc!r} while returning {out[1]!r}")))


def _start():
    parent_conn, child_conn = _CTX.Pipe()
    proc = _CTX.Process(target=_child, args=(child_conn,), daemon=True)
    proc.start()
    child_conn.close()
    _live.add(proc)
    return proc, parent_conn


def warm_up() -> None:
    """Have one idle process ready. Safe to call at any time."""
    global _spare
    if os.getenv(INLINE_ENV) == "1":
        return
    if _spare is None or not _spare[0].is_alive():
        try:
            _spare = _start()
        except Exception:
            _spare = None
            logger.warning("could not start a spare compute process", exc_info=True)


def _take():
    global _spare
    taken, _spare = _spare, None
    if taken is None or not taken[0].is_alive():
        taken = _start()
    warm_up()  # the next call finds one ready
    return taken


def _kill_tree(proc) -> None:
    """Kill the process and everything it started. No-op once it has exited."""
    if proc.pid is not None and proc.is_alive():
        if os.name == "posix":
            try:
                os.killpg(proc.pid, signal.SIGKILL)
            except (ProcessLookupError, PermissionError):
                proc.kill()  # it had not reached setsid() yet
        else:
            subprocess.run(
                ["taskkill", "/F", "/T", "/PID", str(proc.pid)], capture_output=True
            )
        proc.join(_REAP_TIMEOUT_SEC)
    _live.discard(proc)


@atexit.register
def _kill_all() -> None:
    for proc in list(_live):
        _kill_tree(proc)


def _receive(proc, conn):
    try:
        return conn.recv()
    except Exception as exc:  # EOF: it died. Anything else: the reply did not unpickle.
        proc.join(_REAP_TIMEOUT_SEC)
        return False, ComputeProcessError(
            f"compute process ended without a result (exit code {proc.exitcode}): {exc!r}"
        )
    finally:
        conn.close()


async def run_in_process(
    fn: Callable[..., Any], *args: Any, timeout_sec: float | None = None, **kwargs: Any
) -> Any:
    """Run ``fn(*args, **kwargs)`` in a process of its own and return its result.

    An exception ``fn`` raises is raised here. Past ``timeout_sec`` the process
    and anything it started (an engine run) are killed and EngineTimeoutError is
    raised; a cancelled caller (server shutdown) kills them too.
    """
    from .sla_operations import EngineTimeoutError  # here: sla_operations imports this module

    if os.getenv(INLINE_ENV) == "1":
        try:
            return await asyncio.wait_for(asyncio.to_thread(fn, *args, **kwargs), timeout_sec)
        except asyncio.TimeoutError:
            raise EngineTimeoutError(timeout_sec) from None

    proc, conn = _take()
    try:
        conn.send((fn, args, kwargs))
        ok, value = await asyncio.wait_for(asyncio.to_thread(_receive, proc, conn), timeout_sec)
    except asyncio.TimeoutError:
        logger.warning("compute process pid=%s killed after %gs: %s", proc.pid, timeout_sec, fn.__name__)
        raise EngineTimeoutError(timeout_sec) from None
    finally:
        _kill_tree(proc)  # timeout, cancel, or done: leave nothing behind
    if ok:
        return value
    raise value
