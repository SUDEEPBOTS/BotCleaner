"""Premium Telegram Custom Emoji registry & HTML formatting helpers.

Uses verified custom emoji IDs from the owner's packs:
- https://t.me/addemoji/Musiciconis
- https://t.me/addemoji/StatusPackNew
- https://t.me/addemoji/SoLo_HaMiD
- https://t.me/addemoji/AIActions (optional dynamic sync)

Degrades gracefully to standard Unicode emojis if custom emojis are disabled
or rejected by Telegram (e.g. non-Premium bot owner account).
"""

from __future__ import annotations

import html
import logging
from typing import Dict, Iterable, List, Optional, Tuple

logger = logging.getLogger(__name__)

BLANK_BTN_TEXT = "\u2060"

# Verified IDs synced verbatim from Musiciconis / StatusPackNew / SoLo_HaMiD packs.
VERIFIED_EMOJIS: Dict[str, Tuple[str, str]] = {
    "BOT": ("6066465456754009142", "🤖"),
    "USER": ("6068943987891250263", "👤"),
    "USERS_GROUP": ("6069153556525490415", "👥"),
    "CHAT_BUBBLE": ("6068955730331836389", "💬"),
    "SEND_PAPERPLANE": ("6066781111080461731", "✈️"),
    "BELL_NOTIFY": ("6066892797410026603", "🔔"),
    "MEGAPHONE": ("6066739479962462015", "📣"),
    "BROADCAST_LIVE": ("6066731577222636252", "📡"),
    "HELP_SUPPORT": ("6066518181772534867", "❓"),
    "INFO": ("6066810230958727559", "ℹ️"),
    "WARNING": ("6068917728461202134", "⚠️"),
    "BAN_BLOCK": ("6066496702641087303", "🚫"),
    "CLOSE": ("6066466053754463286", "❌"),
    "CHECK": ("6066820255412396225", "✔️"),
    "CHECK_CIRCLE": ("6066426591594946706", "✅"),
    "VERIFIED": ("6068908631720468739", "✅"),
    "PLUS": ("6069080524901589066", "➕"),
    "MINUS": ("6069098147152407481", "➖"),
    "REFRESH": ("6066643856810582424", "🔄"),
    "SEARCH": ("6066390569704240313", "🔎"),
    "SETTINGS": ("6066744943160861801", "⚙️"),
    "HOME": ("6066493627444502468", "🏠"),
    "MENU": ("6068858329063498934", "☰"),
    "GRID": ("6068839418322493676", "🔢"),
    "BACK_ARROW": ("6066659211318667082", "⬅️"),
    "FORWARD_ARROW": ("6066487970972574543", "➡️"),
    "LEFT_CHEVRON": ("6068982135790773184", "◀️"),
    "RIGHT_CHEVRON": ("6066847584289300037", "▶️"),
    "REPLY_UNDO": ("6066773689376974660", "↩️"),
    "LINK": ("6068787500757818784", "🔗"),
    "COPY": ("6066511434378911635", "📋"),
    "EDIT_PENCIL": ("6066788180596629769", "✏️"),
    "TRASH": ("6066593365175051883", "🗑️"),
    "POWER": ("6069089677476898273", "⏻"),
    "LOGOUT_EXIT": ("6066453804507734747", "🚪"),
    "CROWN": ("6066440932490748910", "👑"),
    "TROPHY": ("6069099929563833379", "🏆"),
    "STAR": ("6068887487596470694", "⭐"),
    "SPARKLES": ("6066656509784237873", "✨"),
    "DIAMOND": ("6066369953861217466", "💎"),
    "FIRE": ("6066570580373544527", "🔥"),
    "BOLT": ("6069025987406864231", "⚡"),
    "LOCK": ("6066820006304293400", "🔒"),
    "UNLOCK": ("6066356987354948403", "🔓"),
    "SHIELD": ("6069034461377341161", "🛡️"),
    "SHIELD_CHECK": ("6066539682378818005", "🛡️"),
    "KEY": ("6066687386304128094", "🔑"),
    "CLOCK": ("6066884624087262867", "🕒"),
    "TIMER": ("6068633259892285750", "⏱️"),
    "CALENDAR": ("6066622115686129339", "📅"),
    "STATS": ("6068970977465738321", "📊"),
    "TRENDING_UP": ("6068972704042591222", "📈"),
    "SERVER": ("6066457717222940664", "🖥️"),
    "DATABASE": ("6066620191540781859", "💾"),
    "PING": ("6066539334486466977", "📶"),
    "TERMINAL": ("6066621647534695715", "💻"),
    "GLOBE": ("6068829578552421812", "🌐"),
    "FOLDER": ("6066763802362259241", "📁"),
    "RULES": ("6066514191747915995", "📄"),
    "IMAGE": ("6066907950054647168", "🖼️"),
    "MUTE": ("6066695134425131213", "🔇"),
    "PIN": ("6066810230958727559", "📌"),
    "SLIDERS": ("6068611501587964858", "🎚️"),
    "LIST": ("6066733492778049530", "📋"),
    "REPEAT": ("6066811193031402055", "🔁"),
    "QUEUE": ("6066733492778049530", "📋"),
    "SPEED": ("6066451463750558746", "⏭️"),
    "STOP": ("6066654031588107383", "⏹️"),
    "PLAY": ("6066663132623807248", "▶️"),
    "PAUSE": ("6066418362437608659", "⏸️"),
}

