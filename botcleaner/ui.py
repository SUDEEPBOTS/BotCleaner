"""Rich HTML card renderers and styled Bot API inline keyboards."""

from __future__ import annotations

import datetime as dt
import time
from typing import Dict, List, Optional, Tuple

from .config import Config
from .db import ChatSettings, MaintenanceState
from .emoji import button, esc, pe, small_caps
from .modes import MODE_KEYS, MODE_META, is_in_night_window
from .permissions import BotRights


def fmt_uptime(seconds: float) -> str:
    sec = max(0, int(seconds))
    days, rem = divmod(sec, 86400)
    hours, rem = divmod(rem, 3600)
    mins, secs = divmod(rem, 60)
    parts: List[str] = []
    if days:
        parts.append(f"{days}d")
    if hours:
        parts.append(f"{hours}h")
    if mins:
        parts.append(f"{mins}m")
    parts.append(f"{secs}s")
    return " ".join(parts)


def fmt_ago(ts: int) -> str:
    if not ts:
        return "never"
    diff = max(0, int(time.time()) - int(ts))
    if diff < 60:
        return f"{diff}s ago"
    if diff < 3600:
        return f"{diff // 60}m ago"
    if diff < 86400:
        return f"{diff // 3600}h ago"
    return f"{diff // 86400}d ago"


def _notice_block(maint: MaintenanceState) -> str:
    lines: List[str] = []
    if maint.enabled:
        eta = f" (ETA: <code>{esc(maint.eta)}</code>)" if maint.eta else ""
        lines.append(
            f"\n<blockquote>{pe('WARNING')} <b>{small_caps('MAINTENANCE ACTIVE')}</b>{eta}\n"
            f"{esc(maint.reason)}</blockquote>"
        )
    if maint.notice:
        lines.append(
            f"\n<blockquote>{pe('MEGAPHONE')} <b>{small_caps('STAFF NOTICE')}</b>\n"
            f"{esc(maint.notice)}</blockquote>"
        )
    return "".join(lines)


def start_card(bot_username: str, config: Config, maint: MaintenanceState, *, is_group: bool = False) -> Tuple[str, dict]:
    title = small_caps("BOT MESSAGE CLEANER")
    text = (
        f"{pe('SHIELD_CHECK')} <b>{title}</b>\n\n"
        f"{pe('SPARKLES')} Production-grade auto-cleaner powered by Telegram's native "
        f"<b>Bot-to-Bot Communication</b> update.\n\n"
        f"{pe('BOLT')} <b>Highlights</b>\n"
        f"▸ <b>12 Cleaning Modes</b> (Instant, Strict, Night Guard, Anti-Raid, Dry-Run…)\n"
        f"▸ <b>Batch Delete</b> up to 100 messages per API call\n"
        f"▸ <b>Whitelist / Blacklist</b> by bot ID or <code>@username</code>\n"
        f"▸ <b>Keep Pinned &amp; Admin Replies</b> protection\n"
        f"▸ <b>Live Diagnostics</b>, Staff Panel &amp; Maintenance Mode"
        f"{_notice_block(maint)}"
    )
    rows: List[List[dict]] = []
    if not is_group and bot_username:
        rows.append([
            button(
                "Add Me to Group",
                url=f"https://t.me/{bot_username}?startgroup=true&admin=delete_messages",
                icon="PLUS",
                style="success",
            )
        ])
    rows.append([
        button("Help & Setup", callback_data="help:overview", icon="HELP_SUPPORT", style="primary"),
        button("Modes (12)", callback_data="modes:open" if is_group else "help:modes", icon="SLIDERS", style="primary"),
    ])
    if is_group:
        rows.append([
            button("Settings", callback_data="set:open", icon="SETTINGS"),
            button("Diagnostics", callback_data="diag:open", icon="PING"),
        ])
    ext_row: List[dict] = []
    if config.support_url:
        ext_row.append(button("Support", url=config.support_url, icon="CHAT_BUBBLE"))
    if config.updates_url:
        ext_row.append(button("Updates", url=config.updates_url, icon="BELL_NOTIFY"))
    if ext_row:
        rows.append(ext_row)
    return text, {"inline_keyboard": rows}


