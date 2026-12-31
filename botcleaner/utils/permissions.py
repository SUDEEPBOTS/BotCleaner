"""TTL-cached Telegram group administrator & bot-rights checker."""

from __future__ import annotations

import logging
import time
from dataclasses import dataclass
from typing import AbstractSet, Dict, FrozenSet, Optional, Set, Tuple

from ..core.api import TelegramAPI, TelegramAPIError

logger = logging.getLogger(__name__)


@dataclass
class BotRights:
    status: str = "unknown"
    is_admin: bool = False
    can_delete_messages: bool = False
    fetched_at: float = 0.0


class PermissionCache:
    def __init__(self, ttl_seconds: float = 120.0) -> None:
        self._ttl = ttl_seconds
        self._admins: Dict[int, Tuple[float, Set[int]]] = {}
        self._bot_rights: Dict[int, BotRights] = {}

    def invalidate_chat(self, chat_id: int) -> None:
        self._admins.pop(chat_id, None)
        self._bot_rights.pop(chat_id, None)

    def _evict_if_needed(self) -> None:
        now = time.monotonic()
        if len(self._admins) > 2048:
            stale = [k for k, (ts, _) in self._admins.items() if now - ts > self._ttl]
            for k in stale:
                self._admins.pop(k, None)
            if len(self._admins) > 2048:
                for k in list(self._admins.keys())[:512]:
                    self._admins.pop(k, None)
        if len(self._bot_rights) > 2048:
            stale = [k for k, r in self._bot_rights.items() if now - r.fetched_at > self._ttl]
            for k in stale:
                self._bot_rights.pop(k, None)
            if len(self._bot_rights) > 2048:
                for k in list(self._bot_rights.keys())[:512]:
                    self._bot_rights.pop(k, None)

    async def get_admin_ids(self, api: TelegramAPI, chat_id: int, *, force: bool = False) -> Set[int]:
        now = time.monotonic()
        cached = self._admins.get(chat_id)
        if not force and cached and now - cached[0] < self._ttl:
            return cached[1]
        try:
            admins = await api.get_chat_administrators(chat_id)
        except TelegramAPIError as exc:
            logger.debug("Failed to fetch admins for %s: %s", chat_id, exc)
            return cached[1] if cached else set()
        ids: Set[int] = set()
        for member in admins:
            user = member.get("user") or {}
            uid = user.get("id")
            if uid is not None:
                ids.add(int(uid))
        self._admins[chat_id] = (now, ids)
        self._evict_if_needed()
        return ids

    async def get_bot_rights(
        self,
        api: TelegramAPI,
        chat_id: int,
        bot_id: int,
        *,
        force: bool = False,
    ) -> BotRights:
        now = time.monotonic()
        cached = self._bot_rights.get(chat_id)
        if not force and cached and now - cached.fetched_at < self._ttl:
            return cached
        try:
            member = await api.get_chat_member(chat_id, bot_id)
        except TelegramAPIError as exc:
            logger.debug("Failed to fetch bot rights for %s: %s", chat_id, exc)
            return cached or BotRights(fetched_at=now)
        status = str(member.get("status") or "unknown")
        is_admin = status in {"administrator", "creator"}
        can_del = status == "creator" or bool(member.get("can_delete_messages"))
        rights = BotRights(status=status, is_admin=is_admin, can_delete_messages=can_del, fetched_at=now)
        self._bot_rights[chat_id] = rights
        self._evict_if_needed()
        return rights

    async def is_chat_admin(
        self,
        api: TelegramAPI,
        chat_id: int,
        user_id: int,
        *,
        sender_chat_id: Optional[int] = None,
        owner_ids: FrozenSet[int] = frozenset(),
        staff_ids: AbstractSet[int] = frozenset(),
    ) -> bool:
        if user_id in owner_ids or user_id in staff_ids:
            return True
        # Anonymous group admin sends as the group itself
        if sender_chat_id is not None and sender_chat_id == chat_id:
            return True
        admins = await self.get_admin_ids(api, chat_id)
        return user_id in admins
