"""Origin write guard middleware for /api/ write requests.

Rules (deliberately different from local-library-service):
- Missing Origin → allow (local scripts).
- Origin present but not in CORS allowlist → 403 ORIGIN_FORBIDDEN.
- Origin allowed → pass through. There is no size limit here: the product
  limit is not decided, and the earlier 550 MiB one refused models the
  backend may be able to process.
"""

from __future__ import annotations

from starlette.middleware.base import BaseHTTPMiddleware
from starlette.requests import Request
from starlette.responses import Response

from .cors import cors_headers_for_request, cors_origins, enable_cors
from .errors import origin_forbidden

WRITE_METHODS = frozenset({"POST", "PUT", "PATCH", "DELETE"})


class OriginWriteGuardMiddleware(BaseHTTPMiddleware):
    async def dispatch(self, request: Request, call_next) -> Response:
        if not enable_cors:
            return await call_next(request)

        method = request.method.upper()
        if method not in WRITE_METHODS:
            return await call_next(request)

        path = request.url.path
        if not path.startswith("/api/"):
            return await call_next(request)

        origin = request.headers.get("origin")
        if not origin:
            # No Origin → allow (local scripts).
            return await call_next(request)

        if origin not in cors_origins:
            return origin_forbidden().to_response(cors_headers_for_request(request))

        return await call_next(request)
