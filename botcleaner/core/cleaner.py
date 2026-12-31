from __future__ import annotations

import asyncio
import logging
import time
from collections import defaultdict
from typing import Dict, List, Optional, Tuple

from .api import TelegramAPI, TelegramAPIError
from .db import Database
from ..utils.emoji import esc, pe

logger = logging.getLogger(__name__)


TELEGRAM_DELETE_MAX_AGE_SEC = 48 * 3600 - 120


class CleanerScheduler:
    def __init__(
        self,
        api: TelegramAPI,
        db: Database,
        *,
        interval: float = 1.0,
        on_missing_rights: Optional[object] = None,
    ) -> None:
        self.api = api
        self.db = db
        self.interval = max(0.1, interval)
        self._on_missing_rights = on_missing_rights
        self._stop = asyncio.Event()
        self._wake = asyncio.Event()
        self._task: Optional[asyncio.Task[None]] = None
        self._instant_tasks: set[asyncio.Task[None]] = set()
        self._instant_sem = asyncio.Semaphore(24)
        self._dry_log_cd: Dict[int, float] = {}
        self.last_flush_ts: float = 0.0
        self.last_batch_deleted: int = 0
        self.total_flushes: int = 0

    @property
    def is_running(self) -> bool:
        return self._task is not None and not self._task.done()

    def wake(self) -> None:
        self._wake.set()

    def start(self) -> None:
        if not self.is_running:
            self._stop.clear()
            self._wake.clear()
            self._task = asyncio.create_task(self._run_loop(), name="cleaner-scheduler")

    async def stop(self) -> None:
        self._stop.set()
        self._wake.set()
        if self._instant_tasks:
            await asyncio.wait(list(self._instant_tasks), timeout=4.0)
        if self._task:
            try:
                await asyncio.wait_for(self._task, timeout=5.0)
            except asyncio.TimeoutError:
                self._task.cancel()

    async def _run_loop(self) -> None:
        while not self._stop.is_set():
            try:
                self._wake.clear()
                await self.flush_once()
            except Exception:
                logger.exception("Cleaner scheduler flush failed")
            try:
                await asyncio.wait_for(self._wake.wait(), timeout=self.interval)
            except asyncio.TimeoutError:
                continue

    async def flush_once(self, now_ts: Optional[int] = None) -> int:
        now = int(time.time()) if now_ts is None else now_ts
        maint = await self.db.get_maintenance()
        if maint.enabled and maint.pause_engine:
            return 0

        due = await self.db.fetch_due_deletes(now_ts=now, limit=500, per_chat_cap=100)
        if not due:
            self.last_flush_ts = time.time()
            return 0

        by_chat: Dict[int, List[dict]] = defaultdict(list)
        for row in due:
            by_chat[int(row["chat_id"])].append(row)

        total_deleted = 0
        for chat_id, rows in by_chat.items():
            expired_ids: List[int] = []
            valid_rows: List[dict] = []
            for r in rows:
                created = int(r.get("created_at") or now)
                if now - created > TELEGRAM_DELETE_MAX_AGE_SEC:
                    expired_ids.append(int(r["message_id"]))
                else:
                    valid_rows.append(r)

            if expired_ids:
                await self.db.remove_scheduled(chat_id, expired_ids)
                await self.db.remove_tracked(chat_id, expired_ids)

            if not valid_rows:
                continue

            msg_ids = [int(r["message_id"]) for r in valid_rows]
            try:
                deleted = await self.api.delete_messages(chat_id, msg_ids)
                total_deleted += deleted
                await self.db.remove_scheduled(chat_id, msg_ids)
                await self.db.remove_tracked(chat_id, msg_ids)
            except TelegramAPIError as exc:
                if exc.code == 429 or exc.code >= 500 or exc.code == 0:

                    wait_s = max(5, min(60, int(exc.retry_after or 10)))
                    await self.db.defer_scheduled(chat_id, msg_ids, now + wait_s)
                    logger.warning("Transient delete error in chat %s; deferred %ds: %s", chat_id, wait_s, exc.description)
                elif exc.is_permanent_chat_error:
                    await self.db.remove_scheduled(chat_id, msg_ids)
                    await self.db.remove_tracked(chat_id, msg_ids)
                    logger.warning("Deactivating chat %s due to permanent API error: %s", chat_id, exc.description)
                    await self.db.set_chat_active(chat_id, False)
                    await self.db.add_audit("chat_perm_error", exc.description, chat_id=chat_id)
                elif exc.is_missing_rights_error:
                    await self.db.remove_scheduled(chat_id, msg_ids)
                    await self.db.add_audit("missing_delete_rights", exc.description, chat_id=chat_id)
                    if callable(self._on_missing_rights):
                        self._on_missing_rights(chat_id)
                    logger.warning("Missing delete rights in chat %s: %s", chat_id, exc.description)
                else:
                    await self.db.remove_scheduled(chat_id, msg_ids)
                    await self.db.remove_tracked(chat_id, msg_ids)
                    logger.warning("Batch delete error in chat %s: %s", chat_id, exc.description)
                continue

            if deleted > 0:
                offenders: Dict[str, Tuple[str, int]] = {}

                for r in valid_rows[:deleted]:
                    bid = r.get("bot_id")
                    bname = str(r.get("bot_name") or "").strip()
                    if bid is not None:
                        key = str(bid)
                        prev_name, prev_cnt = offenders.get(key, (bname or key, 0))
                        offenders[key] = (bname or prev_name, prev_cnt + 1)
                await self.db.record_deleted(chat_id, deleted, offenders=offenders or None)

        self.last_flush_ts = time.time()
        self.last_batch_deleted = total_deleted
        self.total_flushes += 1
        return total_deleted

    async def schedule_or_dry_run(
        self,
        *,
        chat_id: int,
        message_id: int,
        delay: int,
        reason: str,
        bot_id: Optional[int],
        bot_name: str,
        dry_run: bool,
        log_chat_id: Optional[int] = None,
        msg_date: Optional[int] = None,
    ) -> None:
        if dry_run:
            detail = f"msg={message_id} bot={bot_name or bot_id or 'user'} reason={reason}"
            await self.db.add_audit("dry_run_match", detail, chat_id=chat_id)
            if log_chat_id:
                now_m = time.monotonic()
                if len(self._dry_log_cd) > 2048:
                    stale = [k for k, ts in self._dry_log_cd.items() if now_m - ts > 60.0]
                    for k in stale:
                        self._dry_log_cd.pop(k, None)
                if now_m - self._dry_log_cd.get(chat_id, 0.0) >= 10.0:
                    self._dry_log_cd[chat_id] = now_m
                    try:
                        await self.api.send_message(
                            log_chat_id,
                            f"{pe('RULES')} <b>Dry-Run Match</b>\n"
                            f"▸ Chat: <code>{chat_id}</code>\n"
                            f"▸ Message: <code>{message_id}</code>\n"
                            f"▸ Source: {esc(bot_name or bot_id or 'user')}\n"
                            f"▸ Reason: <code>{esc(reason)}</code>",
                            disable_notification=True,
                        )
                    except TelegramAPIError:
                        pass
            return

        now = int(time.time())
        if delay <= 0:
            task = asyncio.create_task(
                self._instant_delete(chat_id, message_id, reason, bot_id, bot_name, msg_date or now)
            )
            self._instant_tasks.add(task)
            task.add_done_callback(self._instant_tasks.discard)
            return

        delete_at = now + delay
        await self.db.schedule_delete(
            chat_id,
            message_id,
            delete_at,
            reason=reason,
            bot_id=bot_id,
            bot_name=bot_name,
            created_at=msg_date if msg_date else now,
        )

    async def _instant_delete(
        self,
        chat_id: int,
        message_id: int,
        reason: str,
        bot_id: Optional[int],
        bot_name: str,
        created_at: int,
    ) -> None:
        async with self._instant_sem:
            try:
                ok = await self.api.delete_message(chat_id, message_id)
                await self.db.remove_tracked(chat_id, [message_id])
                if ok:
                    offenders = {str(bot_id): (bot_name or str(bot_id), 1)} if bot_id is not None else None
                    await self.db.record_deleted(chat_id, 1, offenders=offenders)
            except TelegramAPIError as exc:
                if exc.code == 429 or exc.code >= 500 or exc.code == 0:
                    wait_s = max(2, min(30, int(exc.retry_after or 3)))
                    await self.db.schedule_delete(
                        chat_id,
                        message_id,
                        int(time.time()) + wait_s,
                        reason=reason,
                        bot_id=bot_id,
                        bot_name=bot_name,
                        created_at=created_at,
                    )
                elif exc.is_permanent_chat_error:
                    await self.db.set_chat_active(chat_id, False)
                    await self.db.add_audit("chat_perm_error", exc.description, chat_id=chat_id)
                elif exc.is_missing_rights_error:
                    if callable(self._on_missing_rights):
                        self._on_missing_rights(chat_id)
