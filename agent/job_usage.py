"""Record that a job was used, so retention keeps it (agent-job-retention D2).

One place for every route family instead of a line in every endpoint, so a new
endpoint is covered without anyone remembering to add it.
"""

from __future__ import annotations

from starlette.types import ASGIApp, Receive, Scope, Send

from .jobs import touch_job


def job_ids_in_path(path: str) -> list[str]:
    """The job ids named by a request path. NOT validated: touch_job() does that.

    * /api/v2/slices/{job_id}[/...]
    * /api/v2/auto-process/{job_id}[/...]
    * /api/jobs/{job_id}[/...]
    """
    parts = path.split("/")[1:]
    if parts[:3] in (["api", "v2", "slices"], ["api", "v2", "auto-process"]):
        ids = parts[3:4]
    elif parts[:2] == ["api", "jobs"]:
        ids = parts[2:3]
    else:
        ids = []
    return [job_id for job_id in ids if job_id]


class JobUsageMiddleware:
    """Plain ASGI, so large streamed downloads pass through untouched."""

    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] == "http":
            for job_id in job_ids_in_path(scope["path"]):
                touch_job(job_id)
        await self.app(scope, receive, send)
