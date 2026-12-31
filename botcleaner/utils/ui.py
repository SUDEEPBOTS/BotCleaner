"""Mature, minimal Telegram Rich Message (Bot API 10.1+) cards with collapsible <details> blocks.

Returns `(rich_html, fallback_reply_markup)` so callers automatically degrade to standard HTML
on older Bot API servers while rendering native collapsible sections + styled custom-emoji buttons
on Telegram's latest clients.
"""

from __future__ import annotations

import time
from typing import Dict, List, Tuple

from ..config import Config
from ..core.db import ChatSettings, MaintenanceState
from .emoji import button, esc, pe, rich_btn
from ..core.modes import MODE_KEYS, MODE_META, is_in_night_window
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
    if not parts:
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


def _notice_html(maint: MaintenanceState) -> str:
    blocks: List[str] = []
    if maint.enabled:
        eta = f" — ETA: <code>{esc(maint.eta)}</code>" if maint.eta else ""
        blocks.append(
            f"<aside>{pe('WARNING')} <b>Maintenance</b>{eta}<br/>{esc(maint.reason)}</aside>"
        )
    if maint.notice:
        blocks.append(f"<aside>{pe('MEGAPHONE')} {esc(maint.notice)}</aside>")
    return "".join(blocks)


def _flag(v: bool) -> str:
    return f"{pe('CHECK_CIRCLE')} On" if v else f"{pe('CLOSE')} Off"


def start_card(bot_username: str, config: Config, maint: MaintenanceState, *, is_group: bool = False) -> Tuple[str, dict]:
    add_url = f"https://t.me/{bot_username}?startgroup=true&admin=delete_messages+restrict_members"
    inline_btns: List[str] = []
    fb_rows: List[List[dict]] = []

    if not is_group and bot_username:
        inline_btns.append(rich_btn("Add to Group", url=add_url, icon="PLUS", style="success"))
        fb_rows.append([button("Add to Group", url=add_url, icon="PLUS", style="success")])

    inline_btns.append(rich_btn("Help", callback_data="help:overview", icon="HELP_SUPPORT", style="primary"))
    inline_btns.append(rich_btn("Modes", callback_data="modes:open" if is_group else "help:modes", icon="SLIDERS", style="primary"))
    fb_rows.append([
        button("Help", callback_data="help:overview", icon="HELP_SUPPORT", style="primary"),
        button("Modes", callback_data="modes:open" if is_group else "help:modes", icon="SLIDERS", style="primary"),
    ])
    if is_group:
        inline_btns.append(rich_btn("Settings", callback_data="set:open", icon="SETTINGS"))
        fb_rows.append([button("Settings", callback_data="set:open", icon="SETTINGS"), button("Guards", callback_data="guard:open", icon="SHIELD")])
    if config.support_url:
        inline_btns.append(rich_btn("Support", url=config.support_url, icon="CHAT_BUBBLE"))
        fb_rows.append([button("Support", url=config.support_url, icon="CHAT_BUBBLE")])

    rich = (
        f"<h3>{pe('SHIELD_CHECK')} Group Cleaner</h3>"
        f"<p>Auto-cleans other bots' messages, spam links, invite links, and bio-link promos "
        f"using Telegram's Bot-to-Bot update.</p>"
        f"{_notice_html(maint)}"
        f"<details><summary>{pe('LIST')} Quick Reference</summary>"
        f"<ul>"
        f"<li><b>12 modes</b> — standard, instant, strict, night, anti-raid, dry-run</li>"
        f"<li><b>Link guard</b> — URLs, hidden text links, button URLs, invites, shorteners</li>"
        f"<li><b>Bio guard</b> — checks user bios via Kurigram MTProto or Bot API</li>"
        f"<li><b>Bot-to-Bot</b> — enable in @BotFather + set admin delete rights</li>"
        f"</ul></details>"
        f"<p>{' '.join(inline_btns)}</p>"
    )
    return rich, {"inline_keyboard": fb_rows}


