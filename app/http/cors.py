"""CORS for the public paths only. The admin and dashboard APIs get no CORS headers at all (server-to-server / same origin).

Per-widget origin allow-lists are enforced in the submission service (403); this layer answers the browser's questions.
"""
from starlette.middleware.base import BaseHTTPMiddleware
from starlette.responses import Response

PUBLIC_PREFIXES = ("/v1/public/", "/widget.js", "/static/")
ALLOW_HEADERS = "Content-Type, Idempotency-Key"
EXPOSE_HEADERS = "Retry-After, Idempotent-Replayed"


def _cors_headers(origin: str | None) -> dict:
    return {"Access-Control-Allow-Origin": origin or "*", "Vary": "Origin", "Access-Control-Expose-Headers": EXPOSE_HEADERS}


class PublicCORS(BaseHTTPMiddleware):
    async def dispatch(self, request, call_next):
        if not request.url.path.startswith(PUBLIC_PREFIXES):
            return await call_next(request)
        origin = request.headers.get("origin")
        if request.method == "OPTIONS":  # preflight: "may this origin POST JSON with these headers?"
            return Response(status_code=204, headers={
                **_cors_headers(origin),
                "Access-Control-Allow-Methods": "GET, POST, OPTIONS",
                "Access-Control-Allow-Headers": ALLOW_HEADERS,
                "Access-Control-Max-Age": "600",
            })
        response = await call_next(request)
        for k, v in _cors_headers(origin).items():
            response.headers[k] = v
        return response
