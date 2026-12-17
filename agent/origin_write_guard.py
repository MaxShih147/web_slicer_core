"""Origin guard middleware for /api/ requests, reads and writes.

Rules (deliberately different from local-library-service):
- Missing Origin → allow (local scripts).
- Origin present but not in CORS allowlist → 403 ORIGIN_FORBIDDEN. The refusal
  carries CORS headers for that origin, so the page can read why it was refused;
  without them the browser hides the 403 and the page sees a network error, the
  same as when the agent is not running. Its preflight passes for the same reason.
- Origin allowed → pass through. There is no size limit here: the product
  limit is not decided, and the earlier 550 MiB one refused models the
  backend may be able to process.

The module and class keep the "write guard" name they shipped with.
"""

from __future__ import annotations

from starlette.middleware.base import BaseHTTPMiddleware
from starlette.requests import Request
from starlette.responses import Response

from .cors import cors_origins, enable_cors
from .errors import origin_forbidden


class OriginWriteGuardMiddleware(BaseHTTPMiddleware):
    async def dispatch(self, request: Request, call_next) -> Response:
        if not enable_cors or not request.url.path.startswith("/api/"):
            return await call_next(request)

        origin = request.headers.get("origin")
        if not origin or origin in cors_origins:
            # No Origin → allow (local scripts).
            return await call_next(request)

        # Only this refusal is readable by the refused origin, never a handler's data.
        headers = {
            "access-control-allow-origin": origin,
            "access-control-allow-credentials": "true",
            "vary": "Origin",
        }
        requested_method = request.headers.get("access-control-request-method")
        if request.method.upper() == "OPTIONS" and requested_method:
            headers["access-control-allow-methods"] = requested_method
            headers["access-control-allow-headers"] = request.headers.get(
                "access-control-request-headers", ""
            )
            return Response(status_code=200, headers=headers)

        return origin_forbidden().to_response(headers)