HELP_PAGES: Dict[str, Tuple[str, str]] = {
    "overview": (
        "Overview",
        (
            f"<h3>{pe('INFO')} Commands</h3>"
            f"<ul>"
            f"<li><code>/settings</code> (<code>/panel</code>) — cleaner panel</li>"
            f"<li><code>/modes</code> — switch cleaning mode</li>"
            f"<li><code>/guards</code> — link &amp; bio protection panel</li>"
            f"<li><code>/cleanbots [n]</code> — purge tracked bot messages</li>"
            f"<li><code>/timer &lt;sec&gt;</code> · <code>/cmdtimer &lt;sec&gt;</code></li>"
            f"<li><code>/stats</code> · <code>/diag</code> · <code>/reload</code></li>"
            f"</ul>"
        ),
    ),
    "admin": (
        "GC Admin",
        (
            f"<h3>{pe('SHIELD_CHECK')} Group Admin</h3>"
            f"<ul>"
            f"<li><code>/mute [dur]</code> — mute user (e.g. <code>10m</code>, <code>2h</code>, <code>1d</code>)</li>"
            f"<li><code>/unmute</code> — restore send permissions</li>"
            f"<li><code>/ban [reason]</code> · <code>/unban</code> · <code>/kick</code></li>"
            f"<li><code>/warns</code> · <code>/resetwarns</code> — manage user warnings</li>"
            f"<li><code>/del</code> — delete replied message instantly</li>"
            f"<li><code>/reload</code> — refresh admin &amp; bot rights cache</li>"
            f"</ul>"
            f"<details><summary>Tip</summary><p>Reply to a user's message or pass their numeric <code>user_id</code>.</p></details>"
        ),
    ),
    "modes": (
        "Modes",
        (
            f"<h3>{pe('SLIDERS')} Cleaning Modes</h3>"
            f"<ul>"
            f"<li><b>off</b> — track only</li>"
            f"<li><b>standard</b> — bots &amp; commands on timer</li>"
            f"<li><b>instant</b> — 0s bot delete</li>"
            f"<li><b>commands</b> — /commands &amp; bot replies</li>"
            f"<li><b>inline</b> — via_bot inline results</li>"
            f"<li><b>strict</b> — aggressive all-in-one</li>"
            f"<li><b>whitelist_only</b> — allow listed bots only</li>"
            f"<li><b>blacklist_only</b> — delete listed bots only</li>"
            f"<li><b>silent_media</b> — block bot &amp; inline media</li>"
            f"<li><b>night</b> — strict inside night window</li>"
            f"<li><b>raid</b> — burst flood protection</li>"
            f"<li><b>dry_run</b> — log matches only</li>"
            f"</ul>"
        ),
    ),
    "guards": (
        "Link & Bio",
        (
            f"<h3>{pe('SHIELD')} Link &amp; Bio Guards</h3>"
            f"<p>Catches normal URLs, hidden <code>text_link</code>, inline button URLs, "
            f"obfuscated links (<code>t . me</code>), invites, shorteners, and promo bios.</p>"
            f"<details open><summary>Commands</summary><ul>"
            f"<li><code>/link on|off</code> · <code>/linkaction delete|warn|mute|ban</code></li>"
            f"<li><code>/linkwl add|rm|list &lt;domain&gt;</code></li>"
            f"<li><code>/bio on|off</code> · <code>/bioaction delete|warn|mute|ban</code></li>"
            f"<li><code>/biowl add|rm|list &lt;user_id&gt;</code></li>"
            f"<li><code>/biokw add|rm|list &lt;word&gt;</code></li>"
            f"<li><code>/warnlimit &lt;1..10&gt;</code></li>"
            f"</ul></details>"
        ),
    ),
    "b2b": (
        "Setup",
        (
            f"<h3>{pe('BOT')} Setup</h3>"
            f"<ol>"
            f"<li>Enable <b>Bot-to-Bot Communication Mode</b> in @BotFather</li>"
            f"<li>Turn <b>Group Privacy OFF</b> or grant Admin in the group</li>"
            f"<li>Enable <b>Delete Messages</b> (and <b>Ban Users</b> for mute/ban actions)</li>"
            f"<li>For full bio scanning across all members, set <code>API_ID</code> &amp; <code>API_HASH</code> (Kurigram)</li>"
            f"<li>Run <code>/diag</code> to verify</li>"
            f"</ol>"
            f"<details><summary>Lists &amp; Scheduling</summary><ul>"
            f"<li><code>/wl add|rm|list @bot|id</code> · <code>/bl add|rm|list @bot|id</code></li>"
            f"<li><code>/cmdwl add|rm|list &lt;cmd&gt;</code></li>"
            f"<li><code>/setlog &lt;chat_id&gt;</code> · <code>/clearlog</code></li>"
            f"<li><code>/night &lt;start&gt; &lt;end&gt; [tz_min]</code></li>"
            f"<li><code>/raid &lt;msgs&gt; &lt;sec&gt; [dur_sec]</code></li>"
            f"</ul></details>"
        ),
    ),
    "staff": (
        "Staff",
        (
            f"<h3>{pe('CROWN')} Staff &amp; Maintenance</h3>"
            f"<details open><summary>DM Commands</summary><ul>"
            f"<li><code>/staff</code> · <code>/gstats</code> · <code>/audit [n]</code> · <code>/chatinfo &lt;id&gt;</code></li>"
            f"<li><code>/maintenance on [reason] | off | eta &lt;t&gt; | pause_engine on|off</code></li>"
            f"<li><code>/notice &lt;text|off&gt;</code> · <code>/announce &lt;id&gt; &lt;text&gt;</code></li>"
            f"<li><code>/broadcast [all|groups|private|active7d|stop]</code></li>"
            f"<li><code>/gban &lt;id&gt; [reason]</code> · <code>/gunban &lt;id&gt;</code></li>"
            f"<li><code>/staffadd &lt;uid&gt;</code> · <code>/staffrm &lt;uid&gt;</code> · <code>/stafflist</code></li>"
            f"</ul></details>"
        ),
    ),
}


