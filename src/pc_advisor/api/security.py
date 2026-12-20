"""Host/Origin allowlist and hardening headers for the local-only API."""

import re

from starlette.middleware.base import BaseHTTPMiddleware, RequestResponseEndpoint
from starlette.requests import Request
from starlette.responses import JSONResponse, Response

_HOST_RE = re.compile(r"^(127\.0\.0\.1|localhost)(:[0-9]{1,5})?$")

SECURITY_HEADERS = {
    "Content-Security-Policy": "default-src 'self'; frame-ancestors 'none'",
    "X-Content-Type-Options": "nosniff",
    "Cache-Control": "no-store",
    "Referrer-Policy": "no-referrer",
    "X-Frame-Options": "DENY",
}


def _forbidden(reason: str) -> Response:
    return JSONResponse({"detail": reason}, status_code=403)


class LocalOnlyMiddleware(BaseHTTPMiddleware):
    """Rejects unknown Host (DNS rebinding) and foreign Origin; adds security headers."""

    async def dispatch(self, request: Request, call_next: RequestResponseEndpoint) -> Response:
        host = request.headers.get("host", "")
        origin = request.headers.get("origin")
        if not _HOST_RE.fullmatch(host):
            response = _forbidden("host not allowed")
        elif origin is not None and origin != f"http://{host}":
            response = _forbidden("origin not allowed")
        else:
            response = await call_next(request)
        for name, value in SECURITY_HEADERS.items():
            response.headers[name] = value
        return response