HELP_PAGES: Dict[str, Tuple[str, str]] = {
    "overview": (
        "Overview",
        (
            f"{pe('INFO')} <b>{small_caps('HELP — OVERVIEW')}</b>\n\n"
            f"This bot watches group messages from <b>other bots</b>, inline <code>via_bot</code> results, "
            f"and user <code>/commands</code>, then batch-deletes them cleanly according to your group's mode.\n\n"
            f"▸ <code>/settings</code> — Interactive control panel\n"
            f"▸ <code>/modes</code> — Switch between all 12 modes\n"
            f"▸ <code>/timer &lt;sec&gt;</code> — Bot message auto-delete delay\n"
            f"▸ <code>/cmdtimer &lt;sec&gt;</code> — User <code>/command</code> delay\n"
            f"▸ <code>/cleanbots [n]</code> — Purge last N tracked bot messages\n"
            f"▸ <code>/stats</code> — Chat analytics &amp; top noisy bots\n"
            f"▸ <code>/diag</code> — Verify rights &amp; Bot-to-Bot visibility"
        ),
    ),
    "modes": (
        "Modes",
        (
            f"{pe('SLIDERS')} <b>{small_caps('12 CLEANING MODES')}</b>\n\n"
            f"▸ <b>off</b> — Monitoring only, deletes nothing\n"
            f"▸ <b>standard</b> — Balanced auto-delete for bots &amp; commands\n"
            f"▸ <b>instant</b> — 0s delete for non-whitelisted bots\n"
            f"▸ <b>commands</b> — Cleans <code>/commands</code> &amp; bot replies to them\n"
            f"▸ <b>inline</b> — Deletes <code>via_bot</code> inline spam only\n"
            f"▸ <b>strict</b> — Aggressive bots + media + inline + commands\n"
            f"▸ <b>whitelist_only</b> — Only whitelisted bots can speak\n"
            f"▸ <b>blacklist_only</b> — Only blacklisted bots are deleted\n"
            f"▸ <b>silent_media</b> — Text OK, bot photos/GIFs/stickers deleted\n"
            f"▸ <b>night</b> — Standard by day, Strict during night window\n"
            f"▸ <b>raid</b> — Auto instant-purge on rapid bot spam bursts\n"
            f"▸ <b>dry_run</b> — Audit/log matches without deleting"
        ),
    ),
    "lists": (
        "Lists",
        (
            f"{pe('VERIFIED')} <b>{small_caps('WHITELIST & EXEMPTIONS')}</b>\n\n"
            f"Protect trusted bots (like your Music or Moderation bot) or target spammers:\n\n"
            f"▸ <code>/wl add @bot|id</code> — Allow bot everywhere\n"
            f"▸ <code>/wl rm @bot|id</code> — Remove from whitelist\n"
            f"▸ <code>/wl list</code> — Show whitelisted bots\n"
            f"▸ <code>/bl add @bot|id</code> — Always instant-delete bot\n"
            f"▸ <code>/bl rm @bot|id</code> — Remove from blacklist\n"
            f"▸ <code>/bl list</code> — Show blacklisted bots\n"
            f"▸ <code>/cmdwl add rules</code> — Never delete <code>/rules</code>\n"
            f"▸ <code>/cmdwl rm rules</code> — Remove command exemption\n"
            f"▸ <code>/setlog &lt;chat_id&gt;</code> — Set dry-run / raid log channel\n"
            f"▸ <code>/night &lt;start&gt; &lt;end&gt; [tz_min]</code> — Set Night Guard hours\n"
            f"▸ <code>/raid &lt;msgs&gt; &lt;sec&gt; [dur_sec]</code> — Tune anti-raid sensitivity"
        ),
    ),
    "b2b": (
        "Bot-to-Bot",
        (
            f"{pe('BOT')} <b>{small_caps('BOT-TO-BOT SETUP')}</b>\n\n"
            f"Telegram's new update lets bots read other bots' messages — "
            f"but it is <b>opt-in</b> to prevent infinite loops:\n\n"
            f"1. Open <b>@BotFather</b> → your cleaner bot\n"
            f"2. Enable <b>Bot-to-Bot Communication Mode</b>\n"
            f"3. Set <b>Group Privacy → OFF</b> (or keep bot as Admin)\n"
            f"4. Add bot to your group as <b>Admin</b> with <b>Delete Messages</b> permission\n"
            f"5. Run <code>/diag</code> to confirm live bot-message detection\n\n"
            f"<i>Safety:</i> This bot never deletes its own messages and never replies to other bots."
        ),
    ),
    "staff": (
        "Staff",
        (
            f"{pe('CROWN')} <b>{small_caps('STAFF & MAINTENANCE')}</b>\n\n"
            f"▸ <code>/staff</code> — Interactive staff dashboard\n"
            f"▸ <code>/gstats</code> — Global analytics &amp; queue health\n"
            f"▸ <code>/maintenance on [reason]</code> — Enable maintenance mode\n"
            f"▸ <code>/maintenance off</code> — Resume normal operation\n"
            f"▸ <code>/maintenance eta &lt;text&gt;</code> — Set recovery ETA\n"
            f"▸ <code>/maintenance pause_engine on|off</code> — Pause scheduler too\n"
            f"▸ <code>/notice &lt;text|off&gt;</code> — Pin notice on /start &amp; /help\n"
            f"▸ <code>/broadcast [all|groups|private|active7d]</code> — Reply or pass text\n"
            f"▸ <code>/gban &lt;chat_id&gt; [reason]</code> / <code>/gunban &lt;chat_id&gt;</code>\n"
            f"▸ <code>/chatinfo &lt;chat_id&gt;</code> · <code>/audit [n]</code> · <code>/ping</code>\n"
            f"▸ <code>/staffadd &lt;uid&gt;</code> / <code>/staffrm &lt;uid&gt;</code> (Owner only)"
        ),
    ),
}