def group_help_redirect_card(bot_username: str) -> Tuple[str, dict]:
    """Compact group /help prompt that opens the full interactive guide in DM."""
    dm_url = f"https://t.me/{bot_username}?start=help" if bot_username else ""
    btns = []
    fb_row = []
    if dm_url:
        btns.append(rich_btn("Open Help in DM", url=dm_url, icon="SEND_PAPERPLANE", style="success"))
        fb_row.append(button("Open Help in DM", url=dm_url, icon="SEND_PAPERPLANE", style="success"))
    btns.append(rich_btn("Settings", callback_data="set:open", icon="SETTINGS", style="primary"))
    btns.append(rich_btn("Guards", callback_data="guard:open", icon="SHIELD", style="primary"))
    fb_row.append(button("Settings", callback_data="set:open", icon="SETTINGS", style="primary"))
    fb_row.append(button("Guards", callback_data="guard:open", icon="SHIELD", style="primary"))
    rich = (
        f"<p>{pe('HELP_SUPPORT')} Full help &amp; setup are in DM to keep chat clean.</p>"
        f"<p>{' '.join(btns)}</p>"
    )
    return rich, {"inline_keyboard": [fb_row]}


def help_card(page: str, maint: MaintenanceState, *, is_staff: bool = False) -> Tuple[str, dict]:
    if page not in HELP_PAGES or (page == "staff" and not is_staff):
        page = "overview"
    _, body = HELP_PAGES[page]
    tabs = ["overview", "admin", "modes", "guards", "b2b"] + (["staff"] if is_staff else [])
    r_btns = [
        rich_btn(HELP_PAGES[k][0], callback_data=f"help:{k}", style="primary" if k == page else None)
        for k in tabs
    ]
    r_btns.append(rich_btn("Close", callback_data="ui:close", icon="CLOSE", style="danger"))
    rich = f"{body}{_notice_html(maint)}<p>{' '.join(r_btns)}</p>"

    row1 = [button(HELP_PAGES[k][0], callback_data=f"help:{k}", style="primary" if k == page else None) for k in tabs[:3]]
    row2 = [button(HELP_PAGES[k][0], callback_data=f"help:{k}", style="primary" if k == page else None) for k in tabs[3:]]
    fb_rows = [row1] + ([row2] if row2 else []) + [[button("Close", callback_data="ui:close", icon="CLOSE", style="danger")]]
    return rich, {"inline_keyboard": fb_rows}


