<div align="center">

# BotCleaner

**Production-grade Telegram Bot Message Cleaner powered by native Bot-to-Bot Communication, Bot API 10.1+ Rich Messages, 12 cleaning modes, Link/Spam-Link &amp; Bio guards, and full GC Admin/Staff tooling.**

[![Python](https://img.shields.io/badge/Python-3.12-3776AB?style=flat-square&logo=python&logoColor=white)](https://www.python.org/)
[![Bot API](https://img.shields.io/badge/Telegram-Bot_API_10.1+-26A5E4?style=flat-square&logo=telegram&logoColor=white)](https://core.telegram.org/bots/api)
[![Rich Messages](https://img.shields.io/badge/UI-Rich_Messages_%2B_Custom_Emoji-22c55e?style=flat-square)](https://github.com/SUDEEPBOTS/BotCleaner)
[![MTProto](https://img.shields.io/badge/Bio_Scanner-Kurigram_Optional-8b5cf6?style=flat-square)](https://github.com/SUDEEPBOTS/BotCleaner)
[![SQLite](https://img.shields.io/badge/Database-SQLite_WAL-003B57?style=flat-square&logo=sqlite&logoColor=white)](https://www.sqlite.org/)
[![Docker](https://img.shields.io/badge/Docker-Ready-2496ED?style=flat-square&logo=docker&logoColor=white)](Dockerfile)
[![License](https://img.shields.io/badge/License-MIT-eab308?style=flat-square)](LICENSE)

Built &amp; maintained by **[SUDEEP MANDAL (@SUDEEPBOTS)](https://github.com/SUDEEPBOTS)**

</div>

---

## Highlights

- **Native Bot-to-Bot Communication:** Direct async `httpx` client against the latest Telegram Bot API (zero wrapper lag) to see and clean messages from *other bots* in groups/supergroups, with hard anti-loop guards and anonymous-admin (`@GroupAnonymousBot`) protection.
- **Bot API 10.1+ Rich Messages:** Native `sendRichMessage` and `editMessageText(rich_message=...)` with collapsible `<details>` sections, styled `<tg-button>` actions (`success` / `danger` / `primary`), and verified custom emoji packs (`Musiciconis`, `StatusPackNew`, `SoLo_HaMiD`, `AIActions`) with automatic HTML/Unicode fallback.
- **12 Cleaning Modes:** `off`, `standard`, `instant`, `commands`, `inline`, `strict`, `whitelist_only`, `blacklist_only`, `silent_media`, `night` (timezone-aware window), `raid` (single-bot + multi-bot burst detection), and `dry_run`.
- **100-ID Batch Deletion:** Persistent SQLite WAL queue via `deleteMessages` with restart recovery, Telegram 48h age guard, fair per-chat scheduling, and transient `429`/`5xx` deferral.
- **Link, Bot Spam-Link &amp; Bio Guards:** ReDoS-safe linear-time scanner catching standard URLs, hidden `text_link` entities, inline button URLs, obfuscated links (`t . me / +xyz`, `[.]`, full-width dots), invites (`t.me/+`, `tg://join`), shorteners, and `?start=` referral spam — plus TTL-cached Bio scanning (optional **Kurigram MTProto** for full group coverage or Bot API fallback).
- **GC Admin &amp; DM-First Staff Suite:** Group moderation (`/mute`, `/unmute`, `/ban`, `/unban`, `/kick`, `/warns`, `/resetwarns`, `/del`, `/reload`, `/panel`) with granular admin-right checks, DM deep-link `/help` (`?start=help|admin|modes|guards|setup|staff`), maintenance mode, rate-limited broadcasting, audit log, and zero-dependency `/health` &amp; `/metrics`.

---

## Required `@BotFather` Setup

1. Create a bot with **@BotFather** and copy your `BOT_TOKEN`.
2. Enable **Bot-to-Bot Communication Mode** in `@BotFather`.
3. Turn **Group Privacy Mode → OFF** (or add the bot as an Admin in every group).
4. Grant **Delete Messages** (and **Ban Users** if using `mute`/`ban`/`kick` actions).
5. Run `/diag` inside your group to verify live rights &amp; bot-message visibility.

---

## Quick Start

```bash
cp .env.example .env
# Fill in BOT_TOKEN and OWNER_IDS (optional: API_ID & API_HASH for Kurigram bio scanning)

pip install -r requirements.txt

# Run unit & integration tests (43/43)
python3 -m unittest discover -s tests -v

# Start the bot
python3 -m botcleaner
```

> **Optional full bio scanning:** Uncomment `kurigram` and `tgcrypto` in `requirements.txt` and set `API_ID` + `API_HASH` in `.env` so `BioFetcher` reads full member bios over MTProto (`users.GetFullUser`). Without them, it falls back cleanly to Bot API `getChat(user_id).bio`.

---

## Docker / Railway Deployment (Singapore Recommended)

1. Deploy from **`https://github.com/SUDEEPBOTS/BotCleaner`** (`railway.toml` and `Dockerfile` are preconfigured).
2. Select **Singapore (`asia-southeast1`)** for low Telegram DC5 latency.
3. Attach a persistent volume at **`/app/data`** so SQLite settings, whitelists, and stats survive redeploys.
4. Set environment variables (`BOT_TOKEN`, `OWNER_IDS`, optional `STAFF_IDS`, `LOG_CHAT_ID`, `API_ID`, `API_HASH`).

```bash
docker compose up -d --build
```

Health &amp; metrics: `GET /health` and `GET /metrics`.

---

## Commands Overview

| Scope | Commands |
|---|---|
| **Public / DM** | `/start` *(deep-links: `help`, `admin`, `modes`, `guards`, `setup`, `staff`)* · `/help` · `/ping` |
| **Cleaner** | `/settings` (`/panel`) · `/modes` · `/mode` · `/timer` · `/cmdtimer` · `/cleanbots` (`/purge`) · `/stats` · `/diag` |
| **Lists &amp; Rules** | `/wl` · `/bl` · `/cmdwl` · `/setlog` · `/clearlog` · `/night` · `/raid` |
| **Link &amp; Bio Guards** | `/guards` · `/link` · `/linkaction` · `/linkwl` · `/bio` · `/bioaction` · `/biowl` · `/biokw` · `/warnlimit` |
| **GC Admin** | `/mute [dur]` · `/unmute` · `/ban [reason]` · `/unban` · `/kick` · `/warns` · `/resetwarns` · `/del` · `/reload` |
| **Staff / Owner (DM)** | `/staff` · `/gstats` · `/maintenance` · `/notice` · `/broadcast` · `/announce` · `/gban` · `/gunban` · `/chatinfo` · `/audit` · `/staffadd` · `/staffrm` · `/stafflist` |

---

## Architecture Overview

| Module | Responsibility |
|---|---|
| `botcleaner/config.py` | Strict ASCII-safe environment config parsing &amp; validation |
| `botcleaner/api.py` | Direct async Bot API client (`sendRichMessage`, `deleteMessages` 100-batch, `429` retry, token redaction, emoji/style fallback) |
| `botcleaner/emoji.py` | Verified custom emoji registry (`Musiciconis`, `StatusPackNew`, `SoLo_HaMiD`, `AIActions`), `<tg-button>`, and `rich_to_plain_html` |
| `botcleaner/db.py` | SQLite WAL persistence, additive migrations, queues, tracked messages, filter lists, warns, atomic maintenance, and audit log |
| `botcleaner/modes.py` | 12-mode rule engine, anonymous-admin/system exemptions, night window wraparound, and single/multi-bot raid tracker |
| `botcleaner/filters.py` | ReDoS-safe link, invite, shortener, hidden `text_link`, inline button URL, obfuscation, and bio detector |
| `botcleaner/bio.py` | Dual-backend `BioFetcher` (optional Kurigram MTProto + Bot API) with TTL cache, negative caching, and inflight coalescing |
| `botcleaner/cleaner.py` | Unified wakeable batch-deletion scheduler with 48h cap, fair per-chat chunking, and transient retry deferral |
| `botcleaner/permissions.py` | TTL-cached admin &amp; bot-rights checker with bounded LRU eviction |
| `botcleaner/ui.py` | Mature, minimal Rich Message cards with collapsible `<details>` blocks and HTML fallback |
| `botcleaner/handlers.py` | Full update router, granular RBAC, link/bio enforcement, GC admin moderation, and safe broadcaster |
| `botcleaner/health.py` | Zero-dependency asyncio `/health` &amp; `/metrics` HTTP server |
| `botcleaner/__main__.py` | Entrypoint: secret-safe logging, bounded concurrent polling with per-chat locks, and graceful shutdown |

---

## Author &amp; License

- **Author &amp; Maintainer:** **SUDEEP MANDAL ([@SUDEEPBOTS](https://github.com/SUDEEPBOTS))**
- **Repository:** [SUDEEPBOTS/BotCleaner](https://github.com/SUDEEPBOTS/BotCleaner)
- **License:** [MIT License](LICENSE) — Copyright © 2026 SUDEEP MANDAL (`@SUDEEPBOTS`)
