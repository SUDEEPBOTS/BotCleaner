"""Render / 24x7 keep-alive entrypoint with GET + HEAD HTTP server and bot runner.

Usage on Render Web Service:
    python server.py

- Reuses `botcleaner.health.HealthServer` so both `GET` and `HEAD` work consistently
  on `/`, `/health`, `/healthz`, `/ping`, and `/metrics`.
- Loads `.env` if present.
- Starts `botcleaner` immediately when `BOT_TOKEN` is configured; otherwise returns
  `503 Service Unavailable` (or `200 OK` only when `ALLOW_KEEPALIVE_ONLY=1`).
"""

from __future__ import annotations

import asyncio
import logging
import os
import signal
import time

try:
    from dotenv import load_dotenv
except ImportError:  # pragma: no cover
    load_dotenv = None

from botcleaner.config import parse_ascii_int
from botcleaner.web.health import HealthServer

logger = logging.getLogger("botcleaner.server")

# Public alias for backwards compatibility & tests
KeepAliveServer = HealthServer


def _resolve_port() -> int:
    for key in ("PORT", "HEALTH_PORT"):
        val = parse_ascii_int(os.getenv(key, ""))
        if val is not None and 1 <= val <= 65535:
            return val
    return 8080


async def _run_render() -> None:
    if load_dotenv is not None:
        load_dotenv(override=False)

    logging.basicConfig(
        level=getattr(logging, os.getenv("LOG_LEVEL", "INFO").upper(), logging.INFO),
        format="%(asctime)s | %(levelname)-7s | %(name)s | %(message)s",
    )
    logging.getLogger("httpx").setLevel(logging.WARNING)
    logging.getLogger("httpcore").setLevel(logging.WARNING)

    host = os.getenv("HEALTH_HOST", "0.0.0.0").strip() or "0.0.0.0"
    port = _resolve_port()
    started = time.time()

    bot_token = os.getenv("BOT_TOKEN", "").strip()
    if bot_token and ":" in bot_token and "REPLACE_WITH" not in bot_token:
        from botcleaner.__main__ import run as run_bot

        await run_bot()
        return

    allow_only = os.getenv("ALLOW_KEEPALIVE_ONLY", "").strip().lower() in {"1", "true", "yes"}
    logger.warning(
        "BOT_TOKEN not configured; serving HTTP only (status=%d).",
        200 if allow_only else 503,
    )
    stop_event = asyncio.Event()
    loop = asyncio.get_running_loop()
    for sig in (signal.SIGINT, signal.SIGTERM):
        try:
            loop.add_signal_handler(sig, stop_event.set)
        except NotImplementedError:  # pragma: no cover
            pass

    def _status() -> dict:
        return {
            "ok": allow_only,
            "service": "botcleaner",
            "mode": "keepalive_only",
            "error": None if allow_only else "BOT_TOKEN not configured",
            "uptime_sec": round(time.time() - started, 1),
        }

    srv = HealthServer(host, port, _status)
    await srv.start()
    try:
        await stop_event.wait()
    finally:
        await srv.stop()


def main() -> None:
    try:
        asyncio.run(_run_render())
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()