def settings_card(
    s: ChatSettings,
    rights: BotRights,
    wl_count: int,
    bl_count: int,
    cmd_wl_count: int,
    bio_backend: str = "botapi",
) -> Tuple[str, dict]:
    label, icon, desc = MODE_META.get(s.mode, MODE_META["standard"])
    night_label = (
        ("Night" if is_in_night_window(s) else "Day")
        if s.mode == "night"
        else f"UTC{s.night_tz_offset:+d}m"
    )
    raid_txt = f"Active ({s.raid_until - int(time.time())}s)" if s.raid_until > int(time.time()) else ("On" if s.raid_enabled else "Off")
    perm = f"{pe('CHECK_CIRCLE')} Ready" if rights.can_delete_messages else f"{pe('WARNING')} No delete right"

    bots_lbl = f"Bots: {'On' if s.clean_bots else 'Off'}"
    cmds_lbl = f"Cmds: {'On' if s.clean_commands else 'Off'}"
    inl_lbl = f"Inline: {'On' if s.clean_inline else 'Off'}"
    rich = (
        f"<h3>{pe('SETTINGS')} Cleaner Settings</h3>"
        f"<p>Mode: {pe(icon)} <b>{esc(label)}</b> · Rights: {perm}<br/>"
        f"<i>{esc(desc)}</i></p>"
        f"<p>"
        f"{rich_btn(f'Mode: {label}', callback_data='modes:open', icon='SLIDERS', style='primary')} "
        f"{rich_btn('Link & Bio', callback_data='guard:open', icon='SHIELD', style='primary')} "
        f"{rich_btn('Purge', callback_data='act:purge50', icon='TRASH', style='danger')}"
        f"</p>"
        f"<p>"
        f"{rich_btn(bots_lbl, callback_data='tog:clean_bots', icon='BOT', style='success' if s.clean_bots else 'danger')} "
        f"{rich_btn(cmds_lbl, callback_data='tog:clean_commands', icon='TERMINAL', style='success' if s.clean_commands else 'danger')} "
        f"{rich_btn(inl_lbl, callback_data='tog:clean_inline', icon='SEARCH', style='success' if s.clean_inline else 'danger')}"
        f"</p>"
        f"<details><summary>{pe('SLIDERS')} Timers &amp; Exemptions</summary>"
        f"<ul>"
        f"<li>Bot delay: <code>{s.bot_delay}s</code> · Cmd delay: <code>{s.cmd_delay}s</code></li>"
        f"<li>Media only: {_flag(s.clean_media_only)} · Bot edits: {_flag(s.clean_edited_bots)}</li>"
        f"<li>Keep pinned: {_flag(s.keep_pinned)} · Keep admin reply: {_flag(s.keep_reply_to_admin)}</li>"
        f"<li>Night window: <code>{s.night_start:02d}:00–{s.night_end:02d}:00</code> ({night_label})</li>"
        f"<li>Anti-raid: {raid_txt} (<code>{s.raid_threshold}/{s.raid_window}s</code>)</li>"
        f"<li>Lists: WL <code>{wl_count}</code> · BL <code>{bl_count}</code> · CmdWL <code>{cmd_wl_count}</code></li>"
        f"<li>Log chat: <code>{s.log_chat_id or 'none'}</code> · Bio: <code>{esc(bio_backend)}</code></li>"
        f"</ul>"
        f"<p>"
        f"{rich_btn(f'KeepPin', callback_data='tog:keep_pinned', style='success' if s.keep_pinned else 'danger')} "
        f"{rich_btn(f'AdmReply', callback_data='tog:keep_reply_to_admin', style='success' if s.keep_reply_to_admin else 'danger')} "
        f"{rich_btn(f'MediaOnly', callback_data='tog:clean_media_only', style='success' if s.clean_media_only else 'danger')} "
        f"{rich_btn(f'Raid', callback_data='tog:raid_enabled', style='success' if s.raid_enabled else 'danger')}"
        f"</p>"
        f"<p>"
        f"{rich_btn(f'Bot {s.bot_delay}s', callback_data='cyc:bot_delay', icon='TIMER')} "
        f"{rich_btn(f'Cmd {s.cmd_delay}s', callback_data='cyc:cmd_delay', icon='CLOCK')} "
        f"{rich_btn(f'Edits', callback_data='tog:clean_edited_bots', style='success' if s.clean_edited_bots else None)}"
        f"</p>"
        f"</details>"
        f"<p>"
        f"{rich_btn('Stats', callback_data='stats:open', icon='STATS')} "
        f"{rich_btn('Diag', callback_data='diag:open', icon='PING')} "
        f"{rich_btn('Close', callback_data='ui:close', icon='CLOSE', style='danger')}"
        f"</p>"
    )
    fb_rows = [
        [
            button(f"Mode: {label}", callback_data="modes:open", icon="SLIDERS", style="primary"),
            button("Link & Bio", callback_data="guard:open", icon="SHIELD", style="primary"),
        ],
        [
            button(f"Bots: {'On' if s.clean_bots else 'Off'}", callback_data="tog:clean_bots", style="success" if s.clean_bots else "danger"),
            button(f"Cmds: {'On' if s.clean_commands else 'Off'}", callback_data="tog:clean_commands", style="success" if s.clean_commands else "danger"),
        ],
        [
            button(f"Inline: {'On' if s.clean_inline else 'Off'}", callback_data="tog:clean_inline", style="success" if s.clean_inline else "danger"),
            button(f"KeepPin: {'On' if s.keep_pinned else 'Off'}", callback_data="tog:keep_pinned", style="success" if s.keep_pinned else "danger"),
        ],
        [
            button(f"BotDelay: {s.bot_delay}s", callback_data="cyc:bot_delay", icon="TIMER"),
            button(f"CmdDelay: {s.cmd_delay}s", callback_data="cyc:cmd_delay", icon="CLOCK"),
        ],
        [
            button("Purge", callback_data="act:purge50", icon="TRASH", style="danger"),
            button("Stats", callback_data="stats:open", icon="STATS"),
            button("Close", callback_data="ui:close", icon="CLOSE", style="danger"),
        ],
    ]
    return rich, {"inline_keyboard": fb_rows}