def help_card(page: str, maint: MaintenanceState, *, is_staff: bool = False) -> Tuple[str, dict]:
    if page not in HELP_PAGES or (page == "staff" and not is_staff):
        page = "overview"
    _, body = HELP_PAGES[page]
    body = body + _notice_block(maint)

    tabs = ["overview", "modes", "lists", "b2b"]
    if is_staff:
        tabs.append("staff")

    tab_row = [
        button(
            ("• " if k == page else "") + HELP_PAGES[k][0],
            callback_data=f"help:{k}",
            style="primary" if k == page else None,
        )
        for k in tabs[:3]
    ]
    tab_row2 = [
        button(
            ("• " if k == page else "") + HELP_PAGES[k][0],
            callback_data=f"help:{k}",
            style="primary" if k == page else None,
        )
        for k in tabs[3:]
    ]
    rows = [tab_row]
    if tab_row2:
        rows.append(tab_row2)
    rows.append([button("Close", callback_data="ui:close", icon="CLOSE", style="danger")])
    return body, {"inline_keyboard": rows}


def settings_card(s: ChatSettings, rights: BotRights, wl_count: int, bl_count: int, cmd_wl_count: int) -> Tuple[str, dict]:
    label, icon, desc = MODE_META.get(s.mode, MODE_META["standard"])
    night_now = (
        ("Night Window" if is_in_night_window(s) else "Day Window")
        if s.mode == "night"
        else f"UTC{s.night_tz_offset:+d}m"
    )
    raid_now = f"ACTIVE ({s.raid_until - int(time.time())}s left)" if s.raid_until > int(time.time()) else "Armed" if s.raid_enabled else "Off"
    perm_txt = f"{pe('CHECK_CIRCLE')} Admin + Delete" if rights.can_delete_messages else f"{pe('WARNING')} Missing Delete Rights"

    def flag(v: bool) -> str:
        return f"{pe('CHECK_CIRCLE')} ON" if v else f"{pe('CLOSE')} OFF"

    text = (
        f"{pe('SETTINGS')} <b>{small_caps('CLEANER SETTINGS')}</b>\n\n"
        f"▸ <b>Rights:</b> {perm_txt}\n"
        f"▸ <b>Mode:</b> {pe(icon)} <b>{esc(label)}</b> (<code>{esc(s.mode)}</code>)\n"
        f"   <i>{esc(desc)}</i>\n"
        f"▸ <b>Timers:</b> Bots <code>{s.bot_delay}s</code> · Commands <code>{s.cmd_delay}s</code>\n"
        f"▸ <b>Bot Messages:</b> {flag(s.clean_bots)} · <b>Media Only:</b> {flag(s.clean_media_only)}\n"
        f"▸ <b>Commands:</b> {flag(s.clean_commands)} · <b>Inline via_bot:</b> {flag(s.clean_inline)}\n"
        f"▸ <b>Keep Pinned:</b> {flag(s.keep_pinned)} · <b>Keep Admin Reply:</b> {flag(s.keep_reply_to_admin)}\n"
        f"▸ <b>Night Window:</b> <code>{s.night_start:02d}:00–{s.night_end:02d}:00</code> ({night_now})\n"
        f"▸ <b>Anti-Raid:</b> {esc(raid_now)} (<code>{s.raid_threshold} msgs / {s.raid_window}s</code>)\n"
        f"▸ <b>Lists:</b> WL <code>{wl_count}</code> · BL <code>{bl_count}</code> · CmdWL <code>{cmd_wl_count}</code>\n"
        f"▸ <b>Log Channel:</b> <code>{s.log_chat_id or 'none'}</code>"
    )
    rows = [
        [
            button(f"Mode: {label}", callback_data="modes:open", icon="SLIDERS", style="primary"),
            button("Purge Tracked", callback_data="act:purge50", icon="TRASH", style="danger"),
        ],
        [
            button(f"Bots: {'ON' if s.clean_bots else 'OFF'}", callback_data="tog:clean_bots", style="success" if s.clean_bots else None),
            button(f"Cmds: {'ON' if s.clean_commands else 'OFF'}", callback_data="tog:clean_commands", style="success" if s.clean_commands else None),
        ],
        [
            button(f"Inline: {'ON' if s.clean_inline else 'OFF'}", callback_data="tog:clean_inline", style="success" if s.clean_inline else None),
            button(f"MediaOnly: {'ON' if s.clean_media_only else 'OFF'}", callback_data="tog:clean_media_only", style="success" if s.clean_media_only else None),
        ],
        [
            button(f"KeepPin: {'ON' if s.keep_pinned else 'OFF'}", callback_data="tog:keep_pinned", style="success" if s.keep_pinned else None),
            button(f"AdmReply: {'ON' if s.keep_reply_to_admin else 'OFF'}", callback_data="tog:keep_reply_to_admin", style="success" if s.keep_reply_to_admin else None),
        ],
        [
            button(f"BotDelay: {s.bot_delay}s", callback_data="cyc:bot_delay", icon="TIMER"),
            button(f"CmdDelay: {s.cmd_delay}s", callback_data="cyc:cmd_delay", icon="CLOCK"),
        ],
        [
            button(f"Anti-Raid: {'ON' if s.raid_enabled else 'OFF'}", callback_data="tog:raid_enabled", style="success" if s.raid_enabled else None),
            button(f"Edits: {'ON' if s.clean_edited_bots else 'OFF'}", callback_data="tog:clean_edited_bots", style="success" if s.clean_edited_bots else None),
        ],
        [
            button("Stats", callback_data="stats:open", icon="STATS"),
            button("Diag", callback_data="diag:open", icon="PING"),
            button("Close", callback_data="ui:close", icon="CLOSE", style="danger"),
        ],
    ]
    return text, {"inline_keyboard": rows}


