import logging

from starlette.responses import JSONResponse


class SecurityMiddleware:
    """Same-origin browser API with bounded request bodies and no cacheable private data."""

    def __init__(self, app, settings):
        self.app = app
        self.settings = settings

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            return await self.app(scope, receive, send)

        async def secure_send(message):
            if message["type"] == "http.response.start":
                message["headers"] = list(message.get("headers", [])) + [
                    (b"cache-control", b"no-store"),
                    (b"x-content-type-options", b"nosniff"),
                    (b"referrer-policy", b"no-referrer"),
                    (b"x-frame-options", b"DENY"),
                ]
            await send(message)

        async def reject(status, code, message):
            await JSONResponse({"error": {"code": code, "message": message}}, status)(
                scope, receive, secure_send
            )

        async def invoke(request_receive):
            try:
                await self.app(scope, request_receive, secure_send)
            except Exception as exc:
                # Catch before the ASGI server logs an unsanitized exception traceback.
                logging.getLogger("oracle_manager").error(
                    "Unhandled API error (%s)", type(exc).__name__
                )
                await reject(500, "internal_error", "The request could not be completed.")

        headers = dict(scope["headers"])
        if scope["method"] not in {"GET", "HEAD", "OPTIONS"}:
            origin = headers.get(b"origin", b"").decode("latin-1")
            if origin not in self.settings.allowed_origins:
                return await reject(403, "origin_rejected", "This request origin is not allowed.")
            if headers.get(b"sec-fetch-site") == b"cross-site":
                return await reject(403, "origin_rejected", "Cross-site requests are not allowed.")
            if headers.get(b"content-type", b"").split(b";")[0].strip() != b"application/json":
                return await reject(415, "json_required", "Send the request as JSON.")
            body = bytearray()
            while True:
                message = await receive()
                if message["type"] == "http.disconnect":
                    return
                body.extend(message.get("body", b""))
                # Login remains small. SQL JSON can contain escaped scripts and bind values.
                limit = 524288 if scope["path"].startswith(("/api/sql/", "/api/objects/")) else 8192
                if len(body) > limit:
                    return await reject(413, "request_too_large", "The request body is too large.")
                if not message.get("more_body"):
                    break
            consumed = False

            async def bounded_receive():
                nonlocal consumed
                if not consumed:
                    consumed = True
                    return {"type": "http.request", "body": bytes(body), "more_body": False}
                return await receive()

            return await invoke(bounded_receive)
        return await invoke(receive)