def guards_card(
    s: ChatSettings,
    link_wl_count: int,
    bio_wl_count: int,
    bio_kw_count: int,
    bio_backend: str,
) -> Tuple[str, dict]:
    links_lbl = f"Links: {'On' if s.anti_link else 'Off'}"
    bio_lbl = f"Bio: {'On' if s.anti_bio_link else 'Off'}"
    rich = (
        f"<h3>{pe('SHIELD')} Link &amp; Bio Guards</h3>"
        f"<p><b>Link Guard:</b> {_flag(s.anti_link)} · Action: <code>{esc(s.link_action)}</code><br/>"
        f"<b>Bio Guard:</b> {_flag(s.anti_bio_link)} · Action: <code>{esc(s.bio_action)}</code> (<code>{esc(bio_backend)}</code>)</p>"
        f"<p>"
        f"{rich_btn(links_lbl, callback_data='tog:anti_link', icon='LINK', style='success' if s.anti_link else 'danger')} "
        f"{rich_btn(f'LinkAct: {s.link_action}', callback_data='cyc:link_action', style='primary')} "
        f"{rich_btn(bio_lbl, callback_data='tog:anti_bio_link', icon='USER', style='success' if s.anti_bio_link else 'danger')} "
        f"{rich_btn(f'BioAct: {s.bio_action}', callback_data='cyc:bio_action', style='primary')}"
        f"</p>"
        f"<details><summary>{pe('SLIDERS')} Filter Rules</summary>"
        f"<ul>"
        f"<li>Block bot spam links: {_flag(s.link_bots_always)}</li>"
        f"<li>Block invite links: {_flag(s.link_block_invites)} · Shorteners: {_flag(s.link_block_shorteners)}</li>"
        f"<li>Block @mentions in text: {_flag(s.link_block_mentions)} · in bio: {_flag(s.bio_block_mentions)}</li>"
        f"<li>Exempt admins from bio guard: {_flag(s.bio_exempt_admins)}</li>"
        f"<li>Warn limit: <code>{s.warn_limit}</code> · Whitelists: domain <code>{link_wl_count}</code>, bio user <code>{bio_wl_count}</code>, bio words <code>{bio_kw_count}</code></li>"
        f"</ul>"
        f"<p>"
        f"{rich_btn('BotLinks', callback_data='tog:link_bots_always', style='success' if s.link_bots_always else 'danger')} "
        f"{rich_btn('Invites', callback_data='tog:link_block_invites', style='success' if s.link_block_invites else 'danger')} "
        f"{rich_btn('Shorteners', callback_data='tog:link_block_shorteners', style='success' if s.link_block_shorteners else 'danger')} "
        f"{rich_btn('@Mentions', callback_data='tog:link_block_mentions', style='success' if s.link_block_mentions else None)}"
        f"</p>"
        f"<p>"
        f"{rich_btn('BioInvites', callback_data='tog:bio_check_invites', style='success' if s.bio_check_invites else None)} "
        f"{rich_btn('Bio@', callback_data='tog:bio_block_mentions', style='success' if s.bio_block_mentions else None)} "
        f"{rich_btn('BioAdmExempt', callback_data='tog:bio_exempt_admins', style='success' if s.bio_exempt_admins else 'danger')}"
        f"</p>"
        f"</details>"
        f"<p>"
        f"{rich_btn('Back', callback_data='set:open', icon='BACK_ARROW', style='primary')} "
        f"{rich_btn('Close', callback_data='ui:close', icon='CLOSE', style='danger')}"
        f"</p>"
    )
    fb_rows = [
        [
            button(f"Links: {'On' if s.anti_link else 'Off'}", callback_data="tog:anti_link", icon="LINK", style="success" if s.anti_link else "danger"),
            button(f"Action: {s.link_action}", callback_data="cyc:link_action", style="primary"),
        ],
        [
            button(f"Bio: {'On' if s.anti_bio_link else 'Off'}", callback_data="tog:anti_bio_link", icon="USER", style="success" if s.anti_bio_link else "danger"),
            button(f"Action: {s.bio_action}", callback_data="cyc:bio_action", style="primary"),
        ],
        [
            button(f"Invites: {'On' if s.link_block_invites else 'Off'}", callback_data="tog:link_block_invites", style="success" if s.link_block_invites else None),
            button(f"Shorteners: {'On' if s.link_block_shorteners else 'Off'}", callback_data="tog:link_block_shorteners", style="success" if s.link_block_shorteners else None),
        ],
        [
            button("Back", callback_data="set:open", icon="BACK_ARROW", style="primary"),
            button("Close", callback_data="ui:close", icon="CLOSE", style="danger"),
        ],
    ]
    return rich, {"inline_keyboard": fb_rows}


