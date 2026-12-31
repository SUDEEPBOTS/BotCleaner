"""Optional Kurigram (MTProto) + Bot API user-bio fetcher with TTL cache.

Why dual-backend:
- Telegram Bot API `getChat(user_id)` only returns personal `bio` in limited cases.
- Optional Kurigram (MTProto) reads `users.GetFullUser` -> full `bio` for any group member
  when `API_ID` and `API_HASH` are configured in `.env`.
"""

from __future__ import annotations

import logging
import time
from typing import Dict, Optional, Tuple

from .api import TelegramAPI, TelegramAPIError

logger = logging.getLogger(__name__)


class BioFetcher:
    def __init__(
        self,
        api: TelegramAPI,
        *,
        backend: str = "auto",
        api_id: Optional[int] = None,
        api_hash: str = "",
        bot_token: str = "",
        cache_ttl: int = 1800,
    ) -> None:
        self.api = api
        self.backend_pref = backend if backend in {"auto", "kurigram", "botapi", "off"} else "auto"
        self.api_id = api_id
        self.api_hash = api_hash
        self.bot_token = bot_token
        self.cache_ttl = max(60, cache_ttl)
        self._cache: Dict[int, Tuple[float, str]] = {}
        self._kuri_client: Optional[object] = None
        self._active_backend: str = "off"

    @property
    def active_backend(self) -> str:
        return self._active_backend

    async def start(self) -> str:
        if self.backend_pref == "off":
            self._active_backend = "off"
            return self._active_backend

        wants_kuri = self.backend_pref in {"auto", "kurigram"} and bool(self.api_id and self.api_hash and self.bot_token)
        if wants_kuri:
            try:
                from pyrogram import Client  # Kurigram is a drop-in Pyrogram fork

                client = Client(
                    name="botcleaner_bio_mtproto",
                    api_id=self.api_id,
                    api_hash=self.api_hash,
                    bot_token=self.bot_token,
                    in_memory=True,
                    no_updates=True,
                )
                await client.start()
                self._kuri_client = client
                self._active_backend = "kurigram"
                logger.info("BioFetcher active via Kurigram MTProto")
                return self._active_backend
            except ImportError:
                logger.info("Kurigram not installed; falling back to Bot API bio lookup")
            except Exception as exc:
                logger.warning("Kurigram MTProto bio client failed to start (%s); falling back to Bot API", exc)

        self._active_backend = "botapi" if self.backend_pref != "kurigram" else "off"
        logger.info("BioFetcher active via %s", self._active_backend)
        return self._active_backend

    async def stop(self) -> None:
        if self._kuri_client is not None:
            try:
                await self._kuri_client.stop()  # type: ignore[attr-defined]
            except Exception:
                pass
            self._kuri_client = None

    def invalidate(self, user_id: int) -> None:
        self._cache.pop(user_id, None)

    def _evict_if_needed(self, now: float) -> None:
        if len(self._cache) > 4096:
            stale = [uid for uid, (ts, _) in self._cache.items() if now - ts > self.cache_ttl]
            for uid in stale:
                self._cache.pop(uid, None)
            if len(self._cache) > 4096:
                for uid in list(self._cache.keys())[:1024]:
                    self._cache.pop(uid, None)

    async def get_bio(self, user_id: int) -> Optional[str]:
        if not user_id or self._active_backend == "off":
            return None
        now = time.monotonic()
        cached = self._cache.get(user_id)
        if cached and now - cached[0] < self.cache_ttl:
            return cached[1]

        bio = ""
        if self._kuri_client is not None:
            try:
                chat = await self._kuri_client.get_chat(user_id)  # type: ignore[attr-defined]
                bio = str(getattr(chat, "bio", "") or "")
            except Exception as exc:
                logger.debug("Kurigram get_chat(%s) failed: %s", user_id, exc)
                return cached[1] if cached else None
        else:
            try:
                chat = await self.api.get_chat(user_id)
                bio = str((chat or {}).get("bio") or "")
            except TelegramAPIError as exc:
                logger.debug("Bot API getChat(%s) failed: %s", user_id, exc.description)
                # Cache empty briefly to prevent repeated failing calls on unresolvable users
                self._cache[user_id] = (now - max(0, self.cache_ttl - 300), "")
                self._evict_if_needed(now)
                return None

        self._cache[user_id] = (now, bio)
        self._evict_if_needed(now)
        return bio