def modes_card(current_mode: str) -> Tuple[str, dict]:
    cur_label, cur_icon, cur_desc = MODE_META.get(current_mode, MODE_META["standard"])
    lines = [
        f"{pe('SLIDERS')} <b>{small_caps('SELECT CLEANING MODE')}</b>\n",
        f"Active: {pe(cur_icon)} <b>{esc(cur_label)}</b> — <i>{esc(cur_desc)}</i>\n",
    ]
    rows: List[List[dict]] = []
    pair: List[dict] = []
    for key in MODE_KEYS:
        lbl, icon, _ = MODE_META[key]
        active = key == current_mode
        btn = button(
            ("• " if active else "") + lbl,
            callback_data=f"mode:{key}",
            icon=icon if active else None,
            style="success" if active else None,
        )
        pair.append(btn)
        if len(pair) == 2:
            rows.append(pair)
            pair = []
    if pair:
        rows.append(pair)
    rows.append([
        button("Back to Settings", callback_data="set:open", icon="BACK_ARROW", style="primary"),
        button("Close", callback_data="ui:close", icon="CLOSE", style="danger"),
    ])
    return "\n".join(lines), {"inline_keyboard": rows}


def stats_card(chat_title: str, s: ChatSettings, st: dict) -> Tuple[str, dict]:
    offenders = st.get("top_offenders") or []
    off_lines = [
        f"  {i+1}. <b>{esc(o['bot_name'] or o['bot_key'])}</b> — <code>{o['deleted_count']}</code>"
        for i, o in enumerate(offenders)
    ] or ["  <i>No deleted bot messages recorded yet.</i>"]
    text = (
        f"{pe('STATS')} <b>{small_caps('CHAT STATISTICS')}</b>\n"
        f"<i>{esc(chat_title or str(s.chat_id))}</i>\n\n"
        f"▸ <b>Deleted Today:</b> <code>{st['deleted_today']}</code>\n"
        f"▸ <b>Deleted Total:</b> <code>{st['total_deleted']}</code>\n"
        f"▸ <b>Bot Msgs Seen Today:</b> <code>{st['bot_seen_today']}</code>\n"
        f"▸ <b>Bot Msgs Seen Total:</b> <code>{st['total_bot_seen']}</code>\n"
        f"▸ <b>Queued Deletions:</b> <code>{st['queued']}</code>\n"
        f"▸ <b>Lists:</b> WL <code>{st['whitelist_count']}</code> · BL <code>{st['blacklist_count']}</code>\n"
        f"▸ <b>Last Bot Seen:</b> {esc(s.last_bot_seen_name or 'none')} ({fmt_ago(s.last_bot_seen_at)})\n\n"
        f"{pe('BOT')} <b>Top Cleaned Bots</b>\n" + "\n".join(off_lines)
    )
    kb = {
        "inline_keyboard": [
            [
                button("Refresh", callback_data="stats:open", icon="REFRESH", style="primary"),
                button("Settings", callback_data="set:open", icon="SETTINGS"),
            ],
            [button("Close", callback_data="ui:close", icon="CLOSE", style="danger")],
        ]
    }
    return text, kb