def modes_card(current_mode: str) -> Tuple[str, dict]:
    cur_label, cur_icon, cur_desc = MODE_META.get(current_mode, MODE_META["standard"])
    r_btns: List[str] = []
    fb_rows: List[List[dict]] = []
    pair: List[dict] = []
    for key in MODE_KEYS:
        lbl, icon, _ = MODE_META[key]
        active = key == current_mode
        r_btns.append(
            rich_btn(
                lbl,
                callback_data=f"mode:{key}",
                icon=icon if active else None,
                style="success" if active else None,
            )
        )
        pair.append(button(lbl, callback_data=f"mode:{key}", icon=icon if active else None, style="success" if active else None))
        if len(pair) == 2:
            fb_rows.append(pair)
            pair = []
    if pair:
        fb_rows.append(pair)
    fb_rows.append([button("Back", callback_data="set:open", icon="BACK_ARROW", style="primary"), button("Close", callback_data="ui:close", icon="CLOSE", style="danger")])

    rows_html = []
    for i in range(0, len(r_btns), 3):
        rows_html.append(f"<p>{' '.join(r_btns[i:i+3])}</p>")
    rich = (
        f"<h3>{pe('SLIDERS')} Modes</h3>"
        f"<p>Selected: {pe(cur_icon)} <b>{esc(cur_label)}</b> — <i>{esc(cur_desc)}</i></p>"
        + "".join(rows_html)
        + f"<p>{rich_btn('Back', callback_data='set:open', icon='BACK_ARROW', style='primary')} "
        f"{rich_btn('Close', callback_data='ui:close', icon='CLOSE', style='danger')}</p>"
    )
    return rich, {"inline_keyboard": fb_rows}