_SMALL_CAPS_MAP = str.maketrans(
    "abcdefghijklmnopqrstuvwxyz",
    "ᴀʙᴄᴅᴇꜰɢʜɪᴊᴋʟᴍɴᴏᴘǫʀsᴛᴜᴠᴡxʏᴢ",
)

# Extra emoji aliases discovered dynamically from synced sticker packs (fallback char -> custom_id)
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
    """Render <tg-emoji emoji-id="...">fallback</tg-emoji> when active, else Unicode fallback."""
    entry = VERIFIED_EMOJIS.get(key.upper())
    if not entry:
        fb = fallback_override or "✨"
        if custom_emojis_active() and fb in PACK_BY_FALLBACK:
            return f'<tg-emoji emoji-id="{PACK_BY_FALLBACK[fb]}">{html.escape(fb)}</tg-emoji>'
        return fb
    cid, fallback = entry
    fb = fallback_override or fallback
    if custom_emojis_active() and cid:
        return f'<tg-emoji emoji-id="{cid}">{html.escape(fb)}</tg-emoji>'
    return fb


def emoji_id(key: str) -> Optional[str]:
    """Return custom emoji ID for Bot API icon_custom_emoji_id button fields."""
    if not custom_emojis_active():
        return None
    entry = VERIFIED_EMOJIS.get(key.upper())
    return entry[0] if entry else None


def esc(text: object) -> str:
    """HTML-escape untrusted Telegram text."""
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
    """Build a Bot API InlineKeyboardButton with optional style & custom emoji icon.

    `style` supports Telegram Bot API values: "primary" (blue), "success" (green), "danger" (red).
    """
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
    """Render a native Bot API 10.1+ <tg-button> element inside a Rich Message.

    Supports green (`success`), red (`danger`), blue (`primary`), and custom emoji inside the button.
    """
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
    """Convert Rich Message HTML (`<details>`, `<h3>`, `<p>`, `<tg-button>`) to safe standard Bot API HTML."""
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
    """Strip <tg-emoji emoji-id="...">X</tg-emoji> tags back to X for safe retry."""
    import re

    return re.sub(r'<tg-emoji\s+emoji-id="[^"]+">(.*?)</tg-emoji>', r"\1", text, flags=re.DOTALL)


def strip_premium_reply_markup(reply_markup: Optional[dict]) -> Optional[dict]:
    """Return a copy of reply_markup without icon_custom_emoji_id/style fields."""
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
    """Optionally sync live custom emoji IDs from Telegram sticker/emoji packs."""
    PACK_STATS.clear()
    for name in pack_names:
        name = name.strip()
        if not name:
            continue
        try:
            ss = await api.get_sticker_set(name)  # type: ignore[attr-defined]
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
