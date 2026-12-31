from __future__ import annotations

import html
import logging
from typing import Dict, Iterable, List, Optional, Tuple

logger = logging.getLogger(__name__)

BLANK_BTN_TEXT = "\u2060"


VERIFIED_EMOJIS: Dict[str, Tuple[str, str]] = {
    "BOT": ("5409098988156629257", "👾"),
    "USER": ("5408846628763217930", "👤"),
    "USERS_GROUP": ("5409132617750555920", "🫂"),
    "CHAT_BUBBLE": ("5116468787377341336", "💬"),
    "SEND_PAPERPLANE": ("5409218053240008318", "✈️"),
    "BELL_NOTIFY": ("5409014205502207626", "🔔"),
    "MEGAPHONE": ("6066739479962462015", "📣"),
    "BROADCAST_LIVE": ("5116508099213001597", "🚨"),
    "HELP_SUPPORT": ("5116240346656801621", "❓"),
    "INFO": ("5408905620139028881", "📝"),
    "WARNING": ("5408943604829794451", "⚠️"),
    "BAN_BLOCK": ("5116151848855667552", "🚫"),
    "CLOSE": ("5409280837071941659", "✖️"),
    "CHECK": ("5406690851533370477", "✅"),
    "CHECK_CIRCLE": ("5406690851533370477", "✅"),
    "VERIFIED": ("5406690851533370477", "✅"),
    "PLUS": ("5408947088048271132", "➕"),
    "MINUS": ("4915890090917495591", "⛔️"),
    "REFRESH": ("5408891085969700325", "🔄"),
    "SEARCH": ("6066390569704240313", "🔎"),
    "SETTINGS": ("5408910121264756249", "⚙️"),
    "HOME": ("", "🏠"),
    "MENU": ("5408995930416362034", "⌨"),
    "GRID": ("5408995930416362034", "⌨"),
    "BACK_ARROW": ("5409284148491726576", "⬅️"),
    "FORWARD_ARROW": ("5408834199127864608", "➡️"),
    "LEFT_CHEVRON": ("5409284148491726576", "⬅️"),
    "RIGHT_CHEVRON": ("5408834199127864608", "➡️"),
    "REPLY_UNDO": ("5409284148491726576", "⬅️"),
    "LINK": ("5409032416163540795", "🔗"),
    "COPY": ("5408905620139028881", "📝"),
    "EDIT_PENCIL": ("5408905620139028881", "📝"),
    "TRASH": ("5408832111773757273", "🗑️"),
    "POWER": ("5084813564145828384", "🪫"),
    "LOGOUT_EXIT": ("5408830295002593386", "📤"),
    "CROWN": ("", "👑"),
    "TROPHY": ("4904832912362309275", "🔝"),
    "STAR": ("5409271925014801629", "🌟"),
    "SPARKLES": ("5104960787579929462", "✨"),
    "DIAMOND": ("", "💎"),
    "FIRE": ("5409127373595487294", "🔥"),
    "BOLT": ("5085022089103016925", "⚡️"),
    "LOCK": ("4904500559203009298", "🔒"),
    "UNLOCK": ("5409320020058584473", "🔓"),
    "SHIELD": ("", "🛡️"),
    "SHIELD_CHECK": ("5406690851533370477", "✅"),
    "KEY": ("4904500559203009298", "🔒"),
    "CLOCK": ("5408910404732595664", "🕐"),
    "TIMER": ("5123230779593196220", "⏰"),
    "CALENDAR": ("5408910404732595664", "🕐"),
    "STATS": ("", "📊"),
    "TRENDING_UP": ("4904832912362309275", "🔝"),
    "SERVER": ("5408896647952348680", "📟"),
    "DATABASE": ("5409380072291316349", "📦"),
    "PING": ("5121007227779416740", "📶"),
    "TERMINAL": ("5408995930416362034", "⌨"),
    "GLOBE": ("4906943755644306322", "🌐"),
    "FOLDER": ("5409111052719767901", "📁"),
    "RULES": ("5408905620139028881", "📝"),
    "IMAGE": ("5409143496902716934", "🖼️"),
    "MUTE": ("5406742103378115459", "🔇"),
    "PIN": ("5409228133528252069", "📌"),
    "SLIDERS": ("5408910121264756249", "⚙️"),
    "LIST": ("5408905620139028881", "📝"),
    "REPEAT": ("5408891085969700325", "🔄"),
    "QUEUE": ("5409380072291316349", "📦"),
    "SPEED": ("5085022089103016925", "⚡️"),
    "STOP": ("5134537521518085000", "⏹"),
    "PLAY": ("", "▶️"),
    "PAUSE": ("", "⏸️"),
}