def stats_card(chat_title: str, s: ChatSettings, st: dict) -> Tuple[str, dict]:
    offenders = st.get("top_offenders") or []
    off_html = "".join(
        f"<li><b>{esc(o['bot_name'] or o['bot_key'])}</b> — <code>{o['deleted_count']}</code></li>"
        for o in offenders
    ) or "<li><i>none</i></li>"
    rich = (
        f"<h3>{pe('STATS')} {esc(chat_title or str(s.chat_id))}</h3>"
        f"<ul>"
        f"<li>Deleted: <code>{st['deleted_today']}</code> today · <code>{st['total_deleted']}</code> total</li>"
        f"<li>Bots seen: <code>{st['bot_seen_today']}</code> today · <code>{st['total_bot_seen']}</code> total</li>"
        f"<li>Pending queue: <code>{st['queued']}</code> · WL <code>{st['whitelist_count']}</code> · BL <code>{st['blacklist_count']}</code></li>"
        f"<li>Last bot: {esc(s.last_bot_seen_name or 'none')} ({fmt_ago(s.last_bot_seen_at)})</li>"
        f"</ul>"
        f"<details><summary>{pe('BOT')} Top Cleaned Bots</summary><ul>{off_html}</ul></details>"
        f"<p>{rich_btn('Refresh', callback_data='stats:open', icon='REFRESH', style='primary')} "
        f"{rich_btn('Settings', callback_data='set:open', icon='SETTINGS')} "
        f"{rich_btn('Close', callback_data='ui:close', icon='CLOSE', style='danger')}</p>"
    )
    kb = {
        "inline_keyboard": [
            [button("Refresh", callback_data="stats:open", icon="REFRESH", style="primary"), button("Settings", callback_data="set:open", icon="SETTINGS")],
            [button("Close", callback_data="ui:close", icon="CLOSE", style="danger")],
        ]
    }
    return rich, kb


def diag_card(
    s: ChatSettings,
    rights: BotRights,
    *,
    api_rtt_ms: float,
    queue_depth: int,
    emoji_active: bool,
    rich_active: bool = True,
    bio_backend: str = "botapi",
) -> Tuple[str, dict]:
    b2b = (
        f"{pe('CHECK_CIRCLE')} {esc(s.last_bot_seen_name)} ({fmt_ago(s.last_bot_seen_at)})"
        if s.last_bot_seen_at
        else f"{pe('WARNING')} none seen yet"
    )
    rich = (
        f"<h3>{pe('PING')} Diagnostics</h3>"
        f"<ul>"
        f"<li>Role: <code>{esc(rights.status)}</code> · Delete right: {_flag(rights.can_delete_messages)}</li>"
        f"<li>Bot-to-Bot seen: {b2b}</li>"
        f"<li>Mode: <code>{esc(s.mode)}</code> · Link guard: {_flag(s.anti_link)} · Bio guard: {_flag(s.anti_bio_link)} (<code>{esc(bio_backend)}</code>)</li>"
        f"<li>API RTT: <code>{api_rtt_ms:.0f} ms</code> · Queue: <code>{queue_depth}</code></li>"
        f"<li>Rich UI: {'on' if rich_active else 'html fallback'} · Custom emoji: {'on' if emoji_active else 'unicode'}</li>"
        f"</ul>"
        f"<p>{rich_btn('Re-check', callback_data='diag:open', icon='REFRESH', style='primary')} "
        f"{rich_btn('Settings', callback_data='set:open', icon='SETTINGS')} "
        f"{rich_btn('Close', callback_data='ui:close', icon='CLOSE', style='danger')}</p>"
    )
    kb = {
        "inline_keyboard": [
            [button("Re-check", callback_data="diag:open", icon="REFRESH", style="primary"), button("Settings", callback_data="set:open", icon="SETTINGS")],
            [button("Close", callback_data="ui:close", icon="CLOSE", style="danger")],
        ]
    }
    return rich, kb