def diag_card(
    s: ChatSettings,
    rights: BotRights,
    *,
    api_rtt_ms: float,
    queue_depth: int,
    emoji_active: bool,
) -> Tuple[str, dict]:
    b2b_status = (
        f"{pe('CHECK_CIRCLE')} Seen <b>{esc(s.last_bot_seen_name)}</b> ({fmt_ago(s.last_bot_seen_at)})"
        if s.last_bot_seen_at
        else f"{pe('WARNING')} No other bot message seen yet — enable <b>Bot-to-Bot Mode</b> in @BotFather"
    )
    text = (
        f"{pe('PING')} <b>{small_caps('SYSTEM DIAGNOSTICS')}</b>\n\n"
        f"▸ <b>Group Status:</b> <code>{esc(rights.status)}</code>\n"
        f"▸ <b>Can Delete Messages:</b> {pe('CHECK_CIRCLE') + ' YES' if rights.can_delete_messages else pe('CLOSE') + ' NO'}\n"
        f"▸ <b>Bot-to-Bot Visibility:</b> {b2b_status}\n"
        f"▸ <b>Active Mode:</b> <code>{esc(s.mode)}</code>\n"
        f"▸ <b>API RTT:</b> <code>{api_rtt_ms:.0f} ms</code>\n"
        f"▸ <b>Scheduler Queue:</b> <code>{queue_depth}</code> pending\n"
        f"▸ <b>Premium Emojis:</b> {'Active' if emoji_active else 'Unicode Fallback'}"
    )
    kb = {
        "inline_keyboard": [
            [
                button("Re-check", callback_data="diag:open", icon="REFRESH", style="primary"),
                button("Settings", callback_data="set:open", icon="SETTINGS"),
            ],
            [button("Close", callback_data="ui:close", icon="CLOSE", style="danger")],
        ]
    }
    return text, kb


