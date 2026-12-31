"""12-mode Bot Message Cleaner rule engine & sliding-window raid detector."""

from __future__ import annotations

import collections
import datetime as dt
import time
from dataclasses import dataclass
from typing import Deque, Dict, Iterable, List, Optional, Set, Tuple

from .db import ChatSettings

MODE_META: Dict[str, Tuple[str, str, str]] = {
    # key: (label, icon_key, short_desc)
    "off": ("Off", "STOP", "Monitoring & stats only; deletes nothing."),
    "standard": ("Standard", "SHIELD_CHECK", "Auto-deletes bot messages & optional /commands after delay."),
    "instant": ("Instant", "BOLT", "Deletes non-whitelisted bot messages immediately (0s)."),
    "commands": ("Commands", "TERMINAL", "Focuses on /command triggers and bot replies to commands."),
    "inline": ("Inline Only", "SEARCH", "Targets via_bot inline results (GIF/sticker/inline bots)."),
    "strict": ("Strict", "FIRE", "Aggressive: bot msgs, inline results, media & /commands."),
    "whitelist_only": ("Whitelist Only", "VERIFIED", "Only whitelisted bots may speak; all others deleted."),
    "blacklist_only": ("Blacklist Only", "BAN_BLOCK", "Only blacklisted bots are deleted; others untouched."),
    "silent_media": ("No Bot Media", "IMAGE", "Keeps bot text, deletes bot photos/stickers/GIFs/videos."),
    "night": ("Night Guard", "CLOCK", "Runs Standard by day, Strict inside night hours window."),
    "raid": ("Anti-Raid", "WARNING", "Auto-engages instant purge on rapid bot spam bursts."),
    "dry_run": ("Dry Run", "RULES", "Logs every match to audit/log channel without deleting."),
}

MODE_KEYS: List[str] = list(MODE_META.keys())

_MEDIA_FIELDS = (
    "photo",
    "video",
    "animation",
    "sticker",
    "document",
    "audio",
    "voice",
    "video_note",
)

# Telegram system account IDs (auto-forwards, anonymous group admins, channel posts)
TELEGRAM_SERVICE_ID = 777000
GROUP_ANONYMOUS_BOT_ID = 1087968824
CHANNEL_BOT_ID = 136817688

_AUTO_RAID_MODES = {"standard", "instant", "strict", "night", "raid", "whitelist_only"}


@dataclass(frozen=True)
class DeleteDecision:
    action: str  # "keep" | "delete" | "dry_run"
    delay: int = 0
    reason: str = ""
    category: str = ""
    trigger_raid: bool = False


class RaidTracker:
    """In-memory sliding-window tracker for single-bot & multi-bot burst detection."""

    def __init__(self) -> None:
        self._bot_buckets: Dict[Tuple[int, int], Deque[float]] = {}
        self._chat_buckets: Dict[int, Deque[float]] = {}

    def record_and_check(
        self,
        chat_id: int,
        bot_id: Optional[int],
        *,
        threshold: int,
        window_sec: int,
        now: Optional[float] = None,
    ) -> bool:
        if threshold <= 0 or window_sec <= 0:
            return False
        ts = time.monotonic() if now is None else now
        cutoff = ts - window_sec
        hit = False

        if bot_id is not None:
            key = (chat_id, bot_id)
            dq = self._bot_buckets.get(key)
            if dq is None:
                dq = collections.deque(maxlen=max(32, threshold * 2))
                self._bot_buckets[key] = dq
            while dq and dq[0] < cutoff:
                dq.popleft()
            dq.append(ts)
            if len(dq) >= threshold:
                hit = True

        # Per-chat aggregate detector catches coordinated multi-bot raids (2x threshold)
        chat_thr = max(4, threshold * 2)
        cdq = self._chat_buckets.get(chat_id)
        if cdq is None:
            cdq = collections.deque(maxlen=max(64, chat_thr * 2))
            self._chat_buckets[chat_id] = cdq
        while cdq and cdq[0] < cutoff:
            cdq.popleft()
        cdq.append(ts)
        if len(cdq) >= chat_thr:
            hit = True

        if len(self._bot_buckets) > 4096:
            stale = [k for k, v in self._bot_buckets.items() if not v or v[-1] < ts - 300]
            for sk in stale:
                self._bot_buckets.pop(sk, None)
        if len(self._chat_buckets) > 2048:
            stale_c = [k for k, v in self._chat_buckets.items() if not v or v[-1] < ts - 300]
            for sk in stale_c:
                self._chat_buckets.pop(sk, None)
        return hit


def is_anonymous_group_admin(message: dict) -> bool:
    chat = message.get("chat") or {}
    chat_id = chat.get("id")
    sender_chat = message.get("sender_chat") or {}
    sender_chat_id = sender_chat.get("id")
    return chat_id is not None and sender_chat_id is not None and int(sender_chat_id) == int(chat_id)


