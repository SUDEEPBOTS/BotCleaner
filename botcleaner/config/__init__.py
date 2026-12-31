"""Environment configuration parsing and validation."""

from __future__ import annotations

import os
from dataclasses import dataclass, field
from typing import FrozenSet, Tuple

try:
    from dotenv import load_dotenv
except ImportError:  # pragma: no cover
    load_dotenv = None


import re

_ASCII_INT_RE = re.compile(r"-?[0-9]+")


def parse_ascii_int(raw: str) -> int | None:
    s = raw.strip()
    if not s or not _ASCII_INT_RE.fullmatch(s):
        return None
    try:
        return int(s)
    except ValueError:
        return None


def _parse_id_set(raw: str) -> FrozenSet[int]:
    ids: set[int] = set()
    for part in raw.replace(";", ",").split(","):
        val = parse_ascii_int(part)
        if val is not None:
            ids.add(val)
    return frozenset(ids)


def _parse_str_tuple(raw: str) -> Tuple[str, ...]:
    items = [p.strip() for p in raw.split(",") if p.strip()]
    return tuple(dict.fromkeys(items))


def _parse_int(key: str, default: int, minimum: int = 0, maximum: int = 10_000_000) -> int:
    raw = os.getenv(key, "").strip()
    if not raw:
        return default
    try:
        val = int(raw)
    except ValueError:
        return default
    return max(minimum, min(maximum, val))


def _parse_float(key: str, default: float, minimum: float = 0.1, maximum: float = 60.0) -> float:
    raw = os.getenv(key, "").strip()
    if not raw:
        return default
    try:
        val = float(raw)
    except ValueError:
        return default
    return max(minimum, min(maximum, val))


def _parse_emoji_mode(raw: str) -> str:
    val = raw.strip().lower()
    if val in {"1", "true", "on", "yes", "force"}:
        return "on"
    if val in {"0", "false", "off", "no"}:
        return "off"
    return "auto"


def _clean_url(raw: str) -> str:
    val = raw.strip()
    if val and (val.startswith("https://") or val.startswith("http://") or val.startswith("tg://")):
        return val
    return ""


@dataclass(frozen=True)
class Config:
    bot_token: str
    owner_ids: FrozenSet[int] = field(default_factory=frozenset)
    staff_ids: FrozenSet[int] = field(default_factory=frozenset)
    log_chat_id: int | None = None
    db_path: str = "data/botcleaner.db"
    health_host: str = "0.0.0.0"
    health_port: int = 8080
    emoji_mode: str = "auto"
    rich_mode: str = "auto"
    sync_emoji_packs: Tuple[str, ...] = ("Musiciconis", "StatusPackNew", "SoLo_HaMiD", "AIActions")
    api_id: int | None = None
    api_hash: str = ""
    bio_backend: str = "auto"  # auto | kurigram | botapi | off
    bio_cache_ttl: int = 1800
    support_url: str = ""
    updates_url: str = ""
    bot_api_base: str = "https://api.telegram.org"
    poll_timeout: int = 30
    delete_batch_interval: float = 1.2
    max_tracked_msgs_per_chat: int = 2000
    log_level: str = "INFO"

    def validate(self) -> None:
        if not self.bot_token or ":" not in self.bot_token or "REPLACE_WITH" in self.bot_token:
            raise ValueError("BOT_TOKEN is missing or invalid. Set a valid @BotFather token in .env")
        if not self.bot_api_base.startswith(("https://", "http://")):
            raise ValueError("BOT_API_BASE must start with https:// or http://")

    @classmethod
    def from_env(cls, load_file: bool = True) -> "Config":
        if load_file and load_dotenv is not None:
            load_dotenv(override=False)

        log_chat_id = parse_ascii_int(os.getenv("LOG_CHAT_ID", ""))

        port_val = parse_ascii_int(os.getenv("PORT", ""))
        if port_val is None or not (1 <= port_val <= 65535):
            port_val = parse_ascii_int(os.getenv("HEALTH_PORT", ""))
        health_port = port_val if (port_val is not None and 1 <= port_val <= 65535) else 8080

        return cls(
            bot_token=os.getenv("BOT_TOKEN", "").strip(),
            owner_ids=_parse_id_set(os.getenv("OWNER_IDS", "")),
            staff_ids=_parse_id_set(os.getenv("STAFF_IDS", "")),
            log_chat_id=log_chat_id,
            db_path=os.getenv("DB_PATH", "data/botcleaner.db").strip() or "data/botcleaner.db",
            health_host=os.getenv("HEALTH_HOST", "0.0.0.0").strip() or "0.0.0.0",
            health_port=max(1, min(65535, health_port)),
            emoji_mode=_parse_emoji_mode(os.getenv("ENABLE_PREMIUM_EMOJI", "auto")),
            rich_mode=_parse_emoji_mode(os.getenv("ENABLE_RICH_MESSAGES", "auto")),
            sync_emoji_packs=_parse_str_tuple(
                os.getenv("SYNC_EMOJI_PACKS", "Musiciconis,StatusPackNew,SoLo_HaMiD,AIActions")
            ),
            api_id=parse_ascii_int(os.getenv("API_ID", "")),
            api_hash=os.getenv("API_HASH", "").strip(),
            bio_backend=(os.getenv("BIO_BACKEND", "auto").strip().lower() or "auto"),
            bio_cache_ttl=_parse_int("BIO_CACHE_TTL", 1800, 60, 86400),
            support_url=_clean_url(os.getenv("SUPPORT_URL", "")),
            updates_url=_clean_url(os.getenv("UPDATES_URL", "")),
            bot_api_base=os.getenv("BOT_API_BASE", "https://api.telegram.org").strip().rstrip("/"),
            poll_timeout=_parse_int("POLL_TIMEOUT", 30, 5, 50),
            delete_batch_interval=_parse_float("DELETE_BATCH_INTERVAL", 1.2, 0.25, 10.0),
            max_tracked_msgs_per_chat=_parse_int("MAX_TRACKED_MSGS_PER_CHAT", 2000, 100, 50_000),
            log_level=os.getenv("LOG_LEVEL", "INFO").strip().upper() or "INFO",
        )
