from __future__ import annotations

import asyncio
import logging
import time
from typing import Dict, List, Optional, Set, Tuple

from .api import TelegramAPI, TelegramAPIError
from .bio import BioFetcher
from .cleaner import CleanerScheduler, TELEGRAM_DELETE_MAX_AGE_SEC
from .db import Database
from .filters import scan_bio, scan_message_links
from .modes import CHANNEL_BOT_ID, MODE_KEYS, MODE_META, RaidTracker, evaluate_message, extract_command, is_telegram_system_sender
from .plugin_loader import CallbackContext, CommandContext, MessageContext, PluginRegistry
from config import Config, parse_ascii_int
from ..utils.emoji import button, custom_emojis_active, esc, pe, rich_btn, rich_messages_active, small_caps
from ..utils.permissions import PermissionCache
from ..utils.ui import (
    diag_card,
    fmt_ago,
    fmt_uptime,
    group_help_redirect_card,
    guards_card,
    help_card,
    modes_card,
    settings_card,
    staff_card,
    start_card,
    stats_card,
)

logger = logging.getLogger(__name__)

_BOT_DELAY_CYCLE = [0, 5, 10, 15, 30, 60, 120, 300, 600]
_CMD_DELAY_CYCLE = [0, 5, 10, 15, 30, 60, 120]
_PANEL_TTL_CYCLE = [0, 15, 30, 60, 90, 180, 300]
_ACTION_CYCLE = ["delete", "warn", "mute", "ban"]


def _bot_display_name(user: dict) -> str:
    uname = user.get("username")
    if uname:
        return f"@{uname}"
    first = str(user.get("first_name") or "").strip()
    return first or str(user.get("id") or "bot")