def staff_card(
    gstats: dict,
    maint: MaintenanceState,
    *,
    uptime_sec: float,
    api_requests: int,
    api_errors: int,
    rate_limits: int,
    emoji_active: bool,
    bio_backend: str = "botapi",
) -> Tuple[str, dict]:
    modes_str = ", ".join(f"{m}:{c}" for m, c in gstats["modes"]) or "none"
    top_html = "".join(
        f"<li><b>{esc(b['bot_name'] or b['bot_key'])}</b> — <code>{b['c']}</code></li>"
        for b in gstats["top_bots"]
    ) or "<li><i>none</i></li>"
    maint_txt = f"{pe('WARNING')} On" if maint.enabled else f"{pe('CHECK_CIRCLE')} Off"
    eng_lbl = "Pause on Maint: On" if maint.pause_engine else "Pause on Maint: Off"
    rich = (
        f"<h3>{pe('CROWN')} Staff Console</h3>"
        f"<ul>"
        f"<li>Maintenance: {maint_txt} · Uptime: <code>{fmt_uptime(uptime_sec)}</code></li>"
        f"<li>Chats: <code>{gstats['active_groups']}</code> grp · <code>{gstats['active_private']}</code> dm · <code>{gstats['banned_chats']}</code> banned</li>"
        f"<li>Deleted: <code>{gstats['deleted_today']}</code> today · <code>{gstats['total_deleted']}</code> total</li>"
        f"<li>API: <code>{api_requests}</code> req · <code>{api_errors}</code> err · <code>{rate_limits}</code> 429 · Queue <code>{gstats['queued']}</code></li>"
        f"<li>Bio backend: <code>{esc(bio_backend)}</code> · Emoji: {'custom' if emoji_active else 'unicode'}</li>"
        f"</ul>"
        f"<details><summary>{pe('STATS')} Modes &amp; Top Bots</summary>"
        f"<p>Modes: <code>{esc(modes_str)}</code></p><ul>{top_html}</ul></details>"
        f"{_notice_html(maint)}"
        f"<p>"
        f"{rich_btn('Maint Off' if maint.enabled else 'Maint On', callback_data='staff:maint_toggle', icon='CHECK_CIRCLE' if maint.enabled else 'WARNING', style='success' if maint.enabled else 'danger')} "
        f"{rich_btn('Refresh', callback_data='staff:open', icon='REFRESH', style='primary')} "
        f"{rich_btn('Audit', callback_data='staff:audit', icon='RULES')}"
        f"</p>"
        f"<p>"
        f"{rich_btn(eng_lbl, callback_data='staff:engine_toggle', icon='POWER')} "
        f"{rich_btn('Close', callback_data='ui:close', icon='CLOSE', style='danger')}"
        f"</p>"
    )
    kb = {
        "inline_keyboard": [
            [
                button("Maint Off" if maint.enabled else "Maint On", callback_data="staff:maint_toggle", icon="CHECK_CIRCLE" if maint.enabled else "WARNING", style="success" if maint.enabled else "danger"),
                button("Refresh", callback_data="staff:open", icon="REFRESH", style="primary"),
            ],
            [
                button(eng_lbl, callback_data="staff:engine_toggle", icon="POWER"),
                button("Audit", callback_data="staff:audit", icon="RULES"),
            ],
            [button("Close", callback_data="ui:close", icon="CLOSE", style="danger")],
        ]
    }
    return rich, kb
