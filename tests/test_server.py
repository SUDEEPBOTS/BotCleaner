"""Tests for GET/HEAD/405/404 behavior of KeepAliveServer (server.py) and HealthServer."""

import asyncio
import json
import unittest

from botcleaner.web.health import HealthServer
from server import KeepAliveServer


async def _raw_http(port: int, method: str, path: str):
    reader, writer = await asyncio.open_connection("127.0.0.1", port)
    writer.write(f"{method} {path} HTTP/1.1\r\nHost: localhost\r\nConnection: close\r\n\r\n".encode("ascii"))
    await writer.drain()
    data = await reader.read()
    writer.close()
    await writer.wait_closed()
    head, _, body = data.partition(b"\r\n\r\n")
    status_line = head.split(b"\r\n", 1)[0].decode("ascii", errors="ignore")
    return status_line, head.decode("ascii", errors="ignore"), body


class ServerEndpointsTest(unittest.IsolatedAsyncioTestCase):
    async def test_keepalive_server_get_head_404_405(self):
        srv = KeepAliveServer("127.0.0.1", 0, lambda: {"ok": True, "service": "botcleaner"})
        await srv.start()
        port = srv._server.sockets[0].getsockname()[1]
        try:
            st, hdr, body = await _raw_http(port, "GET", "/health")
            self.assertIn("200 OK", st)
            self.assertTrue(json.loads(body.decode())["ok"])

            st_h, hdr_h, body_h = await _raw_http(port, "HEAD", "/health?ping=1")
            self.assertIn("200 OK", st_h)
            self.assertEqual(body_h, b"")
            self.assertIn("Content-Length:", hdr_h)

            st_r, _, _ = await _raw_http(port, "HEAD", "/")
            self.assertIn("200 OK", st_r)

            st_405, hdr_405, _ = await _raw_http(port, "POST", "/health")
            self.assertIn("405 Method Not Allowed", st_405)
            self.assertIn("Allow: GET, HEAD", hdr_405)

            st_404, _, _ = await _raw_http(port, "GET", "/nope")
            self.assertIn("404 Not Found", st_404)

            # POST to unknown path returns 404 (path checked before method)
            st_post_404, _, _ = await _raw_http(port, "POST", "/nope")
            self.assertIn("404 Not Found", st_post_404)
        finally:
            await srv.stop()

    async def test_health_server_returns_500_on_callback_error(self):
        def boom():
            raise RuntimeError("boom")

        hs = HealthServer("127.0.0.1", 0, boom)
        await hs.start()
        port = hs._server.sockets[0].getsockname()[1]
        try:
            st, _, body = await _raw_http(port, "GET", "/health")
            self.assertIn("500 Internal Server Error", st)
            self.assertFalse(json.loads(body.decode())["ok"])
        finally:
            await hs.stop()

    async def test_health_server_supports_head_and_503(self):
        state = {"ok": False}
        hs = HealthServer("127.0.0.1", 0, lambda: dict(state))
        await hs.start()
        port = hs._server.sockets[0].getsockname()[1]
        try:
            st, _, body = await _raw_http(port, "HEAD", "/health")
            self.assertIn("503 Service Unavailable", st)
            self.assertEqual(body, b"")
            state["ok"] = True
            st2, _, body2 = await _raw_http(port, "GET", "/ping")
            self.assertIn("200 OK", st2)
            self.assertTrue(json.loads(body2.decode())["ok"])
        finally:
            await hs.stop()


if __name__ == "__main__":
    unittest.main()