_SMALL_CAPS_MAP = str.maketrans(
    "abcdefghijklmnopqrstuvwxyz",
    "ᴀʙᴄᴅᴇꜰɢʜɪᴊᴋʟᴍɴᴏᴘǫʀsᴛᴜᴠᴡxʏᴢ",
)


PACK_BY_FALLBACK: Dict[str, str] = {}
PACK_STATS: Dict[str, int] = {}

_MODE: str = "auto"
_AUTO_DISABLED: bool = False
_STYLE_DISABLED: bool = False
_RICH_MODE: str = "auto"
_RICH_DISABLED: bool = False


def configure_emoji_mode(mode: str) -> None:
    global _MODE, _AUTO_DISABLED, _STYLE_DISABLED
    _MODE = mode if mode in {"auto", "on", "off"} else "auto"
    _AUTO_DISABLED = False
    _STYLE_DISABLED = False


def configure_rich_mode(mode: str) -> None:
    global _RICH_MODE, _RICH_DISABLED
    _RICH_MODE = mode if mode in {"auto", "on", "off"} else "auto"
    _RICH_DISABLED = False


def disable_rich_messages_runtime(reason: str = "") -> None:
    global _RICH_DISABLED
    if _RICH_MODE == "auto" and not _RICH_DISABLED:
        _RICH_DISABLED = True
        logger.warning("Rich messages auto-disabled (fallback to HTML): %s", reason or "rejected")


def rich_messages_active() -> bool:
    if _RICH_MODE == "off":
        return False
    if _RICH_MODE == "auto" and _RICH_DISABLED:
        return False
    return True


def disable_custom_emojis_runtime(reason: str = "") -> None:
    global _AUTO_DISABLED
    if _MODE == "auto" and not _AUTO_DISABLED:
        _AUTO_DISABLED = True
        logger.warning("Custom emojis auto-disabled (fallback to Unicode): %s", reason or "rejected")


def disable_button_styles_runtime(reason: str = "") -> None:
    global _STYLE_DISABLED
    if not _STYLE_DISABLED:
        _STYLE_DISABLED = True
        logger.warning("Button styles auto-disabled (fallback to default): %s", reason or "rejected")


def button_styles_active() -> bool:
    return not _STYLE_DISABLED


def custom_emojis_active() -> bool:
    if _MODE == "off":
        return False
    if _MODE == "auto" and _AUTO_DISABLED:
        return False
    return True


def pe(key: str, fallback_override: Optional[str] = None) -> str:
    entry = VERIFIED_EMOJIS.get(key.upper())
    if entry:
        cid, fallback = entry
        fb = fallback_override or fallback
        if custom_emojis_active() and cid:
            return f'<tg-emoji emoji-id="{cid}">{html.escape(fb)}</tg-emoji>'
        return fb
    return fallback_override or "✨"


def emoji_id(key: str) -> Optional[str]:
    if not custom_emojis_active():
        return None
    entry = VERIFIED_EMOJIS.get(key.upper())
    return entry[0] if (entry and entry[0]) else None


def esc(text: object) -> str:

    return html.escape(str(text), quote=True)


def small_caps(text: str) -> str:
    return text.lower().translate(_SMALL_CAPS_MAP)


def button(
    text: str,
    *,
    callback_data: Optional[str] = None,
    url: Optional[str] = None,
    icon: Optional[str] = None,
    style: Optional[str] = None,
) -> dict:

    payload: dict = {"text": text}
    if callback_data is not None:
        payload["callback_data"] = callback_data
    elif url is not None:
        payload["url"] = url
    if icon:
        cid = emoji_id(icon)
        if cid:
            payload["icon_custom_emoji_id"] = cid
    if style in {"primary", "success", "danger"} and button_styles_active():
        payload["style"] = style
    return payload


