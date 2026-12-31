"""Link, bot spam-link, and user bio content detectors."""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Iterable, List, Optional, Set
from urllib.parse import urlparse

# Strip zero-width evasion chars before scanning
_ZERO_WIDTH_RE = re.compile(r"[\u200b\u200c\u200d\u2060\ufeff]")
_OBFUSCATED_SEP_RE = re.compile(r"\s*\[\s*\.\s*\]\s*|\s*\(\s*\.\s*\)\s*|\s*\{\s*\.\s*\}\s*")
_SPACED_TG_RE = re.compile(r"\bt\s*\.\s*m\s*e\s*/\s*", re.IGNORECASE)
_HXXP_RE = re.compile(r"\bhxxps?://", re.IGNORECASE)

_URL_RE = re.compile(
    r"(?i)(?:https?://|tg://|www\.)[^\s<>\"']+"
    r"|(?<![@\w])(?:t\.me|telegram\.me|telegram\.dog|chat\.whatsapp\.com|discord\.gg|discord\.com/invite)/[^\s<>\"']*"
    r"|(?<![@\w/])(?:[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\.)+(?:com|net|org|io|co|me|xyz|site|top|club|vip|click|link|info|biz|gg|ly|shop|app|live|online|store|pro|cc|tv|in|ru|tk|ml|ga|cf|gq)(?:/[^\s<>\"']*)?(?=$|[\s,.;:!?)\]])"
)
_INVITE_RE = re.compile(r"(?i)(?:t\.me|telegram\.me|telegram\.dog)/(?:\+|joinchat/)[A-Za-z0-9_-]+")
_MENTION_RE = re.compile(r"(?<!\w)@[A-Za-z][A-Za-z0-9_]{3,31}")

SHORTENER_DOMAINS: Set[str] = {
    "bit.ly", "tinyurl.com", "t.co", "cutt.ly", "is.gd", "rb.gy", "shorturl.at",
    "goo.gl", "ow.ly", "tiny.cc", "buff.ly", "rebrand.ly", "linktr.ee", "s.id",
    "adf.ly", "ouo.io", "shrinkme.io", "exe.io", "bc.vc", "clk.sh", "za.gl",
}

SPAM_PATTERNS: Set[str] = {
    "free crypto", "airdrop", "claim now", "double your", "guaranteed profit",
    "earn daily", "join fast", "18+", "onlyfans", "betting", "casino",
    "free nitro", "free telegram premium", "mod apk", "cracked",
}


@dataclass(frozen=True)
class DetectionHit:
    kind: str  # "link" | "invite" | "shortener" | "spam_link" | "mention" | "bio_link" | "bio_invite" | "bio_keyword"
    match: str
    domain: str = ""


def _normalize_text(text: str) -> str:
    t = _ZERO_WIDTH_RE.sub("", text or "")
    t = _OBFUSCATED_SEP_RE.sub(".", t)
    t = _SPACED_TG_RE.sub("t.me/", t)
    t = _HXXP_RE.sub("https://", t)
    return t


def _extract_domain(url_str: str) -> str:
    u = url_str.strip().rstrip(".,;:!?)")
    if not u.startswith(("http://", "https://", "tg://")):
        u = "https://" + u
    try:
        host = (urlparse(u).hostname or "").lower()
    except ValueError:
        return ""
    if host.startswith("www."):
        host = host[4:]
    return host


def _domain_allowed(domain: str, allowed_domains: Set[str]) -> bool:
    if not domain or not allowed_domains:
        return False
    return any(domain == d or domain.endswith("." + d) for d in allowed_domains)


def extract_urls_from_message(message: dict) -> List[str]:
    urls: List[str] = []
    for text_key, ent_key in (("text", "entities"), ("caption", "caption_entities")):
        raw = message.get(text_key) or ""
        norm = _normalize_text(raw)
        for m in _URL_RE.findall(norm):
            urls.append(m)
        ents = message.get(ent_key) or []
        if isinstance(ents, list):
            for ent in ents:
                if not isinstance(ent, dict):
                    continue
                etype = ent.get("type")
                if etype == "text_link" and ent.get("url"):
                    urls.append(str(ent["url"]))
                elif etype == "url":
                    off = int(ent.get("offset") or 0)
                    ln = int(ent.get("length") or 0)
                    # Entity offsets are UTF-16 code units; safe slice with fallback
                    seg = raw.encode("utf-16-le")[off * 2 : (off + ln) * 2].decode("utf-16-le", errors="ignore")
                    if seg:
                        urls.append(_normalize_text(seg))
    # Also inspect inline keyboard button URLs sent by spam bots!
    markup = message.get("reply_markup")
    if isinstance(markup, dict):
        for row in markup.get("inline_keyboard") or []:
            if isinstance(row, list):
                for btn in row:
                    if isinstance(btn, dict) and btn.get("url"):
                        urls.append(str(btn["url"]))
    return list(dict.fromkeys(urls))


def scan_message_links(
    message: dict,
    *,
    allowed_domains: Iterable[str] = (),
    block_invites: bool = True,
    block_shorteners: bool = True,
    block_mentions: bool = False,
    self_username: str = "",
) -> Optional[DetectionHit]:
    allow = {d.lower().lstrip(".").removeprefix("www.") for d in allowed_domains if d.strip()}
    combined_raw = " ".join(filter(None, [message.get("text") or "", message.get("caption") or ""]))
    norm_text = _normalize_text(combined_raw)
    urls = extract_urls_from_message(message)

    for u in urls:
        dom = _extract_domain(u)
        if _domain_allowed(dom, allow):
            continue
        if block_invites and _INVITE_RE.search(u):
            return DetectionHit("invite", u[:120], dom)
        if block_shorteners and dom in SHORTENER_DOMAINS:
            return DetectionHit("shortener", u[:120], dom)
        low_u = u.lower()
        if ("t.me/" in low_u and "?start=" in low_u) or any(p in norm_text.lower() for p in SPAM_PATTERNS):
            return DetectionHit("spam_link", u[:120], dom)
        return DetectionHit("link", u[:120], dom)

    if block_mentions:
        self_u = self_username.lower().lstrip("@")
        for m in _MENTION_RE.findall(norm_text):
            if self_u and m[1:].lower() == self_u:
                continue
            return DetectionHit("mention", m, "")
    return None


def scan_bio(
    bio: str,
    *,
    allowed_domains: Iterable[str] = (),
    banned_keywords: Iterable[str] = (),
    check_invites: bool = True,
    block_mentions: bool = True,
) -> Optional[DetectionHit]:
    if not bio or not bio.strip():
        return None
    allow = {d.lower().lstrip(".").removeprefix("www.") for d in allowed_domains if d.strip()}
    norm = _normalize_text(bio)
    low = norm.lower()

    for kw in banned_keywords:
        k = kw.strip().lower()
        if k and k in low:
            return DetectionHit("bio_keyword", k, "")

    for m in _URL_RE.findall(norm):
        dom = _extract_domain(m)
        if _domain_allowed(dom, allow):
            continue
        if check_invites and _INVITE_RE.search(m):
            return DetectionHit("bio_invite", m[:120], dom)
        return DetectionHit("bio_link", m[:120], dom)

    if block_mentions:
        for m in _MENTION_RE.findall(norm):
            return DetectionHit("bio_link", m, "")
    return None
