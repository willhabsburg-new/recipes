"""Protections that apply to every request."""

from urllib.parse import urlsplit

from starlette.datastructures import Headers, MutableHeaders
from starlette.responses import JSONResponse

MAX_BODY_BYTES = 26 * 1024 * 1024  # a 25 MB import plus the form around it
# a whole exported collection, photos and all
LARGER = {"/api/admin/import": 100 * 1024 * 1024}

CSP = "; ".join([
    "default-src 'self'",
    "script-src 'self'",
    "style-src 'self' 'unsafe-inline'",  # drag and drop positions rows with inline styles
    "img-src 'self' data: blob: https:",  # https: for the preview of an imported recipe's picture
    "connect-src 'self'",
    "object-src 'none'",
    "base-uri 'none'",
    "form-action 'self'",
    "frame-ancestors 'none'",
])


class _TooLarge(Exception):
    pass


class SecurityMiddleware:
    def __init__(self, app, *, https: bool) -> None:
        self.app = app
        self.headers = {
            "Content-Security-Policy": CSP,
            "X-Content-Type-Options": "nosniff",
            "X-Frame-Options": "DENY",
            "Referrer-Policy": "no-referrer",
            "Permissions-Policy": "camera=(), microphone=(), geolocation=()",
        }
        if https:
            self.headers["Strict-Transport-Security"] = "max-age=31536000"

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            return await self.app(scope, receive, send)
        request = Headers(scope=scope)
        max_bytes = LARGER.get(scope["path"], MAX_BODY_BYTES)

        async def send_with_headers(message):
            if message["type"] == "http.response.start":
                headers = MutableHeaders(scope=message)
                for name, value in self.headers.items():
                    headers[name] = value
                if scope["path"].startswith("/api/") and "cache-control" not in headers:
                    headers["Cache-Control"] = "no-store"
            await send(message)

        def refuse(code: int, detail: str):
            return JSONResponse({"detail": detail}, code)(scope, receive, send_with_headers)

        # another website can make your browser send requests here; browsers say where from
        origin = request.get("origin")
        if scope["method"] not in ("GET", "HEAD", "OPTIONS") and origin:
            if urlsplit(origin).netloc != request.get("host"):
                return await refuse(403, "Request came from another site")
        length = request.get("content-length", "")
        if length.isdigit() and int(length) > max_bytes:
            return await refuse(413, "That is too large")

        # also count as it arrives, for requests that don't say how long they are
        received = 0

        async def limited_receive():
            nonlocal received
            message = await receive()
            received += len(message.get("body", b""))
            if received > max_bytes:
                raise _TooLarge
            return message

        try:
            await self.app(scope, limited_receive, send_with_headers)
        except _TooLarge:
            await refuse(413, "That is too large")
