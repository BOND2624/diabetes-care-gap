"""One log line per request, with a correlation id. Never the raw path or query string.

Paths and queries can carry patient ids or search text, so the route template is logged
(`/api/v1/patients/{patient_id}`) instead. The id is returned in X-Request-ID so a user's
error report can be matched to the log line.
"""

import logging
import re
from time import perf_counter
from uuid import uuid4

from starlette.middleware.base import BaseHTTPMiddleware, RequestResponseEndpoint
from starlette.requests import Request
from starlette.responses import Response

logger = logging.getLogger("app.requests")
SAFE_REQUEST_ID = re.compile(r"^[A-Za-z0-9-]{8,64}$")


def _route_template(request: Request) -> str:
    route = request.scope.get("route")
    return getattr(route, "path", "unmatched")


class RequestLoggingMiddleware(BaseHTTPMiddleware):
    async def dispatch(self, request: Request, call_next: RequestResponseEndpoint) -> Response:
        incoming = request.headers.get("x-request-id", "")
        request_id = incoming if SAFE_REQUEST_ID.match(incoming) else uuid4().hex
        started = perf_counter()
        try:
            response = await call_next(request)
        except Exception:
            logger.exception(
                "request_id=%s method=%s route=%s status=500",
                request_id,
                request.method,
                _route_template(request),
            )
            raise
        elapsed_ms = (perf_counter() - started) * 1000
        level = logging.WARNING if response.status_code >= 500 else logging.INFO
        logger.log(
            level,
            "request_id=%s method=%s route=%s status=%s duration_ms=%.1f",
            request_id,
            request.method,
            _route_template(request),
            response.status_code,
            elapsed_ms,
        )
        response.headers["X-Request-ID"] = request_id
        return response
