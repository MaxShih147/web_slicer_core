"""Process-wide FIFO for slicing engine jobs.

At most one engine job runs at a time. Later jobs stay ``pending`` until they
acquire the lock and the wrapped function writes ``processing``.

A job can be cancelled (openspec: job-limits-and-cancel): waiting, it leaves the
queue; running, its task is cancelled, which is what ends the engine or the
compute process it waits on. A waiting job that no page has asked about for
``ABANDONED_AFTER_SEC`` is not started at its turn: its page is gone.
"""
from __future__ import annotations

import asyncio
import functools
import logging
import time
from collections.abc import Awaitable, Callable, Coroutine
from typing import Any, TypeVar

from . import profiling

logger = logging.getLogger(__name__)

T = TypeVar("T")
Work = Callable[[], Awaitable[T]]

# A page polls its job every second or less; a hidden tab's timers are slowed to
# one a minute at worst. Two missed polls of those and the page is taken as gone.
ABANDONED_AFTER_SEC = 120

_now = time.monotonic
_asked_at: dict[str, float] = {}  # job id -> when a page last asked for its status


def note_asked(job_id: str) -> None:
    """A page asked about this job just now. Only waiting jobs are remembered."""
    if job_id in _asked_at:
        _asked_at[job_id] = _now()


class EngineJobQueue:
    """FIFO serializer. ``asyncio.Lock`` waiters are FIFO on CPython."""

    def __init__(self) -> None:
        self._lock = asyncio.Lock()
        self._running_job_id: str | None = None
        self._pending_job_ids: list[str] = []
        self._tasks: dict[str, asyncio.Task] = {}
        self._cancelled: dict[str, str] = {}  # job id -> why, for jobs this queue ended

    @property
    def running_count(self) -> int:
        return 1 if self._running_job_id is not None else 0

    def snapshot(self) -> dict[str, Any]:
        return {
            "running_job_id": self._running_job_id,
            "pending_job_ids": list(self._pending_job_ids),
        }

    async def run(self, job_id: str, work: Work[T], *, needs_page: bool = True) -> T | None:
        """Run ``work`` at this job's turn and return its result.

        Returns None when the job was cancelled (``cancel``) or, with
        ``needs_page``, when no page has asked about it for too long once its
        turn comes; its status then says JOB_CANCELLED. Slicing passes
        ``needs_page=False``: it goes on without a page.
        """
        task = asyncio.ensure_future(self._run(job_id, work, needs_page))
        self._tasks[job_id] = task
        try:
            return await task  # a cancelled caller (shutdown) cancels the task too
        except asyncio.CancelledError:
            if job_id not in self._cancelled:
                raise
            from .jobs import mark_job_cancelled  # here: jobs imports this module

            mark_job_cancelled(job_id, self._cancelled[job_id])
            return None
        finally:
            self._tasks.pop(job_id, None)
            self._cancelled.pop(job_id, None)

    async def cancel(self, job_id: str) -> bool:
        """End a waiting or running job. False when it is not in the queue
        (never submitted, or already over). Returns once the job is gone."""
        task = self._tasks.get(job_id)
        if task is None or task.done():
            return False
        self._cancelled[job_id] = "Cancelled"
        task.cancel()
        await asyncio.wait({task})
        return task.cancelled()

    async def _run(self, job_id: str, work: Work[T], needs_page: bool) -> T:
        self._pending_job_ids.append(job_id)
        _asked_at[job_id] = _now()
        _profile_mark(job_id, "queue-enter")
        try:
            async with self._lock:
                _profile_mark(job_id, "queue-acquired")
                if job_id in self._pending_job_ids:
                    self._pending_job_ids.remove(job_id)
                if needs_page and _now() - _asked_at.pop(job_id, _now()) > ABANDONED_AFTER_SEC:
                    self._cancelled[job_id] = (
                        f"No page asked about this job for {ABANDONED_AFTER_SEC} seconds while it waited"
                    )
                    raise asyncio.CancelledError
                _asked_at.pop(job_id, None)
                self._running_job_id = job_id
                try:
                    return await work()
                finally:
                    if self._running_job_id == job_id:
                        self._running_job_id = None
        finally:
            _asked_at.pop(job_id, None)
            if job_id in self._pending_job_ids:
                self._pending_job_ids.remove(job_id)


def _profile_mark(job_id: str, name: str) -> None:
    """queue-wait 量測旁路（add-slice-pipeline-profiling）：失敗只記 debug，不影響佇列。"""
    try:
        profiling.mark(job_id, name)
        if name == "queue-acquired":
            profiling.measure(job_id, "queue-wait", "queue-enter", "queue-acquired")
    except Exception:
        logger.debug("queue profiling failed for job %s", job_id, exc_info=True)


_queue = EngineJobQueue()


def get_engine_job_queue() -> EngineJobQueue:
    return _queue


def reset_engine_job_queue_for_tests() -> None:
    global _queue
    _queue = EngineJobQueue()
    _asked_at.clear()


def serialized_engine_job(fn=None, *, needs_page: bool = True):
    """Run an engine job entrypoint through the process-wide FIFO.

    ``needs_page=False`` (slicing): the job runs even when no page waits for it.
    """
    if fn is None:
        return functools.partial(serialized_engine_job, needs_page=needs_page)

    @functools.wraps(fn)
    async def wrapper(job_id: str, *args: Any, **kwargs: Any):
        async def work():
            return await fn(job_id, *args, **kwargs)

        return await get_engine_job_queue().run(job_id, work, needs_page=needs_page)

    wrapper.needs_page = needs_page
    return wrapper
