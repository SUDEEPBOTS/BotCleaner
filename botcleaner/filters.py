"""Link, bot spam-link, and user bio content detectors (ReDoS-safe)."""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Iterable, List, Optional, Set
from urllib.parse import parse_qs, urlparse

# Strip zero-width evasion chars and normalize full-width dots before scanning
_ZERO_WIDTH_RE = re.compile(r"[\u200b\u200c\u200d\u2060\ufeff]")
_OBFUSCATED_SEP_RE = re.compile(r"(?:\[\s*\.\s*\]|\(\s*\.\s*\)|\{\s*\.\s*\})")
_SPACED_TG_RE = re.compile(r"\bt\s*\.\s*m\s*e\s*/\s*", re.IGNORECASE)
_HXXP_RE = re.compile(r"\bhxxps?://", re.IGNORECASE)

# Linear-time bounded patterns (safe against adversarial ReDoS payloads)
_SCHEME_URL_RE = re.compile(r"(?i)(?:https?://|tg://|www\.)[^\s<>\"']{1,512}")
_KNOWN_HOST_RE = re.compile(
    r"(?i)(?<![@\w])(?:t\.me|telegram\.me|telegram\.dog|chat\.whatsapp\.com|discord\.gg|discord\.com/invite)(?:/[^\s<>\"']{0,256})?"
)
_BARE_DOMAIN_RE = re.compile(
    r"(?i)(?<![@\w])(?:[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\.){1,8}"
    r"(?:com|net|org|io|xyz|site|top|club|vip|click|link|biz|gg|ly|shop|online|store|cc|tv|ru|tk|ml|ga|cf|gq)"
    r"(?:/[^\s<>\"']{0,256})?(?=$|[\s,.;:!?)\]])"
)
_BARE_WITH_PATH_RE = re.compile(
    r"(?i)(?<![@\w])(?:[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\.){1,8}"
    r"(?:co|me|in|app|pro|live|info)/[^\s<>\"']{1,256}"
)
_INVITE_RE = re.compile(
    r"(?i)(?:(?:t\.me|telegram\.me|telegram\.dog)/(?:\+|joinchat/)[A-Za-z0-9_-]+|tg://join\?invite=[A-Za-z0-9_-]+)"
)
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
    t = _ZERO_WIDTH_RE.sub("", (text or "")[:8192])
    t = t.replace("\u3002", ".").replace("\uff0e", ".").replace("\uff61", ".")
    t = _OBFUSCATED_SEP_RE.sub(".", t)
    t = _SPACED_TG_RE.sub("t.me/", t)
    t = _HXXP_RE.sub("https://", t)
    return t


def _find_urls_linear(norm_text: str) -> List[str]:
    found: List[str] = []
    # Scan per whitespace token capped to avoid pathological backtracking
    for tok in norm_text.split():
        if len(tok) > 512:
            tok = tok[:512]
        for rx in (_SCHEME_URL_RE, _KNOWN_HOST_RE, _BARE_DOMAIN_RE, _BARE_WITH_PATH_RE):
            for m in rx.findall(tok):
                found.append(m)
    return found


def _extract_domain(url_str: str) -> str:
    u = url_str.strip().rstrip(".,;:!?)")
    low = u.lower()
    if low.startswith("tg://"):
        parsed = urlparse(u)
        qs = parse_qs(parsed.query)
        if parsed.netloc.lower() == "resolve" and qs.get("domain"):
            return "t.me"
        return "tg"
    if not low.startswith(("http://", "https://")):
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


def _is_shortener(domain: str) -> bool:
    return bool(domain) and any(domain == s or domain.endswith("." + s) for s in SHORTENER_DOMAINS)


def extract_urls_from_message(message: dict) -> List[str]:
    urls: List[str] = []
    for text_key, ent_key in (("text", "entities"), ("caption", "caption_entities")):
        raw = message.get(text_key) or ""
        norm = _normalize_text(raw)
        urls.extend(_find_urls_linear(norm))
        ents = message.get(ent_key) or []
        if isinstance(ents, list):
            encoded = raw.encode("utf-16-le")
            for ent in ents:
                if not isinstance(ent, dict):
                    continue
                etype = ent.get("type")
                if etype == "text_link" and ent.get("url"):
                    urls.append(str(ent["url"]))
                elif etype == "url":
                    try:
                        off = max(0, int(ent.get("offset") or 0))
                        ln = max(0, int(ent.get("length") or 0))
                    except (TypeError, ValueError):
                        continue
                    seg = encoded[off * 2 : (off + ln) * 2].decode("utf-16-le", errors="ignore")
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
        # Check invites BEFORE domain allowlist so allowlisting t.me doesn't bypass anti-invite
        if block_invites and _INVITE_RE.search(u):
            return DetectionHit("invite", u[:120], dom)
        if _domain_allowed(dom, allow):
            continue
        if block_shorteners and _is_shortener(dom):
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

    for m in _find_urls_linear(norm):
        dom = _extract_domain(m)
        if check_invites and _INVITE_RE.search(m):
            return DetectionHit("bio_invite", m[:120], dom)
        if _domain_allowed(dom, allow):
            continue
        return DetectionHit("bio_link", m[:120], dom)

    if block_mentions:
        for m in _MENTION_RE.findall(norm):
            return DetectionHit("bio_link", m, "")
    return None