def staff_card(
    gstats: dict,
    maint: MaintenanceState,
    *,
    uptime_sec: float,
    api_requests: int,
    api_errors: int,
    rate_limits: int,
    emoji_active: bool,
) -> Tuple[str, dict]:
    modes_str = ", ".join(f"{m}:{c}" for m, c in gstats["modes"]) or "none"
    top_str = "\n".join(
        f"  {i+1}. <b>{esc(b['bot_name'] or b['bot_key'])}</b> — <code>{b['c']}</code>"
        for i, b in enumerate(gstats["top_bots"])
    ) or "  <i>none yet</i>"
    maint_txt = f"{pe('WARNING')} <b>ON</b>" if maint.enabled else f"{pe('CHECK_CIRCLE')} <b>OFF</b>"
    engine_txt = "Paused (Maint)" if (maint.enabled and maint.pause_engine) else ("Pause on Maint" if maint.pause_engine else "Keep Running")
    text = (
        f"{pe('CROWN')} <b>{small_caps('STAFF CONTROL PANEL')}</b>\n\n"
        f"▸ <b>Maintenance:</b> {maint_txt} (Engine: <code>{engine_txt}</code>)\n"
        f"▸ <b>Uptime:</b> <code>{fmt_uptime(uptime_sec)}</code>\n"
        f"▸ <b>Chats:</b> <code>{gstats['active_groups']}</code> groups · <code>{gstats['active_private']}</code> private · <code>{gstats['banned_chats']}</code> banned\n"
        f"▸ <b>Active:</b> 24h <code>{gstats['active_24h']}</code> · 7d <code>{gstats['active_7d']}</code>\n"
        f"▸ <b>Deleted:</b> Today <code>{gstats['deleted_today']}</code> · Total <code>{gstats['total_deleted']}</code>\n"
        f"▸ <b>Bot Msgs Seen:</b> Today <code>{gstats['bot_seen_today']}</code> · Total <code>{gstats['total_bot_seen']}</code>\n"
        f"▸ <b>Queue:</b> <code>{gstats['queued']}</code> · <b>API:</b> <code>{api_requests}</code> req / <code>{api_errors}</code> err / <code>{rate_limits}</code> 429\n"
        f"▸ <b>Emojis:</b> {'Premium Active' if emoji_active else 'Fallback Unicode'}\n"
        f"▸ <b>Modes:</b> <code>{esc(modes_str)}</code>\n\n"
        f"{pe('BOT')} <b>Global Top Cleaned Bots</b>\n{top_str}"
        f"{_notice_block(maint)}"
    )
    kb = {
        "inline_keyboard": [
            [
                button(
                    "Maint: OFF" if maint.enabled else "Maint: ON",
                    callback_data="staff:maint_toggle",
                    icon="WARNING" if not maint.enabled else "CHECK_CIRCLE",
                    style="danger" if not maint.enabled else "success",
                ),
                button("Refresh", callback_data="staff:open", icon="REFRESH", style="primary"),
            ],
            [
                button(
                    f"Engine: {engine_txt}",
                    callback_data="staff:engine_toggle",
                    icon="POWER",
                ),
                button("Audit Log", callback_data="staff:audit", icon="RULES"),
            ],
            [button("Close", callback_data="ui:close", icon="CLOSE", style="danger")],
        ]
    }
    return text, kb
