"""Limite ASGI para corpos JSON, sem acumular uploads de arquivos."""
import json

JSON_LIMIT = 16 * 1024 * 1024
RAW_LIMITS = {"/api/upload": 64 * 1024 * 1024, "/api/tokenizers": 32 * 1024 * 1024}


class RequestBodyLimit:
    def __init__(self, app, json_limit=JSON_LIMIT):
        self.app = app
        self.json_limit = json_limit

    async def reject(self, send, status, detail):
        payload = json.dumps({"detail": detail}, ensure_ascii=False).encode("utf-8")
        await send({"type": "http.response.start", "status": status, "headers": [
            (b"content-type", b"application/json; charset=utf-8"),
            (b"content-length", str(len(payload)).encode("ascii")),
            (b"cache-control", b"no-store"),
            (b"x-content-type-options", b"nosniff"),
        ]})
        await send({"type": "http.response.body", "body": payload})

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http" or scope.get("method") not in {"POST", "PUT", "PATCH", "DELETE"}:
            await self.app(scope, receive, send)
            return
        path = scope.get("path", "")
        raw = path.rstrip("/") in RAW_LIMITS
        limit = RAW_LIMITS.get(path.rstrip("/"), self.json_limit)
        lengths = [value for key, value in scope.get("headers", []) if key.lower() == b"content-length"]
        if lengths:
            if len(lengths) != 1 or not lengths[0].isdigit() or len(lengths[0]) > 20:
                await self.reject(send, 400, "Content-Length inválido")
                return
            if int(lengths[0]) > limit:
                await self.reject(send, 413, "Corpo da requisição excede o limite")
                return
        if raw:
            # Os endpoints de upload impõem o limite por chunk durante a escrita/leitura.
            await self.app(scope, receive, send)
            return
        buffer = bytearray()
        while True:
            event = await receive()
            if event["type"] == "http.disconnect":
                return
            if event["type"] != "http.request":
                continue
            chunk = event.get("body", b"")
            if len(buffer) + len(chunk) > limit:
                await self.reject(send, 413, "Corpo da requisição excede o limite")
                return
            buffer.extend(chunk)
            if not event.get("more_body", False):
                break
        body = bytes(buffer)
        del buffer
        delivered = False

        async def replay():
            nonlocal delivered
            if not delivered:
                delivered = True
                return {"type": "http.request", "body": body, "more_body": False}
            return await receive()

        await self.app(scope, replay, send)