def is_telegram_system_sender(message: dict) -> bool:
    if message.get("is_automatic_forward"):
        return True
    sender = message.get("from") or {}
    sid = sender.get("id")
    if sid == TELEGRAM_SERVICE_ID:
        return True
    return is_anonymous_group_admin(message)


def has_media(message: dict) -> bool:
    return any(message.get(field) for field in _MEDIA_FIELDS)


def extract_command(message: dict) -> Optional[str]:
    text = message.get("text") or message.get("caption") or ""
    if not text.startswith("/"):
        return None
    # Prefer Telegram's own bot_command entity when present
    entities = message.get("entities") or message.get("caption_entities") or []
    if isinstance(entities, list) and entities:
        first_ent = entities[0]
        if isinstance(first_ent, dict) and first_ent.get("type") == "bot_command" and first_ent.get("offset") == 0:
            length = int(first_ent.get("length") or 0)
            raw = text[1:length].split("@", 1)[0].strip().lower()
            return raw if raw and raw[0].isascii() and raw[0].isalpha() else None
    first = text.split(None, 1)[0]
    cmd = first[1:].split("@", 1)[0].strip().lower()
    if not cmd or not (cmd[0].isascii() and cmd[0].isalpha()):
        return None
    return cmd if all(ch.isascii() and (ch.isalnum() or ch == "_") for ch in cmd) else None


def is_in_night_window(settings: ChatSettings, now_utc: Optional[dt.datetime] = None) -> bool:
    now = now_utc or dt.datetime.now(dt.timezone.utc)
    local_dt = now + dt.timedelta(minutes=settings.night_tz_offset)
    hour = local_dt.hour
    start = settings.night_start % 24
    end = settings.night_end % 24
    if start == end:
        return True
    if start < end:
        return start <= hour < end
    return hour >= start or hour < end


def _matches_list(user: Optional[dict], targets: Set[str]) -> bool:
    if not user or not targets:
        return False
    uid = str(user.get("id", ""))
    uname = str(user.get("username") or "").lower().lstrip("@")
    return (uid and uid in targets) or (uname and uname in targets)


def _is_reply_to_bot(message: dict, self_bot_id: Optional[int]) -> bool:
    rep = message.get("reply_to_message")
    if not isinstance(rep, dict) or is_telegram_system_sender(rep):
        return False
    rep_from = rep.get("from") or {}
    if not rep_from.get("is_bot"):
        return False
    if self_bot_id and rep_from.get("id") == self_bot_id:
        return False
    return True


def _is_reply_to_admin(message: dict, admin_ids: Set[int]) -> bool:
    rep = message.get("reply_to_message")
    if not isinstance(rep, dict):
        return False
    if is_anonymous_group_admin(rep):
        return True
    rep_from = rep.get("from") or {}
    rep_uid = rep_from.get("id")
    return bool(rep_uid and rep_uid in admin_ids)


