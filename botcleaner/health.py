"""Zero-dependency asyncio HTTP /health and /metrics server for Railway/Docker."""

from __future__ import annotations

import asyncio
import json
import logging
import time
from typing import Callable, Optional

logger = logging.getLogger(__name__)


class HealthServer:
    def __init__(self, host: str, port: int, status_fn: Callable[[], dict]) -> None:
        self.host = host
        self.port = port
        self._status_fn = status_fn
        self._server: Optional[asyncio.AbstractServer] = None
        self.started_at = time.time()

    async def start(self) -> None:
        self._server = await asyncio.start_server(self._handle, self.host, self.port)
        logger.info("Health server listening on %s:%d", self.host, self.port)

    async def stop(self) -> None:
        if self._server:
            self._server.close()
            await self._server.wait_closed()

    async def _handle(self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        try:
            line = await asyncio.wait_for(reader.readline(), timeout=5.0)
            req = line[:1024].decode("ascii", errors="ignore").strip()
            parts = req.split()
            raw_path = parts[1] if len(parts) >= 2 else "/"
            path = raw_path.split("?", 1)[0]
            # Drain headers quickly with bounded count
            for _ in range(64):
                hdr = await asyncio.wait_for(reader.readline(), timeout=2.0)
                if not hdr or hdr in {b"\r\n", b"\n"}:
                    break
            if path in {"/", "/health", "/healthz", "/metrics"}:
                payload = self._status_fn()
                body = json.dumps(payload).encode("utf-8")
                code = b"200 OK" if payload.get("ok", True) else b"503 Service Unavailable"
            else:
                body = b'{"error":"not_found"}'
                code = b"404 Not Found"
            resp = (
                b"HTTP/1.1 " + code + b"\r\n"
                b"Content-Type: application/json\r\n"
                b"Content-Length: " + str(len(body)).encode("ascii") + b"\r\n"
                b"Connection: close\r\n\r\n" + body
            )
            writer.write(resp)
            await writer.drain()
        except Exception:
            pass
        finally:
            try:
                writer.close()
                await writer.wait_closed()
            except Exception:
                pass
