"""BotCleaner runtime entrypoint: polling loop, scheduler, health server, graceful shutdown."""

from __future__ import annotations

import asyncio
import logging
import signal
import time
from typing import Dict, Set

from .config import Config
from .core.api import TelegramAPI, TelegramAPIError
from .core.bio import BioFetcher
from .core.cleaner import CleanerScheduler
from .core.db import Database
from .core.plugin_loader import PluginRegistry
from .core.router import BotRouter
from .utils.emoji import configure_emoji_mode, configure_rich_mode, custom_emojis_active, rich_messages_active, sync_sticker_packs
from .web.health import HealthServer

logger = logging.getLogger("botcleaner")

PUBLIC_COMMANDS = [
    {"command": "start", "description": "Start & bot overview"},
    {"command": "help", "description": "Help, modes & Bot-to-Bot setup"},
    {"command": "settings", "description": "Interactive cleaner control panel"},
    {"command": "modes", "description": "Switch between 12 cleaning modes"},
    {"command": "guards", "description": "Link, spam-link & bio protection"},
    {"command": "cleanbots", "description": "Purge recent tracked bot messages"},
    {"command": "wl", "description": "Whitelist trusted bots"},
    {"command": "bl", "description": "Blacklist spam bots"},
    {"command": "stats", "description": "Group cleaner statistics"},
    {"command": "diag", "description": "Verify admin & Bot-to-Bot visibility"},
    {"command": "reload", "description": "Refresh admin & bot rights cache"},
    {"command": "mute", "description": "Mute a user (admin)"},
    {"command": "unmute", "description": "Unmute a user (admin)"},
    {"command": "ban", "description": "Ban a user (admin)"},
    {"command": "unban", "description": "Unban a user (admin)"},
    {"command": "kick", "description": "Kick a user (admin)"},
    {"command": "warns", "description": "Check user warnings (admin)"},
    {"command": "del", "description": "Delete replied message (admin)"},
    {"command": "ping", "description": "Check latency & queue health"},
]