def rich_btn(
    text: str,
    *,
    callback_data: Optional[str] = None,
    url: Optional[str] = None,
    icon: Optional[str] = None,
    style: Optional[str] = None,
) -> str:

    attrs: List[str] = []
    if callback_data is not None:
        attrs.append('type="callback_data"')
        attrs.append(f'data="{esc(callback_data)}"')
    elif url is not None:
        attrs.append('type="url"')
        attrs.append(f'url="{esc(url)}"')
    else:
        return esc(text)
    if style in {"primary", "success", "danger", "link"} and button_styles_active():
        attrs.append(f'style="{style}"')
    prefix = f"{pe(icon)} " if icon else ""
    return f'<tg-button {" ".join(attrs)}>{prefix}{esc(text)}</tg-button>'


def rich_to_plain_html(rich_html: str) -> str:

    import re

    out = re.sub(r"<tg-button\b[^>]*>.*?</tg-button>", "", rich_html, flags=re.DOTALL | re.IGNORECASE)
    out = re.sub(r"<details(?:\s+[^>]*)?>\s*<summary[^>]*>(.*?)</summary>(.*?)</details>", r"<blockquote expandable><b>\1</b>\n\2</blockquote>", out, flags=re.DOTALL | re.IGNORECASE)
    out = re.sub(r"<h[1-6][^>]*>(.*?)</h[1-6]>", r"<b>\1</b>\n", out, flags=re.DOTALL | re.IGNORECASE)
    out = re.sub(r"<hr\s*/?>", "\n", out, flags=re.IGNORECASE)
    out = re.sub(r"<p[^>]*>\s*</p>", "", out, flags=re.IGNORECASE)
    out = re.sub(r"</p>\s*", "\n", out, flags=re.IGNORECASE)
    out = re.sub(r"<p[^>]*>", "", out, flags=re.IGNORECASE)
    out = re.sub(r"<li>\s*", "▸ ", out, flags=re.IGNORECASE)
    out = re.sub(r"</li>", "\n", out, flags=re.IGNORECASE)
    out = re.sub(r"</?(?:ul|ol|aside|table|thead|tbody|tr|th|td|summary|details|cite|mark|tg-time|tg-button|tg-button-row)[^>]*>", "", out, flags=re.IGNORECASE)
    out = re.sub(r"<br\s*/?>", "\n", out, flags=re.IGNORECASE)
    out = re.sub(r"\n{3,}", "\n\n", out)
    return out.strip()


def strip_premium_markup_text(text: str) -> str:

    import re

    return re.sub(r'<tg-emoji\s+emoji-id="[^"]+">(.*?)</tg-emoji>', r"\1", text, flags=re.DOTALL)


def strip_premium_reply_markup(reply_markup: Optional[dict]) -> Optional[dict]:

    if not isinstance(reply_markup, dict):
        return reply_markup
    out = dict(reply_markup)
    if "inline_keyboard" in out and isinstance(out["inline_keyboard"], list):
        new_rows: List[List[dict]] = []
        for row in out["inline_keyboard"]:
            new_row = []
            for btn in row:
                if isinstance(btn, dict):
                    clean = {k: v for k, v in btn.items() if k not in {"icon_custom_emoji_id", "style"}}
                    new_row.append(clean)
            new_rows.append(new_row)
        out["inline_keyboard"] = new_rows
    return out


async def sync_sticker_packs(api: object, pack_names: Iterable[str]) -> Dict[str, int]:

    PACK_STATS.clear()
    for name in pack_names:
        name = name.strip()
        if not name:
            continue
        try:
            ss = await api.get_sticker_set(name)
        except Exception as exc:
            logger.debug("Emoji pack sync skipped for %s: %s", name, exc)
            continue
        stickers = (ss or {}).get("stickers") or []
        count = 0
        for st in stickers:
            cid = st.get("custom_emoji_id")
            em = st.get("emoji")
            if cid and em and em not in PACK_BY_FALLBACK:
                PACK_BY_FALLBACK[em] = str(cid)
                count += 1
        PACK_STATS[name] = len(stickers)
        logger.info("Synced emoji pack %s: %d items (%d new fallback aliases)", name, len(stickers), count)
    return dict(PACK_STATS)
