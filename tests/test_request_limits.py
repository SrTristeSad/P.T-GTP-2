import asyncio
import unittest

from ptgtp.request_limits import RequestBodyLimit, RAW_LIMITS


class RequestLimitsTests(unittest.TestCase):
    def exercise(self, events, *, headers=(), path="/api/texts", method="POST"):
        received, sent, calls = [], [], []

        async def receive():
            event = events.pop(0)
            received.append(event)
            return event

        async def send(event):
            sent.append(event)

        async def app(scope, receive, send):
            calls.append(scope["path"])
            if method != "GET":
                event = await receive()
                calls.append(event)
            await send({"type": "http.response.start", "status": 200, "headers": []})
            await send({"type": "http.response.body", "body": b"ok"})

        scope = {"type": "http", "method": method, "path": path, "headers": headers}
        asyncio.run(RequestBodyLimit(app, json_limit=8)(scope, receive, send))
        return received, sent, calls

    def test_rejects_large_content_length_before_reading(self):
        read, sent, calls = self.exercise([], headers=[(b"content-length", b"9")])
        self.assertEqual(read, [])
        self.assertEqual(calls, [])
        self.assertEqual(sent[0]["status"], 413)

    def test_rejects_invalid_content_length(self):
        for headers in ([(b"content-length", b"-1")], [(b"content-length", b"1")] * 2):
            with self.subTest(headers=headers):
                read, sent, calls = self.exercise([], headers=headers)
                self.assertEqual(read, [])
                self.assertEqual(calls, [])
                self.assertEqual(sent[0]["status"], 400)

    def test_chunked_overflow_is_rejected(self):
        read, sent, calls = self.exercise([
            {"type": "http.request", "body": b"12345", "more_body": True},
            {"type": "http.request", "body": b"6789", "more_body": False},
        ])
        self.assertEqual(len(read), 2)
        self.assertEqual(sent[0]["status"], 413)
        self.assertEqual(calls, [])

    def test_boundary_replays_complete_body(self):
        _, sent, calls = self.exercise([
            {"type": "http.request", "body": b"1234", "more_body": True},
            {"type": "http.request", "body": b"5678", "more_body": False},
        ])
        self.assertEqual(sent[0]["status"], 200)
        self.assertEqual(calls[1], {"type": "http.request", "body": b"12345678", "more_body": False})

    def test_raw_upload_is_not_buffered(self):
        for path, limit in RAW_LIMITS.items():
            with self.subTest(path=path):
                first = {"type": "http.request", "body": b"123456789", "more_body": True}
                _, sent, calls = self.exercise([first], path=path)
                self.assertEqual(sent[0]["status"], 200)
                self.assertEqual(calls[1], first)
                read, sent, calls = self.exercise([], path=path, headers=[(b"content-length", str(limit + 1).encode())])
                self.assertEqual(read, [])
                self.assertEqual(calls, [])
                self.assertEqual(sent[0]["status"], 413)

    def test_disconnected_client_does_not_reach_handler(self):
        _, sent, calls = self.exercise([{"type": "http.disconnect"}])
        self.assertEqual(sent, [])
        self.assertEqual(calls, [])

    def test_get_is_unchanged(self):
        read, sent, calls = self.exercise([], method="GET")
        self.assertEqual(read, [])
        self.assertEqual(sent[0]["status"], 200)
        self.assertEqual(calls, ["/api/texts"])