class BotRouter:
    def __init__(
        self,
        api: TelegramAPI,
        db: Database,
        config: Config,
        scheduler: CleanerScheduler,
        *,
        bot_id: int,
        bot_username: str,
        bio_fetcher: Optional[BioFetcher] = None,
        plugins: Optional[PluginRegistry] = None,
    ) -> None:
        self.api = api
        self.db = db
        self.config = config
        self.scheduler = scheduler
        self.bot_id = bot_id
        self.bot_username = bot_username.lstrip("@")
        self.bio = bio_fetcher or BioFetcher(api, backend="botapi", cache_ttl=config.bio_cache_ttl)
        self.plugins = plugins or PluginRegistry()
        self.perms = PermissionCache(ttl_seconds=120.0)
        self.raid = RaidTracker()
        self.started_at = time.monotonic()
        self._maint_notice_cd: Dict[int, float] = {}
        self._raid_alert_cd: Dict[int, float] = {}
        self._ping_cd: Dict[int, float] = {}
        self._guard_notice_cd: Dict[Tuple[int, int], float] = {}
        self._broadcast_stop = asyncio.Event()
        self._broadcast_running = False
        self._broadcast_task: Optional[asyncio.Task[None]] = None
        if hasattr(self.scheduler, "_on_missing_rights"):
            self.scheduler._on_missing_rights = self.perms.invalidate_chat

    async def shutdown(self) -> None:
        self._broadcast_stop.set()
        if self._broadcast_task and not self._broadcast_task.done():
            try:
                await asyncio.wait_for(self._broadcast_task, timeout=5.0)
            except asyncio.TimeoutError:
                self._broadcast_task.cancel()

    @staticmethod
    def _prune_cd(store: Dict[int, float], now: float, max_age: float = 300.0) -> None:
        if len(store) > 2048:
            stale = [k for k, ts in store.items() if now - ts > max_age]
            for k in stale:
                store.pop(k, None)

    async def _staff_set(self) -> Set[int]:
        db_staff = set(await self.db.list_staff())
        return set(self.config.owner_ids) | set(self.config.staff_ids) | db_staff

    def _is_owner(self, user_id: int) -> bool:
        return user_id in self.config.owner_ids

    async def _is_staff(self, user_id: int) -> bool:
        if user_id in self.config.owner_ids or user_id in self.config.staff_ids:
            return True
        return user_id in set(await self.db.list_staff())

    async def _can_admin_chat(self, chat_id: int, user_id: int, sender_chat_id: Optional[int] = None) -> bool:
        staff = await self._staff_set()
        return await self.perms.is_chat_admin(
            self.api,
            chat_id,
            user_id,
            sender_chat_id=sender_chat_id,
            owner_ids=self.config.owner_ids,
            staff_ids=staff,
        )

    async def _send_temp(
        self,
        chat_id: int,
        text: str,
        *,
        reply_markup: Optional[dict] = None,
        ttl: int = 0,
        thread_id: Optional[int] = None,
        rich: bool = False,
    ) -> Optional[dict]:
        try:
            if rich:
                sent = await self.api.send_rich_message(
                    chat_id,
                    text,
                    fallback_reply_markup=reply_markup,
                    message_thread_id=thread_id,
                )
            else:
                sent = await self.api.send_message(
                    chat_id,
                    text,
                    reply_markup=reply_markup,
                    message_thread_id=thread_id,
                )
            if ttl > 0 and isinstance(sent, dict) and sent.get("message_id"):
                await self.db.schedule_delete(
                    chat_id,
                    int(sent["message_id"]),
                    int(time.time()) + ttl,
                    reason="panel_ttl",
                )
            return sent
        except TelegramAPIError as exc:
            if exc.is_permanent_chat_error:
                await self.db.set_chat_active(chat_id, False)
            logger.debug("Send failed in %s: %s", chat_id, exc.description)
            return None

    async def _edit_card(self, chat_id: int, msg_id: int, rich_html: str, fallback_kb: Optional[dict] = None) -> None:
        try:
            await self.api.edit_rich_message(chat_id, msg_id, rich_html, fallback_reply_markup=fallback_kb)
        except TelegramAPIError:
            pass

    async def _log_global(self, text: str) -> None:
        if self.config.log_chat_id:
            try:
                await self.api.send_message(self.config.log_chat_id, text, disable_notification=True)
            except TelegramAPIError:
                pass

    async def handle_update(self, update: dict) -> None:
        try:
            if "message" in update:
                await self._on_message(update["message"], is_edit=False)
            elif "edited_message" in update:
                await self._on_message(update["edited_message"], is_edit=True)
            elif "callback_query" in update:
                await self._on_callback(update["callback_query"])
            elif "my_chat_member" in update:
                await self._on_my_chat_member(update["my_chat_member"])
            elif "chat_member" in update:
                cm = update["chat_member"]
                cid = (cm.get("chat") or {}).get("id")
                if cid is not None:
                    self.perms.invalidate_chat(int(cid))
        except Exception:
            logger.exception("Unhandled error processing update %s", update.get("update_id"))

    async def _on_my_chat_member(self, mcm: dict) -> None:
        chat = mcm.get("chat") or {}
        chat_id = int(chat.get("id", 0))
        chat_type = str(chat.get("type") or "")
        new_status = str((mcm.get("new_chat_member") or {}).get("status") or "")
        self.perms.invalidate_chat(chat_id)
        if new_status in {"left", "kicked"}:
            await self.db.set_chat_active(chat_id, False)
            return
        banned, reason = await self.db.is_chat_banned(chat_id)
        if banned and chat_type in {"group", "supergroup"}:
            await self.db.add_audit("banned_chat_leave", reason, chat_id=chat_id)
            try:
                await self.api.leave_chat(chat_id)
            except TelegramAPIError:
                pass
            return
        await self.db.upsert_chat(
            chat_id,
            chat_type,
            str(chat.get("title") or ""),
            str(chat.get("username") or ""),
            active=True,
        )
        if new_status in {"member", "administrator"} and chat_type in {"group", "supergroup"}:
            old_status = str((mcm.get("old_chat_member") or {}).get("status") or "")
            if old_status in {"left", "kicked", ""}:
                await self.db.add_audit("joined_group", str(chat.get("title") or ""), chat_id=chat_id)
                await self._log_global(
                    f"{pe('PLUS')} <b>Added to Group</b>\n"
                    f"▸ Title: {esc(chat.get('title') or '')}\n"
                    f"▸ ID: <code>{chat_id}</code>"
                )
                maint = await self.db.get_maintenance()
                text, kb = start_card(self.bot_username, self.config, maint, is_group=True)
                await self._send_temp(chat_id, text, reply_markup=kb, rich=True)

    async def _maybe_send_maint_notice(self, chat_id: int, maint) -> None:
        now = time.monotonic()
        self._prune_cd(self._maint_notice_cd, now)
        last = self._maint_notice_cd.get(chat_id, 0.0)
        if now - last < 60.0:
            return
        self._maint_notice_cd[chat_id] = now
        eta = f" · ETA <code>{esc(maint.eta)}</code>" if maint.eta else ""
        await self._send_temp(
            chat_id,
            f"{pe('WARNING')} <b>Maintenance</b>{eta}\n{esc(maint.reason)}",
            ttl=35,
        )

    async def _on_message(self, message: dict, *, is_edit: bool) -> None:
        chat = message.get("chat") or {}
        chat_id = int(chat.get("id", 0))
        chat_type = str(chat.get("type") or "")
        msg_id = int(message.get("message_id", 0))
        if not chat_id or not msg_id:
            return

        sender = message.get("from") or {}
        sender_id = int(sender.get("id", 0))
        sender_is_bot = bool(sender.get("is_bot"))
        sender_chat_id = (message.get("sender_chat") or {}).get("id")
        is_anon_admin = sender_chat_id is not None and int(sender_chat_id) == chat_id
        is_auto_fwd = bool(message.get("is_automatic_forward"))


        if sender_id == self.bot_id:
            return

        banned, _ = await self.db.is_chat_banned(chat_id)
        if banned and not (sender_id and await self._is_staff(sender_id)):
            return

        await self.db.upsert_chat(
            chat_id,
            chat_type,
            str(chat.get("title") or sender.get("first_name") or ""),
            str(chat.get("username") or sender.get("username") or ""),
            active=True,
        )


        pinned = message.get("pinned_message")
        if isinstance(pinned, dict) and pinned.get("message_id"):
            s_cur = await self.db.get_settings(chat_id)
            await self.db.mark_pinned(chat_id, int(pinned["message_id"]), True, cancel_scheduled=s_cur.keep_pinned)


        text = message.get("text") or ""
        allow_cmd = (not is_edit) and (not sender_is_bot or is_anon_admin)
        cmd = extract_command(message) if allow_cmd else None
        if cmd:
            target_bot = ""
            first_token = text.split(None, 1)[0]
            if "@" in first_token:
                target_bot = first_token.split("@", 1)[1].lower()
            if not target_bot or target_bot == self.bot_username.lower():
                handled = await self._dispatch_command(cmd, message, chat_id, chat_type, sender_id, sender_chat_id)
                if handled:
                    if chat_type in {"group", "supergroup"} and cmd != "del":
                        s_cur = await self.db.get_settings(chat_id)
                        if s_cur.mode != "dry_run":
                            await self.scheduler.schedule_or_dry_run(
                                chat_id=chat_id,
                                message_id=msg_id,
                                delay=0,
                                reason=f"handled_cmd_/{cmd}",
                                bot_id=None,
                                bot_name="",
                                dry_run=False,
                                msg_date=int(message.get("date") or time.time()),
                            )
                    return


        if chat_type in {"group", "supergroup"}:
            if sender_is_bot and not is_edit and not is_anon_admin and not is_auto_fwd and sender_id != 777000:
                await self.db.track_bot_message(
                    chat_id,
                    msg_id,
                    bot_id=sender_id or None,
                    bot_name=_bot_display_name(sender),
                    created_at=int(message.get("date") or time.time()),
                    max_per_chat=self.config.max_tracked_msgs_per_chat,
                )
            await self._evaluate_and_schedule(message, chat_id, is_edit=is_edit)


        if self.plugins.message_hooks:
            mctx = MessageContext(router=self, message=message, chat_id=chat_id, chat_type=chat_type, is_edit=is_edit)
            for hook, pname in self.plugins.message_hooks:
                try:
                    if await hook(mctx):
                        return
                except Exception:
                    logger.exception("Plugin message hook failed (%s)", pname)

    async def _enforce_guard_action(
        self,
        *,
        chat_id: int,
        message_id: int,
        user_id: int,
        is_bot: bool,
        display_name: str,
        action: str,
        label: str,
        detail: str,
        warn_limit: int,
        msg_date: Optional[int],
    ) -> None:

        await self.scheduler.schedule_or_dry_run(
            chat_id=chat_id,
            message_id=message_id,
            delay=0,
            reason=f"{label}:{detail[:40]}",
            bot_id=user_id if is_bot else None,
            bot_name=display_name if is_bot else "",
            dry_run=False,
            msg_date=msg_date,
        )
        await self.db.add_audit(label, f"uid={user_id} {detail}", chat_id=chat_id, actor_id=user_id)

        notice = ""
        if action == "ban" and not is_bot:
            try:
                await self.api.ban_chat_member(chat_id, user_id)
                notice = f"{pe('BAN_BLOCK')} {esc(display_name)} banned — {esc(label)}."
            except TelegramAPIError:
                pass
        elif action == "mute" and not is_bot:
            try:
                await self.api.restrict_chat_member(chat_id, user_id, until_date=int(time.time()) + 3600)
                notice = f"{pe('MUTE')} {esc(display_name)} muted (1h) — {esc(label)}."
            except TelegramAPIError:
                pass
        elif action == "warn" and not is_bot:
            count = await self.db.add_warn(chat_id, user_id, label)
            if count >= max(1, warn_limit):
                try:
                    await self.api.restrict_chat_member(chat_id, user_id, until_date=int(time.time()) + 3600)
                    await self.db.reset_warns(chat_id, user_id)
                    notice = f"{pe('MUTE')} {esc(display_name)} muted (1h) — reached <code>{count}/{warn_limit}</code> warnings."
                except TelegramAPIError:
                    notice = f"{pe('WARNING')} {esc(display_name)} — warning <code>{count}/{warn_limit}</code> ({esc(label)})."
            else:
                notice = f"{pe('WARNING')} {esc(display_name)} — warning <code>{count}/{warn_limit}</code> ({esc(label)})."
        else:
            notice = f"{pe('TRASH')} Removed {esc(display_name)} — {esc(label)}."


        now_m = time.monotonic()
        key = (chat_id, user_id)
        if len(self._guard_notice_cd) > 2048:
            stale = [k for k, ts in self._guard_notice_cd.items() if now_m - ts > 120.0]
            for k in stale:
                self._guard_notice_cd.pop(k, None)
        if notice and now_m - self._guard_notice_cd.get(key, 0.0) >= 20.0:
            self._guard_notice_cd[key] = now_m
            await self._send_temp(chat_id, notice, ttl=18)

    async def _check_link_and_bio_guards(self, message: dict, chat_id: int, *, is_edit: bool) -> bool:

        if is_telegram_system_sender(message):
            return False
        sender = message.get("from") or {}
        sender_id = int(sender.get("id") or 0)
        if not sender_id or sender_id == self.bot_id or sender_id == CHANNEL_BOT_ID:
            return False
        sender_is_bot = bool(sender.get("is_bot"))
        settings = await self.db.get_settings(chat_id)
        if not settings.anti_link and not settings.anti_bio_link:
            return False

        maint = await self.db.get_maintenance()
        if maint.enabled and maint.pause_engine:
            return False

        msg_id = int(message.get("message_id") or 0)
        msg_date = int(message.get("date") or time.time())
        display = _bot_display_name(sender)


        is_admin = False
        if not sender_is_bot:
            is_admin = await self._can_admin_chat(chat_id, sender_id, (message.get("sender_chat") or {}).get("id"))


        wl_bots = set(await self.db.get_bot_list(chat_id, "whitelist")) if sender_is_bot else set()
        bot_whitelisted = sender_is_bot and (
            str(sender_id) in wl_bots or str(sender.get("username") or "").lower() in wl_bots
        )

        link_wl = await self.db.get_filter_list(chat_id, "link_wl")


        if settings.anti_link and not is_admin and not bot_whitelisted:
            if not sender_is_bot or settings.link_bots_always:
                hit = scan_message_links(
                    message,
                    allowed_domains=link_wl,
                    block_invites=settings.link_block_invites,
                    block_shorteners=settings.link_block_shorteners,
                    block_mentions=settings.link_block_mentions,
                    self_username=self.bot_username,
                )
                if hit:
                    action = "delete" if sender_is_bot else settings.link_action
                    label = f"bot_{hit.kind}" if sender_is_bot else f"anti_{hit.kind}"
                    await self._enforce_guard_action(
                        chat_id=chat_id,
                        message_id=msg_id,
                        user_id=sender_id,
                        is_bot=sender_is_bot,
                        display_name=display,
                        action=action,
                        label=label,
                        detail=hit.domain or hit.match,
                        warn_limit=settings.warn_limit,
                        msg_date=msg_date,
                    )
                    return True


        if settings.anti_bio_link and not sender_is_bot and not is_edit:
            if settings.bio_exempt_admins and is_admin:
                return False
            bio_wl = set(await self.db.get_filter_list(chat_id, "bio_wl"))
            if str(sender_id) in bio_wl or str(sender.get("username") or "").lower() in bio_wl:
                return False
            bio_text = await self.bio.get_bio(sender_id)
            if bio_text:
                bio_kw = await self.db.get_filter_list(chat_id, "bio_kw")
                bhit = scan_bio(
                    bio_text,
                    allowed_domains=link_wl,
                    banned_keywords=bio_kw,
                    check_invites=settings.bio_check_invites,
                    block_mentions=settings.bio_block_mentions,
                )
                if bhit:
                    await self._enforce_guard_action(
                        chat_id=chat_id,
                        message_id=msg_id,
                        user_id=sender_id,
                        is_bot=False,
                        display_name=display,
                        action=settings.bio_action,
                        label=bhit.kind,
                        detail=bhit.domain or bhit.match,
                        warn_limit=settings.warn_limit,
                        msg_date=msg_date,
                    )
                    return True

        return False

    async def _evaluate_and_schedule(self, message: dict, chat_id: int, *, is_edit: bool) -> None:

        if await self._check_link_and_bio_guards(message, chat_id, is_edit=is_edit):
            return

        settings = await self.db.get_settings(chat_id)
        if settings.mode == "off":
            return
        maint = await self.db.get_maintenance()
        if maint.enabled and maint.pause_engine:
            return

        wl = await self.db.get_bot_list(chat_id, "whitelist")
        bl = await self.db.get_bot_list(chat_id, "blacklist")
        cmd_wl = await self.db.get_cmd_whitelist(chat_id)
        admins = await self.perms.get_admin_ids(self.api, chat_id) if settings.keep_reply_to_admin else set()

        decision = evaluate_message(
            message,
            settings,
            self_bot_id=self.bot_id,
            whitelist=wl,
            blacklist=bl,
            cmd_whitelist=cmd_wl,
            admin_ids=admins,
            raid_tracker=self.raid,
            is_edit=is_edit,
        )

        sender = message.get("from") or {}
        via_bot = message.get("via_bot") or {}
        if decision.trigger_raid and decision.action != "dry_run":
            until = int(time.time()) + settings.raid_duration
            await self.db.update_settings(chat_id, raid_until=until)
            await self.db.add_audit(
                "raid_triggered",
                f"bot={_bot_display_name(sender)} duration={settings.raid_duration}s",
                chat_id=chat_id,
            )
            now_m = time.monotonic()
            self._prune_cd(self._raid_alert_cd, now_m)
            if now_m - self._raid_alert_cd.get(chat_id, 0.0) > 45.0:
                self._raid_alert_cd[chat_id] = now_m
                alert = (
                    f"{pe('WARNING')} <b>Anti-Raid</b>\n"
                    f"Spam burst from <b>{esc(_bot_display_name(sender))}</b> — "
                    f"instant purge for <code>{settings.raid_duration}s</code>."
                )
                await self._send_temp(chat_id, alert, ttl=30)
                if settings.log_chat_id:
                    await self._send_temp(settings.log_chat_id, f"{alert}\n▸ Chat: <code>{chat_id}</code>")

        if decision.action == "keep":
            return

        actor_bot = via_bot if decision.category == "inline" and via_bot else (sender if sender.get("is_bot") else {})
        bot_id = int(actor_bot["id"]) if actor_bot.get("id") else None
        bot_name = _bot_display_name(actor_bot) if actor_bot else ""
        await self.scheduler.schedule_or_dry_run(
            chat_id=chat_id,
            message_id=int(message["message_id"]),
            delay=decision.delay,
            reason=decision.reason,
            bot_id=bot_id,
            bot_name=bot_name,
            dry_run=(decision.action == "dry_run"),
            log_chat_id=settings.log_chat_id,
            msg_date=int(message.get("date") or time.time()),
        )

    async def _dispatch_command(
        self,
        cmd: str,
        message: dict,
        chat_id: int,
        chat_type: str,
        user_id: int,
        sender_chat_id: Optional[int],
    ) -> bool:
        text = message.get("text") or ""
        parts = text.split()
        args = parts[1:]
        is_group = chat_type in {"group", "supergroup"}

        thread_id = message.get("message_thread_id") if message.get("is_topic_message") else None
        is_staff = await self._is_staff(user_id)
        is_owner = self._is_owner(user_id)


        maint = await self.db.get_maintenance()
        public_cmds = {"start", "help", "ping"}
        if maint.enabled and not is_staff and cmd not in public_cmds:
            await self._maybe_send_maint_notice(chat_id, maint)
            return True


        plugin_cmd = self.plugins.commands.get(cmd)
        if plugin_cmd is not None:
            if plugin_cmd.dm_only and is_group:
                await self._send_temp(chat_id, f"{pe('LOCK')} Open me in DM to use <code>/{esc(cmd)}</code>.", ttl=15, thread_id=thread_id)
                return True
            if plugin_cmd.group_only and not is_group:
                await self._send_temp(chat_id, f"{pe('INFO')} Add me to a group as Admin to use <code>/{esc(cmd)}</code>.")
                return True
            if plugin_cmd.staff_only and not is_staff:
                return True
            if plugin_cmd.owner_only and not is_owner:
                await self._send_temp(chat_id, f"{pe('LOCK')} Owner-only command.", ttl=15, thread_id=thread_id)
                return True
            if plugin_cmd.admin_only and is_group and not await self._can_admin_chat(chat_id, user_id, sender_chat_id=sender_chat_id):
                await self._send_temp(chat_id, f"{pe('LOCK')} Group admins only.", ttl=15, thread_id=thread_id)
                return True
            pctx = CommandContext(
                router=self,
                message=message,
                chat_id=chat_id,
                chat_type=chat_type,
                user_id=user_id,
                sender_chat_id=sender_chat_id,
                cmd=cmd,
                args=args,
                raw_text=text,
                is_group=is_group,
                is_staff=is_staff,
                is_owner=is_owner,
                thread_id=thread_id,
            )
            await plugin_cmd.handler(pctx)
            return True


        if cmd == "start":

            if not is_group and args:
                payload = args[0].strip().lower()
                dl_map = {
                    "help": "overview",
                    "overview": "overview",
                    "admin": "admin",
                    "modes": "modes",
                    "guards": "guards",
                    "b2b": "b2b",
                    "setup": "b2b",
                    "staff": "staff",
                }
                if payload in dl_map:
                    t, kb = help_card(dl_map[payload], maint, is_staff=is_staff)
                    await self._send_temp(chat_id, t, reply_markup=kb, thread_id=thread_id, rich=True)
                    return True
            t, kb = start_card(self.bot_username, self.config, maint, is_group=is_group)
            await self._send_temp(chat_id, t, reply_markup=kb, ttl=(90 if is_group else 0), thread_id=thread_id, rich=True)
            return True

        if cmd == "help":
            if is_group and self.bot_username:
                t, kb = group_help_redirect_card(self.bot_username)
                await self._send_temp(chat_id, t, reply_markup=kb, ttl=45, thread_id=thread_id, rich=True)
                return True
            t, kb = help_card("overview", maint, is_staff=is_staff)
            await self._send_temp(chat_id, t, reply_markup=kb, ttl=(120 if is_group else 0), thread_id=thread_id, rich=True)
            return True

        if cmd == "ping":
            now_m = time.monotonic()
            self._prune_cd(self._ping_cd, now_m, max_age=60.0)
            if not is_staff and now_m - self._ping_cd.get(user_id, 0.0) < 5.0:
                return True
            self._ping_cd[user_id] = now_m
            api_ms = await self.api.ping()
            db_ms = await self.db.ping()
            q = await self.db.queue_depth()
            await self._send_temp(
                chat_id,
                f"{pe('PING')} <code>{api_ms:.0f} ms</code> · DB <code>{db_ms:.1f} ms</code> · Q <code>{q}</code> · {fmt_uptime(time.monotonic() - self.started_at)}",
                ttl=(30 if is_group else 0),
                thread_id=thread_id,
            )
            return True


        if cmd in {"staff", "gstats"}:
            if not is_staff:
                return True
            if is_group:
                await self._send_temp(chat_id, f"{pe('LOCK')} Open me in DM to use <code>/{cmd}</code>.", ttl=15, thread_id=thread_id)
                return True
            await self._cmd_staff(chat_id, thread_id)
            return True

        if cmd == "maintenance":
            if not is_staff:
                return True
            await self._cmd_maintenance(chat_id, user_id, args, thread_id)
            return True

        if cmd == "notice":
            if not is_staff:
                return True
            val = text.split(None, 1)[1].strip() if len(parts) > 1 else ""
            if not val or val.lower() in {"off", "clear", "none"}:
                await self.db.set_maintenance(notice="", updated_by=user_id)
                await self._send_temp(chat_id, f"{pe('CHECK_CIRCLE')} Staff notice cleared.", thread_id=thread_id)
            else:
                await self.db.set_maintenance(notice=val, updated_by=user_id)
                await self.db.add_audit("notice_set", val[:120], actor_id=user_id)
                await self._send_temp(chat_id, f"{pe('MEGAPHONE')} Staff notice updated:\n<blockquote>{esc(val[:400])}</blockquote>", thread_id=thread_id)
            return True

        if cmd == "broadcast":
            if not is_staff:
                return True
            await self._cmd_broadcast(message, chat_id, user_id, args, thread_id)
            return True

        if cmd == "announce":
            if not is_staff:
                return True
            target_chat = parse_ascii_int(args[0]) if len(args) >= 2 else None
            if target_chat is None:
                await self._send_temp(chat_id, "Usage: <code>/announce &lt;chat_id&gt; &lt;text&gt;</code>", thread_id=thread_id)
                return True
            msg_body = text.split(None, 2)[2]
            try:
                await self.api.send_message(
                    target_chat,
                    f"{pe('MEGAPHONE')} <b>{small_caps('STAFF MESSAGE')}</b>\n\n{esc(msg_body)}",
                )
                await self.db.add_audit("announce", f"to={target_chat}", chat_id=target_chat, actor_id=user_id)
                await self._send_temp(chat_id, f"{pe('CHECK_CIRCLE')} Sent to <code>{target_chat}</code>.", thread_id=thread_id)
            except TelegramAPIError as exc:
                await self._send_temp(chat_id, f"{pe('CLOSE')} Failed: <code>{esc(exc.description)}</code>", thread_id=thread_id)
            return True

        if cmd in {"gban", "gunban"}:
            if not is_staff:
                return True
            target_chat = parse_ascii_int(args[0]) if args else None
            if target_chat is None:
                await self._send_temp(chat_id, f"Usage: <code>/{cmd} &lt;chat_id&gt; [reason]</code>", thread_id=thread_id)
                return True
            if cmd == "gban":
                reason = " ".join(args[1:]) if len(args) > 1 else "Policy violation"
                await self.db.set_chat_ban(target_chat, True, reason)
                await self.db.add_audit("gban", reason, chat_id=target_chat, actor_id=user_id)
                try:
                    await self.api.leave_chat(target_chat)
                except TelegramAPIError:
                    pass
                await self._send_temp(chat_id, f"{pe('BAN_BLOCK')} Chat <code>{target_chat}</code> banned &amp; left.", thread_id=thread_id)
            else:
                await self.db.set_chat_ban(target_chat, False, "")
                await self.db.add_audit("gunban", "", chat_id=target_chat, actor_id=user_id)
                await self._send_temp(chat_id, f"{pe('CHECK_CIRCLE')} Chat <code>{target_chat}</code> unbanned.", thread_id=thread_id)
            return True

        if cmd in {"staffadd", "staffrm", "stafflist"}:
            if not is_staff:
                return True
            if not is_owner and cmd != "stafflist":
                await self._send_temp(chat_id, f"{pe('LOCK')} Owner-only command.", thread_id=thread_id)
                return True
            if cmd == "stafflist":
                if is_group:
                    await self._send_temp(chat_id, f"{pe('LOCK')} Open me in DM to use <code>/stafflist</code>.", ttl=15, thread_id=thread_id)
                    return True
                db_st = await self.db.list_staff()
                await self._send_temp(
                    chat_id,
                    f"{pe('CROWN')} <b>{small_caps('STAFF LIST')}</b>\n\n"
                    f"▸ <b>Owners:</b> <code>{', '.join(map(str, sorted(self.config.owner_ids))) or 'none'}</code>\n"
                    f"▸ <b>Env Staff:</b> <code>{', '.join(map(str, sorted(self.config.staff_ids))) or 'none'}</code>\n"
                    f"▸ <b>DB Staff:</b> <code>{', '.join(map(str, db_st)) or 'none'}</code>",
                    thread_id=thread_id,
                )
            else:
                uid = parse_ascii_int(args[0]) if args else None
                if uid is None or uid <= 0:
                    await self._send_temp(chat_id, f"Usage: <code>/{cmd} &lt;user_id&gt;</code>", thread_id=thread_id)
                elif cmd == "staffadd":
                    await self.db.add_staff(uid, added_by=user_id)
                    await self.db.add_audit("staff_add", f"uid={uid}", actor_id=user_id)
                    await self._send_temp(chat_id, f"{pe('CHECK_CIRCLE')} Added <code>{uid}</code> as staff.", thread_id=thread_id)
                else:
                    ok = await self.db.remove_staff(uid)
                    await self.db.add_audit("staff_rm", f"uid={uid} ok={ok}", actor_id=user_id)
                    await self._send_temp(chat_id, f"{pe('CHECK_CIRCLE') if ok else pe('INFO')} Removed <code>{uid}</code>: {ok}.", thread_id=thread_id)
            return True

        if cmd == "chatinfo":
            if not is_staff:
                return True
            if is_group:
                await self._send_temp(chat_id, f"{pe('LOCK')} Open me in DM to use <code>/chatinfo</code>.", ttl=15, thread_id=thread_id)
                return True
            parsed = parse_ascii_int(args[0]) if args else None
            target = parsed if parsed is not None else chat_id
            row = await self.db.get_chat_row(target)
            if not row:
                await self._send_temp(chat_id, f"{pe('INFO')} Chat <code>{target}</code> not found.", thread_id=thread_id)
                return True
            s = await self.db.get_settings(target)
            st = await self.db.get_chat_stats(target)
            await self._send_temp(
                chat_id,
                f"{pe('INFO')} <b>{small_caps('CHAT INFO')}</b>\n\n"
                f"▸ <b>Title:</b> {esc(row['title'])}\n"
                f"▸ <b>ID:</b> <code>{target}</code> ({esc(row['chat_type'])})\n"
                f"▸ <b>Active:</b> {bool(row['active'])} · <b>Banned:</b> {bool(row['banned'])}\n"
                f"▸ <b>Mode:</b> <code>{esc(s.mode)}</code> · <b>Timers:</b> {s.bot_delay}s/{s.cmd_delay}s\n"
                f"▸ <b>Deleted:</b> <code>{st['total_deleted']}</code> · <b>Seen:</b> <code>{st['total_bot_seen']}</code>\n"
                f"▸ <b>Last Active:</b> {fmt_ago(row['last_seen_at'])}",
                thread_id=thread_id,
            )
            return True

        if cmd == "audit":
            if not is_staff:
                return True
            if is_group:
                await self._send_temp(chat_id, f"{pe('LOCK')} Open me in DM to use <code>/audit</code>.", ttl=15, thread_id=thread_id)
                return True
            lim_val = parse_ascii_int(args[0]) if args else None
            lim = lim_val if (lim_val is not None and lim_val > 0) else 12
            events = await self.db.get_audit(lim)
            lines = [
                f"• <code>{esc(e['event'])}</code> ({fmt_ago(e['ts'])}) chat={e['chat_id'] or '-'} {esc(e['detail'][:80])}"
                for e in events
            ] or ["<i>Empty.</i>"]
            await self._send_temp(
                chat_id,
                f"{pe('RULES')} <b>{small_caps('RECENT AUDIT LOG')}</b>\n\n" + "\n".join(lines),
                thread_id=thread_id,
            )
            return True


        group_cmds = {
            "settings", "panel", "modes", "mode", "stats", "diag", "cleanbots", "purge",
            "wl", "bl", "cmdwl", "timer", "cmdtimer", "panelttl", "botttl", "setlog", "clearlog", "night", "raid",
            "guards", "link", "linkaction", "linkwl", "bio", "bioaction", "biowl", "biokw", "warnlimit",
            "reload", "del", "warns", "resetwarns", "mute", "unmute", "ban", "unban", "kick",
        }
        if cmd not in group_cmds:
            return False

        if not is_group:
            await self._send_temp(chat_id, f"{pe('INFO')} Add me to a group as Admin to use <code>/{esc(cmd)}</code>.")
            return True

        if not await self._can_admin_chat(chat_id, user_id, sender_chat_id=sender_chat_id):
            await self._send_temp(chat_id, f"{pe('LOCK')} Group admins only.", ttl=15, thread_id=thread_id)
            return True

        if cmd in {"settings", "panel"}:
            await self._send_settings_panel(chat_id, thread_id=thread_id)
            return True

        if cmd == "reload":
            admins = await self.perms.get_admin_ids(self.api, chat_id, force=True)
            rights = await self.perms.get_bot_rights(self.api, chat_id, self.bot_id, force=True)
            del_txt = "ok" if rights.can_delete_messages else "missing delete right"
            await self._send_temp(
                chat_id,
                f"{pe('REFRESH')} Refreshed <code>{len(admins)}</code> admin(s) · status: <code>{esc(del_txt)}</code>",
                ttl=20,
                thread_id=thread_id,
            )
            return True

        if cmd in {"del", "warns", "resetwarns", "mute", "unmute", "ban", "unban", "kick"}:
            await self._cmd_group_moderation(cmd, message, chat_id, user_id, args, thread_id)
            return True

        if cmd == "modes":
            s = await self.db.get_settings(chat_id)
            t, kb = modes_card(s.mode)
            await self._send_temp(chat_id, t, reply_markup=kb, ttl=s.panel_ttl, thread_id=thread_id, rich=True)
            return True

        if cmd == "guards":
            await self._send_guards_panel(chat_id, thread_id=thread_id)
            return True

        if cmd in {"link", "bio"}:
            if not args or args[0].lower() not in {"on", "off"}:
                await self._send_temp(chat_id, f"Usage: <code>/{cmd} on|off</code>", ttl=20, thread_id=thread_id)
                return True
            flag = args[0].lower() == "on"
            field = "anti_link" if cmd == "link" else "anti_bio_link"
            await self.db.update_settings(chat_id, **{field: flag})
            await self._send_temp(chat_id, f"{pe('CHECK_CIRCLE') if flag else pe('CLOSE')} <code>{field}</code> → {'On' if flag else 'Off'}", ttl=20, thread_id=thread_id)
            return True

        if cmd in {"linkaction", "bioaction"}:
            if not args or args[0].lower() not in _ACTION_CYCLE:
                await self._send_temp(chat_id, f"Usage: <code>/{cmd} delete|warn|mute|ban</code>", ttl=20, thread_id=thread_id)
                return True
            val = args[0].lower()
            field = "link_action" if cmd == "linkaction" else "bio_action"
            await self.db.update_settings(chat_id, **{field: val})
            await self._send_temp(chat_id, f"{pe('SHIELD')} <code>{field}</code> → <code>{val}</code>", ttl=20, thread_id=thread_id)
            return True

        if cmd in {"linkwl", "biowl", "biokw"}:
            kind_map = {"linkwl": "link_wl", "biowl": "bio_wl", "biokw": "bio_kw"}
            await self._cmd_filter_list(chat_id, user_id, kind_map[cmd], cmd, args, thread_id)
            return True

        if cmd == "warnlimit":
            val = parse_ascii_int(args[0]) if args else None
            if val is None or not (1 <= val <= 10):
                await self._send_temp(chat_id, "Usage: <code>/warnlimit &lt;1..10&gt;</code>", ttl=20, thread_id=thread_id)
                return True
            await self.db.update_settings(chat_id, warn_limit=val)
            await self._send_temp(chat_id, f"{pe('WARNING')} Warn limit → <code>{val}</code>", ttl=20, thread_id=thread_id)
            return True

        if cmd == "mode":
            if not args or args[0].lower() not in MODE_META:
                await self._send_temp(
                    chat_id,
                    f"{pe('INFO')} Available modes:\n<code>{', '.join(MODE_KEYS)}</code>",
                    ttl=30,
                    thread_id=thread_id,
                )
                return True
            new_mode = args[0].lower()
            s = await self.db.update_settings(chat_id, mode=new_mode, raid_until=0)
            await self.db.add_audit("mode_change", new_mode, chat_id=chat_id, actor_id=user_id)
            lbl, icon, desc = MODE_META[new_mode]
            await self._send_temp(
                chat_id,
                f"{pe(icon)} Mode switched to <b>{esc(lbl)}</b> (<code>{esc(new_mode)}</code>)\n<i>{esc(desc)}</i>",
                ttl=25,
                thread_id=thread_id,
            )
            return True

        if cmd == "stats":
            s = await self.db.get_settings(chat_id)
            row = await self.db.get_chat_row(chat_id) or {}
            st = await self.db.get_chat_stats(chat_id)
            t, kb = stats_card(str(row.get("title") or ""), s, st)
            await self._send_temp(chat_id, t, reply_markup=kb, ttl=s.panel_ttl, thread_id=thread_id, rich=True)
            return True

        if cmd == "diag":
            s = await self.db.get_settings(chat_id)
            rights = await self.perms.get_bot_rights(self.api, chat_id, self.bot_id, force=True)
            rtt = await self.api.ping()
            q = await self.db.queue_depth()
            t, kb = diag_card(
                s,
                rights,
                api_rtt_ms=rtt,
                queue_depth=q,
                emoji_active=custom_emojis_active(),
                rich_active=rich_messages_active(),
                bio_backend=self.bio.active_backend,
            )
            await self._send_temp(chat_id, t, reply_markup=kb, ttl=s.panel_ttl, thread_id=thread_id, rich=True)
            return True

        if cmd in {"cleanbots", "purge"}:
            lim_parsed = parse_ascii_int(args[0]) if args else None
            limit = max(1, min(500, lim_parsed if lim_parsed is not None else 50))
            s = await self.db.get_settings(chat_id)
            cutoff = int(time.time()) - TELEGRAM_DELETE_MAX_AGE_SEC
            ids = await self.db.get_recent_tracked_bot_msgs(
                chat_id, limit=limit, skip_pinned=s.keep_pinned, min_age_ts=cutoff
            )
            if not ids:
                await self._send_temp(chat_id, f"{pe('INFO')} No recent tracked bot messages to purge.", ttl=20, thread_id=thread_id)
                return True
            try:
                deleted = await self.api.delete_messages(chat_id, ids)
                await self.db.remove_scheduled(chat_id, ids)
                await self.db.remove_tracked(chat_id, ids)
                await self.db.record_deleted(chat_id, deleted)
                await self.db.add_audit("manual_purge", f"deleted={deleted}", chat_id=chat_id, actor_id=user_id)
                await self._send_temp(chat_id, f"{pe('TRASH')} Purged <code>{deleted}</code> tracked bot message(s).", ttl=20, thread_id=thread_id)
            except TelegramAPIError as exc:
                await self._send_temp(chat_id, f"{pe('CLOSE')} Purge failed: <code>{esc(exc.description)}</code>", ttl=20, thread_id=thread_id)
            return True

        if cmd in {"wl", "bl"}:
            list_type = "whitelist" if cmd == "wl" else "blacklist"
            await self._cmd_bot_list(message, chat_id, user_id, list_type, args, thread_id)
            return True

        if cmd == "cmdwl":
            await self._cmd_cmd_whitelist(chat_id, user_id, args, thread_id)
            return True

        if cmd in {"timer", "cmdtimer", "panelttl", "botttl"}:
            raw_val = parse_ascii_int(args[0]) if args else None
            if raw_val is None:
                await self._send_temp(chat_id, f"Usage: <code>/{cmd} &lt;0..3600&gt;</code>", ttl=20, thread_id=thread_id)
                return True
            val = max(0, min(3600, raw_val))
            field_name = "bot_delay" if cmd == "timer" else ("cmd_delay" if cmd == "cmdtimer" else "panel_ttl")
            await self.db.update_settings(chat_id, **{field_name: val})
            label = "off (keep)" if (field_name == "panel_ttl" and val == 0) else f"{val}s"
            await self._send_temp(chat_id, f"{pe('TIMER')} Set <code>{field_name}</code> to <code>{label}</code>.", ttl=20, thread_id=thread_id)
            return True

        if cmd == "setlog":
            target_log = parse_ascii_int(args[0]) if args else None
            if target_log is None:
                await self._send_temp(chat_id, "Usage: <code>/setlog &lt;channel_or_group_id&gt;</code>", ttl=20, thread_id=thread_id)
                return True

            if not is_staff and target_log != chat_id:
                try:
                    cm = await self.api.get_chat_member(target_log, user_id)
                    if str(cm.get("status") or "") not in {"creator", "administrator"}:
                        await self._send_temp(chat_id, f"{pe('LOCK')} You must be an Admin in the target log chat.", ttl=25, thread_id=thread_id)
                        return True
                except TelegramAPIError:
                    await self._send_temp(chat_id, f"{pe('WARNING')} Add me to the target log chat as Admin first.", ttl=25, thread_id=thread_id)
                    return True
            await self.db.update_settings(chat_id, log_chat_id=target_log)
            await self.db.add_audit("setlog", f"log={target_log}", chat_id=chat_id, actor_id=user_id)
            await self._send_temp(chat_id, f"{pe('CHECK_CIRCLE')} Log chat set to <code>{target_log}</code>.", ttl=20, thread_id=thread_id)
            return True

        if cmd == "clearlog":
            await self.db.update_settings(chat_id, log_chat_id=None)
            await self._send_temp(chat_id, f"{pe('CHECK_CIRCLE')} Log chat cleared.", ttl=20, thread_id=thread_id)
            return True

        if cmd == "night":
            sh = parse_ascii_int(args[0]) if len(args) >= 2 else None
            eh = parse_ascii_int(args[1]) if len(args) >= 2 else None
            if sh is None or eh is None or not (0 <= sh <= 23 and 0 <= eh <= 23):
                await self._send_temp(
                    chat_id,
                    "Usage: <code>/night &lt;start_hr 0-23&gt; &lt;end_hr 0-23&gt; [tz_offset_min=330]</code>",
                    ttl=25,
                    thread_id=thread_id,
                )
                return True
            tz_parsed = parse_ascii_int(args[2]) if len(args) >= 3 else 330
            tz = max(-720, min(840, tz_parsed if tz_parsed is not None else 330))
            await self.db.update_settings(chat_id, night_start=sh, night_end=eh, night_tz_offset=tz, mode="night")
            await self._send_temp(
                chat_id,
                f"{pe('CLOCK')} Night Guard active: <code>{sh:02d}:00–{eh:02d}:00</code> (UTC{tz:+d}m).",
                ttl=25,
                thread_id=thread_id,
            )
            return True

        if cmd == "raid":
            thr_p = parse_ascii_int(args[0]) if len(args) >= 2 else None
            win_p = parse_ascii_int(args[1]) if len(args) >= 2 else None
            if thr_p is None or win_p is None:
                await self._send_temp(chat_id, "Usage: <code>/raid &lt;msgs&gt; &lt;window_sec&gt; [duration_sec]</code>", ttl=25, thread_id=thread_id)
                return True
            dur_p = parse_ascii_int(args[2]) if len(args) >= 3 else 120
            thr = max(2, min(50, thr_p))
            win = max(3, min(120, win_p))
            dur = max(15, min(3600, dur_p if dur_p is not None else 120))
            await self.db.update_settings(chat_id, raid_enabled=True, raid_threshold=thr, raid_window=win, raid_duration=dur)
            await self._send_temp(
                chat_id,
                f"{pe('WARNING')} Anti-Raid tuned: <code>{thr} msgs / {win}s</code> → instant purge <code>{dur}s</code>.",
                ttl=25,
                thread_id=thread_id,
            )
            return True

        return False

    @staticmethod
    def _parse_duration_sec(token: str) -> Optional[int]:
        s = token.strip().lower()
        if not s:
            return None
        mult = 1
        if s.endswith(("s", "m", "h", "d")):
            unit = s[-1]
            s = s[:-1]
            mult = {"s": 1, "m": 60, "h": 3600, "d": 86400}[unit]
        val = parse_ascii_int(s)
        if val is None or val <= 0:
            return None
        return min(365 * 86400, val * mult)

    async def _require_admin_right(self, chat_id: int, user_id: int, right: str, sender_chat_id: Optional[int]) -> bool:
        if await self._is_staff(user_id) or (sender_chat_id is not None and int(sender_chat_id) == chat_id):
            return True
        try:
            member = await self.api.get_chat_member(chat_id, user_id)
        except TelegramAPIError:
            return False
        status = str((member or {}).get("status") or "")
        if status == "creator":
            return True
        if status == "administrator":
            return bool((member or {}).get(right))
        return False

    async def _resolve_mod_target(self, message: dict, args: List[str]) -> Tuple[Optional[int], str, List[str]]:
        if args:
            uid = parse_ascii_int(args[0])
            if uid is not None and uid > 0:
                return uid, str(uid), args[1:]
        rep = message.get("reply_to_message")
        if isinstance(rep, dict) and not (rep.get("forum_topic_created") or rep.get("forum_topic_edited")):
            if is_telegram_system_sender(rep):
                return None, "", args
            rf = rep.get("from") or {}
            rid = rf.get("id")
            if rid and int(rid) != CHANNEL_BOT_ID:
                return int(rid), _bot_display_name(rf), args
        return None, "", args

    async def _cmd_group_moderation(
        self,
        cmd: str,
        message: dict,
        chat_id: int,
        actor_id: int,
        args: List[str],
        thread_id: Optional[int],
    ) -> None:
        sender_chat_id = (message.get("sender_chat") or {}).get("id")
        if cmd == "del":
            if not await self._require_admin_right(chat_id, actor_id, "can_delete_messages", sender_chat_id):
                await self._send_temp(chat_id, f"{pe('LOCK')} Requires delete permission.", ttl=15, thread_id=thread_id)
                return
            rep = message.get("reply_to_message")
            if not isinstance(rep, dict) or not rep.get("message_id") or rep.get("forum_topic_created") or rep.get("forum_topic_edited"):
                await self._send_temp(chat_id, "Reply to a message with <code>/del</code>.", ttl=15, thread_id=thread_id)
                return
            ids = [int(rep["message_id"]), int(message["message_id"])]
            try:
                await self.api.delete_messages(chat_id, ids)
                await self.db.remove_tracked(chat_id, ids)
            except TelegramAPIError as exc:
                await self._send_temp(chat_id, f"{pe('CLOSE')} Failed: <code>{esc(exc.description)}</code>", ttl=15, thread_id=thread_id)
            return

        if cmd in {"mute", "unmute", "ban", "unban", "kick"}:
            if not await self._require_admin_right(chat_id, actor_id, "can_restrict_members", sender_chat_id):
                await self._send_temp(chat_id, f"{pe('LOCK')} Requires restrict/ban permission.", ttl=15, thread_id=thread_id)
                return

        target_id, target_name, rest = await self._resolve_mod_target(message, args)
        if target_id is None:
            await self._send_temp(chat_id, f"Reply to a user or pass <code>user_id</code> for <code>/{cmd}</code>.", ttl=18, thread_id=thread_id)
            return

        if cmd == "warns":
            count, reason = await self.db.get_warns(chat_id, target_id)
            s = await self.db.get_settings(chat_id)
            extra = f" · last: <code>{esc(reason)}</code>" if reason else ""
            await self._send_temp(
                chat_id,
                f"{pe('WARNING')} {esc(target_name)}: <code>{count}/{s.warn_limit}</code> warning(s){extra}",
                ttl=25,
                thread_id=thread_id,
            )
            return

        if cmd == "resetwarns":
            await self.db.reset_warns(chat_id, target_id)
            await self.db.add_audit("resetwarns", f"uid={target_id}", chat_id=chat_id, actor_id=actor_id)
            await self._send_temp(chat_id, f"{pe('CHECK_CIRCLE')} Warnings cleared for {esc(target_name)}.", ttl=20, thread_id=thread_id)
            return


        if target_id in {self.bot_id, TELEGRAM_SERVICE_ID, CHANNEL_BOT_ID, 1087968824}:
            await self._send_temp(chat_id, f"{pe('LOCK')} Cannot target this bot or Telegram system accounts.", ttl=15, thread_id=thread_id)
            return
        if cmd in {"mute", "ban", "kick"} and target_id == actor_id:
            await self._send_temp(chat_id, f"{pe('LOCK')} Cannot moderate yourself.", ttl=15, thread_id=thread_id)
            return
        if cmd in {"mute", "unmute", "ban", "unban", "kick"}:
            try:
                admins = {
                    int((m.get("user") or {}).get("id"))
                    for m in await self.api.get_chat_administrators(chat_id)
                    if (m.get("user") or {}).get("id")
                }
            except TelegramAPIError:
                admins = await self.perms.get_admin_ids(self.api, chat_id)
            if target_id in admins or await self._is_staff(target_id):
                await self._send_temp(chat_id, f"{pe('LOCK')} Cannot moderate an admin.", ttl=15, thread_id=thread_id)
                return

        try:
            before = await self.api.get_chat_member(chat_id, target_id) if cmd in {"mute", "unmute", "ban", "unban", "kick"} else {}
            b_st = str((before or {}).get("status") or "")
            b_in = bool((before or {}).get("is_member", True))
            if cmd == "mute":
                if b_st == "kicked":
                    await self._send_temp(chat_id, f"{pe('INFO')} {esc(target_name)} is already banned.", ttl=20, thread_id=thread_id)
                    return
                if b_st == "left" or (b_st == "restricted" and not b_in):
                    await self._send_temp(chat_id, f"{pe('INFO')} {esc(target_name)} is not in the group.", ttl=20, thread_id=thread_id)
                    return
                dur: Optional[int] = None
                if rest:
                    dur = self._parse_duration_sec(rest[0])
                    if dur is None or dur < 30:
                        await self._send_temp(
                            chat_id,
                            "Invalid duration. Use e.g. <code>30s</code>, <code>10m</code>, <code>2h</code>, <code>1d</code> (min 30s).",
                            ttl=20,
                            thread_id=thread_id,
                        )
                        return
                until = int(time.time()) + dur if dur else 0
                await self.api.restrict_chat_member(chat_id, target_id, until_date=until)
                lbl = f" ({rest[0]})" if dur else ""
                await self.db.add_audit("mute", f"uid={target_id}{lbl}", chat_id=chat_id, actor_id=actor_id)
                await self._send_temp(chat_id, f"{pe('MUTE')} Muted {esc(target_name)}{esc(lbl)}.", ttl=25, thread_id=thread_id)
            elif cmd == "unmute":
                if b_st == "kicked":
                    await self._send_temp(chat_id, f"{pe('INFO')} {esc(target_name)} is banned, not muted. Use <code>/unban</code>.", ttl=20, thread_id=thread_id)
                    return
                if b_st == "left":
                    await self._send_temp(chat_id, f"{pe('INFO')} {esc(target_name)} is not in the group.", ttl=20, thread_id=thread_id)
                    return
                if b_st == "member":
                    await self._send_temp(chat_id, f"{pe('INFO')} {esc(target_name)} is not muted.", ttl=20, thread_id=thread_id)
                    return
                await self.api.unrestrict_chat_member(chat_id, target_id)
                await self.db.add_audit("unmute", f"uid={target_id}", chat_id=chat_id, actor_id=actor_id)
                await self._send_temp(chat_id, f"{pe('CHECK_CIRCLE')} Unmuted {esc(target_name)}.", ttl=25, thread_id=thread_id)
            elif cmd == "ban":
                if b_st == "kicked":
                    await self._send_temp(chat_id, f"{pe('INFO')} {esc(target_name)} is already banned.", ttl=20, thread_id=thread_id)
                    return
                reason = " ".join(rest)[:100]
                await self.api.ban_chat_member(chat_id, target_id)
                await self.db.add_audit("ban", f"uid={target_id} {reason}", chat_id=chat_id, actor_id=actor_id)
                extra = f" — {esc(reason)}" if reason else ""
                await self._send_temp(chat_id, f"{pe('BAN_BLOCK')} Banned {esc(target_name)}{extra}.", ttl=25, thread_id=thread_id)
            elif cmd == "unban":
                if b_st in {"member", "administrator", "creator"}:
                    await self._send_temp(chat_id, f"{pe('INFO')} {esc(target_name)} is already in the group (not banned).", ttl=20, thread_id=thread_id)
                    return
                if b_st == "restricted" and b_in:
                    await self._send_temp(chat_id, f"{pe('INFO')} {esc(target_name)} is muted, not banned. Use <code>/unmute</code>.", ttl=20, thread_id=thread_id)
                    return
                if b_st != "kicked":
                    await self._send_temp(chat_id, f"{pe('INFO')} {esc(target_name)} is not banned (status: <code>{esc(b_st or 'left')}</code>).", ttl=20, thread_id=thread_id)
                    return
                await self.api.unban_chat_member(chat_id, target_id, only_if_banned=True)
                after = await self.api.get_chat_member(chat_id, target_id)
                if str((after or {}).get("status") or "") == "kicked":
                    await self._send_temp(chat_id, f"{pe('CLOSE')} Unban failed: Telegram still shows {esc(target_name)} as banned. Check bot's Ban Users right.", ttl=25, thread_id=thread_id)
                    return
                await self.db.add_audit("unban", f"uid={target_id}", chat_id=chat_id, actor_id=actor_id)
                await self._send_temp(chat_id, f"{pe('CHECK_CIRCLE')} Unbanned {esc(target_name)}.", ttl=25, thread_id=thread_id)
            elif cmd == "kick":
                if b_st == "kicked":
                    await self._send_temp(chat_id, f"{pe('INFO')} {esc(target_name)} is already banned (not kicked/unbanned).", ttl=20, thread_id=thread_id)
                    return
                if b_st == "left" or (b_st == "restricted" and not b_in):
                    await self._send_temp(chat_id, f"{pe('INFO')} {esc(target_name)} is not in the group.", ttl=20, thread_id=thread_id)
                    return
                await self.api.ban_chat_member(chat_id, target_id)
                await self.api.unban_chat_member(chat_id, target_id, only_if_banned=True)
                await self.db.add_audit("kick", f"uid={target_id}", chat_id=chat_id, actor_id=actor_id)
                await self._send_temp(chat_id, f"{pe('LOGOUT_EXIT')} Kicked {esc(target_name)}.", ttl=25, thread_id=thread_id)
        except TelegramAPIError as exc:
            await self._send_temp(chat_id, f"{pe('CLOSE')} Failed: <code>{esc(exc.description)}</code>", ttl=20, thread_id=thread_id)

    async def _cmd_bot_list(
        self,
        message: dict,
        chat_id: int,
        user_id: int,
        list_type: str,
        args: List[str],
        thread_id: Optional[int],
    ) -> None:
        sub = args[0].lower() if args else "list"
        icon = "VERIFIED" if list_type == "whitelist" else "BAN_BLOCK"
        if sub == "list":
            items = await self.db.get_bot_list(chat_id, list_type)
            body = "\n".join(f"▸ <code>{esc(x)}</code>" for x in items) or "<i>Empty.</i>"
            await self._send_temp(chat_id, f"{pe(icon)} <b>{small_caps(list_type.upper())}</b>\n\n{body}", ttl=45, thread_id=thread_id)
            return
        if sub not in {"add", "rm", "del", "remove"}:
            await self._send_temp(chat_id, f"Usage: <code>/{'wl' if list_type == 'whitelist' else 'bl'} add|rm|list [@bot|id]</code>", ttl=25, thread_id=thread_id)
            return
        target = args[1] if len(args) >= 2 else ""
        display = target
        rep = message.get("reply_to_message")
        if not target and isinstance(rep, dict):

            rf = rep.get("via_bot") if isinstance(rep.get("via_bot"), dict) else (rep.get("from") or {})
            if rf.get("id"):
                target = str(rf["id"])
                display = _bot_display_name(rf)
        if not target:
            await self._send_temp(chat_id, "Provide <code>@botusername</code>, numeric ID, or reply to a bot's message.", ttl=25, thread_id=thread_id)
            return
        if sub == "add":
            norm = await self.db.add_bot_list(chat_id, list_type, target, display_name=display, added_by=user_id)
            await self.db.add_audit(f"{list_type}_add", norm, chat_id=chat_id, actor_id=user_id)
            await self._send_temp(chat_id, f"{pe(icon)} Added <code>{esc(norm)}</code> to <b>{list_type}</b>.", ttl=25, thread_id=thread_id)
        else:
            ok = await self.db.remove_bot_list(chat_id, list_type, target)
            await self.db.add_audit(f"{list_type}_rm", f"{target} ok={ok}", chat_id=chat_id, actor_id=user_id)
            await self._send_temp(chat_id, f"{pe('CHECK_CIRCLE') if ok else pe('INFO')} Removed from <b>{list_type}</b>: {ok}.", ttl=25, thread_id=thread_id)

    async def _cmd_cmd_whitelist(self, chat_id: int, user_id: int, args: List[str], thread_id: Optional[int]) -> None:
        sub = args[0].lower() if args else "list"
        if sub == "list":
            items = await self.db.get_cmd_whitelist(chat_id)
            body = ", ".join(f"<code>/{esc(c)}</code>" for c in items) or "<i>Empty.</i>"
            await self._send_temp(chat_id, f"{pe('TERMINAL')} <b>{small_caps('WHITELISTED COMMANDS')}</b>\n\n{body}", ttl=45, thread_id=thread_id)
            return
        if sub in {"add", "rm", "del"} and len(args) >= 2:
            if sub == "add":
                c = await self.db.add_cmd_whitelist(chat_id, args[1], added_by=user_id)
                await self._send_temp(chat_id, f"{pe('CHECK_CIRCLE')} Command <code>/{esc(c)}</code> exempted.", ttl=25, thread_id=thread_id)
            else:
                ok = await self.db.remove_cmd_whitelist(chat_id, args[1])
                await self._send_temp(chat_id, f"{pe('CHECK_CIRCLE') if ok else pe('INFO')} Removed command: {ok}.", ttl=25, thread_id=thread_id)
            return
        await self._send_temp(chat_id, "Usage: <code>/cmdwl add|rm|list &lt;command&gt;</code>", ttl=25, thread_id=thread_id)

    async def _cmd_filter_list(
        self,
        chat_id: int,
        user_id: int,
        kind: str,
        cmd_name: str,
        args: List[str],
        thread_id: Optional[int],
    ) -> None:
        sub = args[0].lower() if args else "list"
        if sub == "list":
            items = await self.db.get_filter_list(chat_id, kind)
            body = ", ".join(f"<code>{esc(x)}</code>" for x in items) or "<i>empty</i>"
            await self._send_temp(chat_id, f"{pe('LIST')} <b>{esc(cmd_name)}</b>\n{body}", ttl=40, thread_id=thread_id)
            return
        if sub in {"add", "rm", "del", "remove"} and len(args) >= 2:
            raw_val = " ".join(args[1:]) if kind == "bio_kw" else args[1]
            if sub == "add":
                val = await self.db.add_filter_item(chat_id, kind, raw_val, added_by=user_id)
                await self._send_temp(chat_id, f"{pe('CHECK_CIRCLE')} Added <code>{esc(val)}</code>.", ttl=20, thread_id=thread_id)
            else:
                ok = await self.db.remove_filter_item(chat_id, kind, raw_val)
                await self._send_temp(chat_id, f"{pe('CHECK_CIRCLE') if ok else pe('INFO')} Removed: {ok}.", ttl=20, thread_id=thread_id)
            return
        await self._send_temp(chat_id, f"Usage: <code>/{cmd_name} add|rm|list &lt;value&gt;</code>", ttl=20, thread_id=thread_id)

    async def _cmd_staff(self, chat_id: int, thread_id: Optional[int]) -> None:
        gstats = await self.db.get_global_stats()
        maint = await self.db.get_maintenance()
        t, kb = staff_card(
            gstats,
            maint,
            uptime_sec=time.monotonic() - self.started_at,
            api_requests=self.api.metrics.requests,
            api_errors=self.api.metrics.errors,
            rate_limits=self.api.metrics.rate_limits,
            emoji_active=custom_emojis_active(),
            bio_backend=self.bio.active_backend,
        )
        await self._send_temp(chat_id, t, reply_markup=kb, thread_id=thread_id, rich=True)

    async def _cmd_maintenance(self, chat_id: int, user_id: int, args: List[str], thread_id: Optional[int]) -> None:
        if not args:
            m = await self.db.get_maintenance()
            await self._send_temp(
                chat_id,
                f"{pe('WARNING')} <b>Maintenance:</b> <code>{'ON' if m.enabled else 'OFF'}</code>\n"
                f"▸ <b>Engine Paused:</b> <code>{m.pause_engine}</code>\n"
                f"▸ <b>ETA:</b> <code>{esc(m.eta or 'none')}</code>\n"
                f"▸ <b>Reason:</b> {esc(m.reason)}",
                thread_id=thread_id,
            )
            return
        sub = args[0].lower()
        if sub == "on":
            reason = " ".join(args[1:]) if len(args) > 1 else None
            m = await self.db.set_maintenance(enabled=True, reason=reason, updated_by=user_id)
            await self.db.add_audit("maint_on", m.reason[:120], actor_id=user_id)
            await self._send_temp(chat_id, f"{pe('WARNING')} Maintenance mode <b>ENABLED</b>.\n▸ {esc(m.reason)}", thread_id=thread_id)
        elif sub == "off":
            await self.db.set_maintenance(enabled=False, eta="", updated_by=user_id)
            await self.db.add_audit("maint_off", "", actor_id=user_id)
            await self._send_temp(chat_id, f"{pe('CHECK_CIRCLE')} Maintenance mode <b>DISABLED</b>.", thread_id=thread_id)
        elif sub == "eta":
            eta = " ".join(args[1:])
            await self.db.set_maintenance(eta=eta, updated_by=user_id)
            await self._send_temp(chat_id, f"{pe('CLOCK')} Maintenance ETA updated: <code>{esc(eta or 'cleared')}</code>", thread_id=thread_id)
        elif sub == "pause_engine" and len(args) >= 2:
            flag = args[1].lower() in {"on", "1", "true", "yes"}
            await self.db.set_maintenance(pause_engine=flag, updated_by=user_id)
            await self._send_temp(chat_id, f"{pe('POWER')} Pause engine during maintenance: <code>{flag}</code>", thread_id=thread_id)
        else:
            await self._send_temp(
                chat_id,
                "Usage: <code>/maintenance on [reason] | off | eta &lt;text&gt; | pause_engine on|off</code>",
                thread_id=thread_id,
            )

    async def _cmd_broadcast(
        self,
        message: dict,
        chat_id: int,
        user_id: int,
        args: List[str],
        thread_id: Optional[int],
    ) -> None:
        if args and args[0].lower() == "stop":
            self._broadcast_stop.set()
            await self._send_temp(chat_id, f"{pe('STOP')} Broadcast stop requested.", thread_id=thread_id)
            return
        if self._broadcast_running:
            await self._send_temp(chat_id, f"{pe('WARNING')} A broadcast is already running. Use <code>/broadcast stop</code>.", thread_id=thread_id)
            return

        target = "all"
        idx = 0
        if args and args[0].lower() in {"all", "groups", "private", "active7d"}:
            target = args[0].lower()
            idx = 1

        rep = message.get("reply_to_message")

        if isinstance(rep, dict) and (rep.get("forum_topic_created") or rep.get("forum_topic_edited")):
            rep = None
        copy_src: Optional[Tuple[int, int]] = None
        body_text = ""
        if isinstance(rep, dict) and rep.get("message_id"):
            copy_src = (chat_id, int(rep["message_id"]))
        else:
            raw = message.get("text") or ""
            tokens = raw.split(None, 1 + idx)
            if len(tokens) > 1 + idx:
                body_text = tokens[1 + idx].strip()

        if not copy_src and not body_text:
            await self._send_temp(
                chat_id,
                "Reply to a message with <code>/broadcast [all|groups|private|active7d]</code> or pass text.",
                thread_id=thread_id,
            )
            return


        self._broadcast_running = True
        try:
            targets = await self.db.list_target_chats(target)
        except Exception:
            self._broadcast_running = False
            raise
        if not targets:
            self._broadcast_running = False
            await self._send_temp(chat_id, f"{pe('INFO')} No active chats matched <code>{target}</code>.", thread_id=thread_id)
            return

        self._broadcast_stop.clear()
        status = await self._send_temp(
            chat_id,
            f"{pe('BROADCAST_LIVE')} Broadcasting to <code>{len(targets)}</code> chat(s) (<code>{target}</code>)…",
            thread_id=thread_id,
        )
        await self.db.add_audit("broadcast_start", f"target={target} count={len(targets)}", actor_id=user_id)

        async def runner() -> None:
            sent_ok = 0
            failed = 0
            stopped = False
            try:
                for cid in targets:
                    if self._broadcast_stop.is_set():
                        stopped = True
                        break
                    try:
                        if copy_src:
                            await self.api.copy_message(cid, copy_src[0], copy_src[1], disable_notification=True)
                        else:
                            await self.api.send_message(
                                cid,
                                f"{pe('MEGAPHONE')} <b>{small_caps('STAFF ANNOUNCEMENT')}</b>\n\n{esc(body_text)}",
                                disable_notification=True,
                            )
                        sent_ok += 1
                    except TelegramAPIError as exc:
                        failed += 1
                        if exc.is_permanent_chat_error:
                            await self.db.set_chat_active(cid, False)
                    await asyncio.sleep(0.06)
            finally:
                self._broadcast_running = False
                report = (
                    f"{pe('CHECK_CIRCLE')} <b>{small_caps('BROADCAST COMPLETE')}</b>\n"
                    f"▸ Target: <code>{target}</code> ({'stopped early' if stopped else 'finished'})\n"
                    f"▸ Delivered: <code>{sent_ok}</code> · Failed/Skipped: <code>{failed}</code>"
                )
                await self.db.add_audit("broadcast_done", f"ok={sent_ok} fail={failed}", actor_id=user_id)
                if status and status.get("message_id"):
                    try:
                        await self.api.edit_message_text(chat_id, int(status["message_id"]), report)
                        return
                    except TelegramAPIError:
                        pass
                await self._send_temp(chat_id, report, thread_id=thread_id)

        self._broadcast_task = asyncio.create_task(runner(), name="broadcast-runner")

    async def _send_settings_panel(self, chat_id: int, *, edit_msg_id: Optional[int] = None, thread_id: Optional[int] = None) -> None:
        s = await self.db.get_settings(chat_id)
        rights = await self.perms.get_bot_rights(self.api, chat_id, self.bot_id)
        wl = await self.db.get_bot_list(chat_id, "whitelist")
        bl = await self.db.get_bot_list(chat_id, "blacklist")
        cmd_wl = await self.db.get_cmd_whitelist(chat_id)
        t, kb = settings_card(s, rights, len(wl), len(bl), len(cmd_wl), bio_backend=self.bio.active_backend)
        if edit_msg_id:
            await self._edit_card(chat_id, edit_msg_id, t, kb)
        else:
            await self._send_temp(chat_id, t, reply_markup=kb, ttl=s.panel_ttl, thread_id=thread_id, rich=True)

    async def _send_guards_panel(self, chat_id: int, *, edit_msg_id: Optional[int] = None, thread_id: Optional[int] = None) -> None:
        s = await self.db.get_settings(chat_id)
        lwl = await self.db.get_filter_list(chat_id, "link_wl")
        bwl = await self.db.get_filter_list(chat_id, "bio_wl")
        bkw = await self.db.get_filter_list(chat_id, "bio_kw")
        t, kb = guards_card(s, len(lwl), len(bwl), len(bkw), self.bio.active_backend)
        if edit_msg_id:
            await self._edit_card(chat_id, edit_msg_id, t, kb)
        else:
            await self._send_temp(chat_id, t, reply_markup=kb, ttl=s.panel_ttl, thread_id=thread_id, rich=True)

    async def _on_callback(self, cb: dict) -> None:
        cb_id = str(cb.get("id") or "")
        data = str(cb.get("data") or "")
        user = cb.get("from") or {}
        user_id = int(user.get("id", 0))
        msg = cb.get("message") or {}
        chat = msg.get("chat") or {}
        chat_id = int(chat.get("id", 0))
        chat_type = str(chat.get("type") or "")
        msg_id = int(msg.get("message_id", 0))
        is_group = chat_type in {"group", "supergroup"}
        is_staff = await self._is_staff(user_id)

        if not cb_id or not chat_id or not msg_id:
            return


        if data == "ui:close":
            if is_group and not await self._can_admin_chat(chat_id, user_id):
                await self.api.answer_callback_query(cb_id, "Admins only.", show_alert=True)
                return
            await self.api.answer_callback_query(cb_id)
            try:
                await self.api.delete_message(chat_id, msg_id)
            except TelegramAPIError:
                pass
            return


        if data.startswith("help:"):
            page = data.split(":", 1)[1]
            maint = await self.db.get_maintenance()
            t, kb = help_card(page, maint, is_staff=(is_staff and not is_group))
            await self._edit_card(chat_id, msg_id, t, kb)
            await self.api.answer_callback_query(cb_id)
            return


        if data.startswith("staff:"):
            if not is_staff:
                await self.api.answer_callback_query(cb_id, "Staff only.", show_alert=True)
                return
            action = data.split(":", 1)[1]
            if action == "maint_toggle":
                m = await self.db.get_maintenance()
                next_enabled = not m.enabled
                await self.db.set_maintenance(
                    enabled=next_enabled,
                    eta="" if not next_enabled else None,
                    updated_by=user_id,
                )
                await self.db.add_audit("maint_toggle", f"enabled={next_enabled}", actor_id=user_id)
                await self.api.answer_callback_query(cb_id, f"Maintenance {'ON' if next_enabled else 'OFF'}")
            elif action == "engine_toggle":
                m = await self.db.get_maintenance()
                next_pause = not m.pause_engine
                await self.db.set_maintenance(pause_engine=next_pause, updated_by=user_id)
                await self.db.add_audit("engine_toggle", f"pause_engine={next_pause}", actor_id=user_id)
                await self.api.answer_callback_query(cb_id, f"Pause during maint={next_pause}")
            elif action == "audit":
                events = await self.db.get_audit(12)
                body = "".join(
                    f"<li><code>{esc(e['event'])}</code> ({fmt_ago(e['ts'])}) {esc(e['detail'][:70])}</li>"
                    for e in events
                ) or "<li><i>empty</i></li>"
                rich = f"<h3>{pe('RULES')} Audit Log</h3><ul>{body}</ul>"
                kb = {"inline_keyboard": [[button("Back", callback_data="staff:open", icon="BACK_ARROW", style="primary")]]}
                await self._edit_card(chat_id, msg_id, rich, kb)
                await self.api.answer_callback_query(cb_id)
                return
            else:
                await self.api.answer_callback_query(cb_id)

            gstats = await self.db.get_global_stats()
            maint = await self.db.get_maintenance()
            t, kb = staff_card(
                gstats,
                maint,
                uptime_sec=time.monotonic() - self.started_at,
                api_requests=self.api.metrics.requests,
                api_errors=self.api.metrics.errors,
                rate_limits=self.api.metrics.rate_limits,
                emoji_active=custom_emojis_active(),
                bio_backend=self.bio.active_backend,
            )
            await self._edit_card(chat_id, msg_id, t, kb)
            return


        if is_group and not await self._can_admin_chat(chat_id, user_id):
            await self.api.answer_callback_query(cb_id, "Only group admins can change settings.", show_alert=True)
            return

        maint = await self.db.get_maintenance()
        if maint.enabled and not is_staff:
            await self.api.answer_callback_query(cb_id, "Bot is in maintenance mode.", show_alert=True)
            return

        if data == "set:open":
            await self._send_settings_panel(chat_id, edit_msg_id=msg_id)
            await self.api.answer_callback_query(cb_id)
            return

        if data == "guard:open":
            await self._send_guards_panel(chat_id, edit_msg_id=msg_id)
            await self.api.answer_callback_query(cb_id)
            return

        if data == "modes:open":
            s = await self.db.get_settings(chat_id)
            t, kb = modes_card(s.mode)
            await self._edit_card(chat_id, msg_id, t, kb)
            await self.api.answer_callback_query(cb_id)
            return

        if data.startswith("mode:"):
            new_mode = data.split(":", 1)[1]
            if new_mode in MODE_META:
                await self.db.update_settings(chat_id, mode=new_mode, raid_until=0)
                await self.db.add_audit("mode_change", new_mode, chat_id=chat_id, actor_id=user_id)
                t, kb = modes_card(new_mode)
                await self._edit_card(chat_id, msg_id, t, kb)
                await self.api.answer_callback_query(cb_id, f"Mode: {MODE_META[new_mode][0]}")
                return

        if data.startswith("tog:"):
            fld = data.split(":", 1)[1]
            guard_togs = {
                "anti_link", "link_bots_always", "link_block_invites",
                "link_block_shorteners", "link_block_mentions",
                "anti_bio_link", "bio_check_invites", "bio_block_mentions", "bio_exempt_admins",
            }
            set_togs = {
                "clean_bots", "clean_commands", "clean_inline", "clean_media_only",
                "keep_pinned", "keep_reply_to_admin", "raid_enabled", "clean_edited_bots",
            }
            if fld in set_togs or fld in guard_togs:
                s = await self.db.get_settings(chat_id)
                new_val = not bool(getattr(s, fld))
                await self.db.update_settings(chat_id, **{fld: new_val})
                if fld in guard_togs:
                    await self._send_guards_panel(chat_id, edit_msg_id=msg_id)
                else:
                    await self._send_settings_panel(chat_id, edit_msg_id=msg_id)
                await self.api.answer_callback_query(cb_id, f"{fld} → {'On' if new_val else 'Off'}")
                return

        if data.startswith("cyc:"):
            fld = data.split(":", 1)[1]
            if fld in {"link_action", "bio_action"}:
                s = await self.db.get_settings(chat_id)
                cur = str(getattr(s, fld))
                nxt = _ACTION_CYCLE[(_ACTION_CYCLE.index(cur) + 1) % len(_ACTION_CYCLE)] if cur in _ACTION_CYCLE else _ACTION_CYCLE[0]
                await self.db.update_settings(chat_id, **{fld: nxt})
                await self._send_guards_panel(chat_id, edit_msg_id=msg_id)
                await self.api.answer_callback_query(cb_id, f"{fld} → {nxt}")
                return
            cycle = (
                _BOT_DELAY_CYCLE
                if fld == "bot_delay"
                else (_CMD_DELAY_CYCLE if fld == "cmd_delay" else (_PANEL_TTL_CYCLE if fld == "panel_ttl" else None))
            )
            if cycle:
                s = await self.db.get_settings(chat_id)
                cur = int(getattr(s, fld))
                nxt = cycle[(cycle.index(cur) + 1) % len(cycle)] if cur in cycle else cycle[0]
                await self.db.update_settings(chat_id, **{fld: nxt})
                await self._send_settings_panel(chat_id, edit_msg_id=msg_id)
                lbl = "Off" if (fld == "panel_ttl" and nxt == 0) else f"{nxt}s"
                await self.api.answer_callback_query(cb_id, f"{fld} → {lbl}")
                return

        if data == "stats:open":
            s = await self.db.get_settings(chat_id)
            row = await self.db.get_chat_row(chat_id) or {}
            st = await self.db.get_chat_stats(chat_id)
            t, kb = stats_card(str(row.get("title") or ""), s, st)
            await self._edit_card(chat_id, msg_id, t, kb)
            await self.api.answer_callback_query(cb_id)
            return

        if data == "diag:open":
            s = await self.db.get_settings(chat_id)
            rights = await self.perms.get_bot_rights(self.api, chat_id, self.bot_id, force=True)
            rtt = await self.api.ping()
            q = await self.db.queue_depth()
            t, kb = diag_card(
                s,
                rights,
                api_rtt_ms=rtt,
                queue_depth=q,
                emoji_active=custom_emojis_active(),
                rich_active=rich_messages_active(),
                bio_backend=self.bio.active_backend,
            )
            await self._edit_card(chat_id, msg_id, t, kb)
            await self.api.answer_callback_query(cb_id)
            return

        if data == "act:purge50":
            s = await self.db.get_settings(chat_id)
            cutoff = int(time.time()) - TELEGRAM_DELETE_MAX_AGE_SEC
            ids = await self.db.get_recent_tracked_bot_msgs(
                chat_id, limit=50, skip_pinned=s.keep_pinned, min_age_ts=cutoff
            )
            if not ids:
                await self.api.answer_callback_query(cb_id, "No recent tracked bot messages.", show_alert=True)
                return
            try:
                deleted = await self.api.delete_messages(chat_id, ids)
                await self.db.remove_scheduled(chat_id, ids)
                await self.db.remove_tracked(chat_id, ids)
                await self.db.record_deleted(chat_id, deleted)
                await self.db.add_audit("manual_purge", f"deleted={deleted}", chat_id=chat_id, actor_id=user_id)
                await self.api.answer_callback_query(cb_id, f"Purged {deleted} bot message(s)!")
            except TelegramAPIError as exc:
                await self.api.answer_callback_query(cb_id, f"Failed: {exc.description[:120]}", show_alert=True)
            return


        cb_handler = self.plugins.find_callback(data)
        if cb_handler is not None:
            cctx = CallbackContext(
                router=self,
                callback=cb,
                cb_id=cb_id,
                data=data,
                chat_id=chat_id,
                chat_type=chat_type,
                msg_id=msg_id,
                user_id=user_id,
                is_group=is_group,
                is_staff=is_staff,
            )
            await cb_handler(cctx)
            return

        await self.api.answer_callback_query(cb_id)