def evaluate_message(
    message: dict,
    settings: ChatSettings,
    *,
    self_bot_id: Optional[int],
    whitelist: Iterable[str] = (),
    blacklist: Iterable[str] = (),
    cmd_whitelist: Iterable[str] = (),
    admin_ids: Iterable[int] = (),
    raid_tracker: Optional[RaidTracker] = None,
    is_edit: bool = False,
    now_ts: Optional[int] = None,
    now_utc: Optional[dt.datetime] = None,
) -> DeleteDecision:
    """Decide whether a group message should be kept, deleted, or dry-run logged."""
    if not isinstance(message, dict):
        return DeleteDecision("keep", reason="invalid_message")

    now = int(time.time()) if now_ts is None else now_ts
    sender = message.get("from") or {}
    sender_id = sender.get("id")
    sender_is_bot = bool(sender.get("is_bot"))
    via_bot = message.get("via_bot") if isinstance(message.get("via_bot"), dict) else None
    is_inline = via_bot is not None

    # HARD SAFETY: never delete own messages, anonymous group admins, or linked-channel auto-forwards
    if self_bot_id is not None and sender_id == self_bot_id:
        return DeleteDecision("keep", reason="self_message")

    if message.get("pinned_message"):
        return DeleteDecision("keep", reason="pin_service")

    if is_telegram_system_sender(message):
        return DeleteDecision("keep", reason="system_or_anon_admin")

    # Never auto-delete @Channel_Bot send-as-channel posts unless explicitly blacklisted
    bl_set = {x.lower().lstrip("@") for x in blacklist}
    if sender_id == CHANNEL_BOT_ID and not _matches_list(sender, bl_set):
        return DeleteDecision("keep", reason="channel_sender")

    if is_edit and not settings.clean_edited_bots:
        return DeleteDecision("keep", reason="edit_ignored")

    wl_set = {x.lower().lstrip("@") for x in whitelist}
    cmd_wl = {x.lower().lstrip("/") for x in cmd_whitelist}
    adm_set = set(admin_ids)

    mode = settings.mode if settings.mode in MODE_META else "standard"
    if mode == "off":
        return DeleteDecision("keep", reason="mode_off")

    dry = mode == "dry_run"

    def verdict(delay: int, reason: str, category: str, trigger_raid: bool = False) -> DeleteDecision:
        return DeleteDecision(
            action="dry_run" if dry else "delete",
            delay=max(0, int(delay)),
            reason=reason,
            category=category,
            trigger_raid=False if dry else trigger_raid,
        )

    effective_mode = mode
    raid_active = (not dry) and settings.raid_until > now
    if mode == "night" and is_in_night_window(settings, now_utc=now_utc):
        effective_mode = settings.night_mode_target if settings.night_mode_target in MODE_META else "strict"
    if mode == "dry_run":
        effective_mode = "standard"

    chat_id = int((message.get("chat") or {}).get("id") or 0)

    def _check_raid(actor_bot_id: Optional[int]) -> bool:
        if dry or raid_active or raid_tracker is None:
            return False
        if effective_mode == "raid" or (settings.raid_enabled and effective_mode in _AUTO_RAID_MODES):
            return raid_tracker.record_and_check(
                chat_id,
                actor_bot_id,
                threshold=settings.raid_threshold,
                window_sec=settings.raid_window,
            )
        return False

    # Inline `via_bot` result checks (works even when sent by a human user)
    if is_inline:
        if _matches_list(via_bot, wl_set):
            return DeleteDecision("keep", reason="whitelisted_via_bot")
        if _matches_list(via_bot, bl_set):
            return verdict(0, "blacklisted_via_bot", "inline")
        trig = _check_raid(via_bot.get("id"))
        if trig or raid_active:
            return verdict(0, "raid_guard_inline", "inline", trigger_raid=trig)
        if effective_mode == "silent_media" and has_media(message):
            return verdict(0, "inline_media_blocked", "inline")
        if effective_mode in {"inline", "strict", "instant", "whitelist_only"} or (
            settings.clean_inline and effective_mode in {"standard", "night", "raid"}
        ):
            delay = 0 if effective_mode in {"inline", "strict", "instant", "whitelist_only", "raid"} else settings.bot_delay
            return verdict(delay, "inline_via_bot", "inline")

    # Messages sent directly by OTHER bots (Bot-to-Bot Communication Update!)
    if sender_is_bot:
        if _matches_list(sender, wl_set):
            return DeleteDecision("keep", reason="whitelisted_bot")
        if _matches_list(sender, bl_set):
            return verdict(0, "blacklisted_bot", "bot")
        if settings.keep_reply_to_admin and _is_reply_to_admin(message, adm_set) and effective_mode not in {"whitelist_only", "strict"}:
            return DeleteDecision("keep", reason="reply_to_admin")

        triggered_raid = _check_raid(sender_id)
        if triggered_raid or raid_active:
            return verdict(0, "raid_guard", "raid", trigger_raid=triggered_raid)

        if effective_mode == "inline":
            return DeleteDecision("keep", reason="inline_mode_only")

        if effective_mode == "blacklist_only":
            return DeleteDecision("keep", reason="not_blacklisted")

        if effective_mode == "whitelist_only":
            return verdict(0, "not_whitelisted_bot", "bot")

        if effective_mode == "silent_media":
            if has_media(message):
                return verdict(0, "bot_media_blocked", "media")
            return DeleteDecision("keep", reason="bot_text_allowed")

        if effective_mode == "commands":
            if _is_reply_to_bot(message, self_bot_id):
                return verdict(settings.bot_delay, "bot_reply_chain", "command")
            rep = message.get("reply_to_message") or {}
            if isinstance(rep, dict) and extract_command(rep):
                return verdict(settings.bot_delay, "bot_command_reply", "command")
            return DeleteDecision("keep", reason="not_command_reply")

        if effective_mode in {"instant", "strict"}:
            delay = 0 if effective_mode == "instant" else (0 if has_media(message) else min(5, settings.bot_delay))
            return verdict(delay, f"mode_{effective_mode}", "bot")

        if effective_mode in {"standard", "night", "raid"}:
            if settings.clean_media_only:
                if has_media(message):
                    return verdict(settings.bot_delay, "bot_media", "media")
                return DeleteDecision("keep", reason="media_only_setting")
            if settings.clean_bots:
                return verdict(settings.bot_delay, "bot_message", "bot")

        return DeleteDecision("keep", reason="bot_allowed")

    # Messages sent by HUMAN users (command trigger cleanup)
    cmd = extract_command(message)
    if cmd:
        if cmd in cmd_wl:
            return DeleteDecision("keep", reason="whitelisted_command")
        if effective_mode in {"commands", "strict"}:
            delay = min(5, settings.cmd_delay) if effective_mode == "strict" else settings.cmd_delay
            return verdict(delay, f"cmd_/{cmd}", "command")
        if settings.clean_commands and effective_mode in {"standard", "night", "instant"}:
            return verdict(settings.cmd_delay, f"cmd_/{cmd}", "command")

    return DeleteDecision("keep", reason="human_message")