async def run() -> None:
    config = Config.from_env()
    logging.basicConfig(
        level=getattr(logging, config.log_level, logging.INFO),
        format="%(asctime)s | %(levelname)-7s | %(name)s | %(message)s",
    )
    # CRITICAL: httpx/httpcore log full request URLs including BOT_TOKEN at INFO/DEBUG!
    logging.getLogger("httpx").setLevel(logging.WARNING)
    logging.getLogger("httpcore").setLevel(logging.WARNING)

    config.validate()
    configure_emoji_mode(config.emoji_mode)
    configure_rich_mode(config.rich_mode)

    db = Database(config.db_path)
    api = TelegramAPI(config.bot_token, base_url=config.bot_api_base)
    bio_fetcher = BioFetcher(
        api,
        backend=config.bio_backend,
        api_id=config.api_id,
        api_hash=config.api_hash,
        bot_token=config.bot_token,
        cache_ttl=config.bio_cache_ttl,
    )
    scheduler = CleanerScheduler(api, db, interval=config.delete_batch_interval)
    health: HealthServer | None = None
    router: BotRouter | None = None
    active_tasks: Set[asyncio.Task[None]] = set()
    started = time.time()
    bot_username = ""
    is_ready = False
    try:
        # Bind $PORT immediately so Render/Railway health checks pass during Telegram auth
        def status_snapshot() -> dict:
            sched_alive = scheduler.is_running
            return {
                "ok": bool(sched_alive) if is_ready else True,
                "ready": is_ready,
                "bot": bot_username,
                "scheduler_alive": sched_alive,
                "uptime_sec": round(time.time() - started, 1),
                "api_requests": api.metrics.requests,
                "api_errors": api.metrics.errors,
                "rate_limits": api.metrics.rate_limits,
                "last_rtt_ms": round(api.metrics.last_rtt_ms, 1),
                "emoji_active": custom_emojis_active(),
                "rich_active": rich_messages_active(),
                "bio_backend": bio_fetcher.active_backend,
                "in_flight_updates": len(active_tasks),
                "flushes": scheduler.total_flushes,
                "last_batch_deleted": scheduler.last_batch_deleted,
            }

        health = HealthServer(config.health_host, config.health_port, status_snapshot)
        await health.start()

        me = await api.get_me()
        bot_id = int(me["id"])
        bot_username = str(me.get("username") or "")
        logger.info("Authenticated as @%s (id=%d)", bot_username, bot_id)
        await bio_fetcher.start()

        try:
            await api.set_my_commands(PUBLIC_COMMANDS)
        except TelegramAPIError as exc:
            logger.warning("Could not set bot commands: %s", exc.description)

        if config.emoji_mode != "off" and config.sync_emoji_packs:
            await sync_sticker_packs(api, config.sync_emoji_packs)

        # Auto-discover & load every plugin under botcleaner/plugins/ (and optional custom dir)
        plugins = PluginRegistry()
        plugins.load_package_plugins("botcleaner.plugins")
        import os
        custom_dir = os.getenv("CUSTOM_PLUGINS_DIR", "").strip()
        if custom_dir:
            plugins.load_directory(custom_dir)

        router = BotRouter(
            api,
            db,
            config,
            scheduler,
            bot_id=bot_id,
            bot_username=bot_username,
            bio_fetcher=bio_fetcher,
            plugins=plugins,
        )

        update_sem = asyncio.Semaphore(16)
        chat_locks: Dict[int, asyncio.Lock] = {}

        def _get_chat_lock(upd: dict) -> asyncio.Lock:
            msg = upd.get("message") or upd.get("edited_message") or upd.get("my_chat_member") or {}
            if not msg and "callback_query" in upd:
                msg = (upd["callback_query"].get("message") or {})
            cid = int((msg.get("chat") or {}).get("id") or 0)
            if len(chat_locks) > 2048:
                unlocked = [k for k, v in chat_locks.items() if not v.locked()]
                for k in unlocked[:512]:
                    chat_locks.pop(k, None)
            lk = chat_locks.get(cid)
            if lk is None:
                lk = asyncio.Lock()
                chat_locks[cid] = lk
            return lk

        async def _process_update(upd: dict) -> None:
            assert router is not None
            async with update_sem:
                async with _get_chat_lock(upd):
                    await router.handle_update(upd)

        stop_event = asyncio.Event()
        loop = asyncio.get_running_loop()
        for sig in (signal.SIGINT, signal.SIGTERM):
            try:
                loop.add_signal_handler(sig, stop_event.set)
            except NotImplementedError:  # pragma: no cover
                pass

        scheduler.start()
        is_ready = True

        saved_offset = await db.get_state("poll_offset", "")
        offset: int | None = int(saved_offset) if saved_offset.isdigit() and saved_offset.isascii() else None
        backoff = 1.0
        logger.info("BotCleaner polling started (poll_timeout=%ds, offset=%s)", config.poll_timeout, offset)
        while not stop_event.is_set():
            try:
                updates = await api.get_updates(offset=offset, timeout=config.poll_timeout)
                backoff = 1.0
                new_offset = offset
                for upd in updates:
                    upd_id = int(upd["update_id"])
                    new_offset = max(new_offset or 0, upd_id + 1)
                    task = asyncio.create_task(_process_update(upd))
                    active_tasks.add(task)
                    task.add_done_callback(active_tasks.discard)
                if new_offset is not None and new_offset != offset:
                    offset = new_offset
                    await db.set_state("poll_offset", str(offset))
            except TelegramAPIError as exc:
                logger.warning("getUpdates error: %s (sleep %.1fs)", exc.description, backoff)
                try:
                    await asyncio.wait_for(stop_event.wait(), timeout=backoff)
                except asyncio.TimeoutError:
                    pass
                backoff = min(15.0, backoff * 1.8)
            except asyncio.CancelledError:
                break
            except Exception:
                logger.exception("Unexpected error in polling loop (sleep %.1fs)", backoff)
                try:
                    await asyncio.wait_for(stop_event.wait(), timeout=backoff)
                except asyncio.TimeoutError:
                    pass
                backoff = min(15.0, backoff * 1.8)
    finally:
        logger.info("Shutting down BotCleaner gracefully...")
        if router is not None:
            await router.shutdown()
        if active_tasks:
            await asyncio.wait(list(active_tasks), timeout=5.0)
        await scheduler.stop()
        await bio_fetcher.stop()
        if health is not None:
            await health.stop()
        await api.close()
        db.close()


def main() -> None:
    try:
        asyncio.run(run())
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()
