"""Bound actual request bytes before parsing and keep HTTP data out of tracing."""
import json

from langsmith import tracing_context
from starlette.types import ASGIApp, Receive, Scope, Send

from ecommerce_callcenter_agent.api.settings import Settings

#: Routes that accept a recording upload and so need the upload byte allowance on top of the JSON limit.
UPLOAD_PATHS = frozenset({"/audio/recordings", "/perception/audio"})


class SafetyMiddleware:
    def __init__(self, app: ASGIApp, *, settings: Settings):
        self.app = app
        self.settings = settings

    async def __call__(self, scope: Scope, receive: Receive, send: Send):
        if scope["type"] != "http":
            return await self.app(scope, receive, send)
        started = False

        async def track_send(message):
            nonlocal started
            if message["type"] == "http.response.start":
                started = True
                # Responses contain session data and must not be cached by shared proxies.
                message["headers"] = [*message.get("headers", []),
                                      (b"cache-control", b"no-store")]
            await send(message)

        async def fail(status, code, text):
            body = json.dumps({"error": {"code": code, "message": text}},
                              ensure_ascii=False).encode("utf-8")
            await track_send({"type": "http.response.start", "status": status,
                              "headers": [(b"content-type", b"application/json"),
                                          (b"content-length", str(len(body)).encode())]})
            await track_send({"type": "http.response.body", "body": body})

        # Buffer at most the configured limit before multipart parsing can create files.
        # M1 is a single-process deployment; no unbounded request.body()/spooling here.
        limit = self.settings.json_max_bytes
        if scope["path"] in UPLOAD_PATHS:
            limit += self.settings.upload_max_bytes
        body = bytearray()
        with tracing_context(enabled=False):
            try:
                while True:
                    message = await receive()
                    if message["type"] == "http.disconnect":
                        return
                    chunk = message.get("body", b"")
                    if len(body) + len(chunk) > limit:
                        return await fail(413, "request_too_large", "Yêu cầu vượt giới hạn dung lượng.")
                    body.extend(chunk)
                    if not message.get("more_body", False):
                        break
                delivered = False

                async def replay_receive():
                    nonlocal delivered
                    if not delivered:
                        delivered = True
                        return {"type": "http.request", "body": bytes(body), "more_body": False}
                    return await receive()

                await self.app(scope, replay_receive, track_send)
            except Exception:
                # Do not let ASGI server log request contents or raw provider diagnostics.
                if not started:
                    await fail(500, "internal_error", "Đã xảy ra lỗi nội bộ.")
