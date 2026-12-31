<div align="center">

# BotCleaner

**Production-grade Telegram Bot Message Cleaner powered by native Bot-to-Bot Communication, Bot API 10.1+ Rich Messages, 12 cleaning modes, Link/Spam-Link &amp; Bio guards, and full GC Admin/Staff tooling.**

[![Python](https://img.shields.io/badge/Python-3.12-3776AB?style=flat-square&logo=python&logoColor=white)](https://www.python.org/)
[![Bot API](https://img.shields.io/badge/Telegram-Bot_API_10.1+-26A5E4?style=flat-square&logo=telegram&logoColor=white)](https://core.telegram.org/bots/api)
[![Rich Messages](https://img.shields.io/badge/UI-Rich_Messages_%2B_Custom_Emoji-22c55e?style=flat-square)](https://github.com/SUDEEPBOTS/BotCleaner)
[![MTProto](https://img.shields.io/badge/Bio_Scanner-Kurigram_Optional-8b5cf6?style=flat-square)](https://github.com/SUDEEPBOTS/BotCleaner)
[![SQLite](https://img.shields.io/badge/Database-SQLite_WAL-003B57?style=flat-square&logo=sqlite&logoColor=white)](https://www.sqlite.org/)
[![CI](https://img.shields.io/github/actions/workflow/status/SUDEEPBOTS/BotCleaner/ci.yml?branch=main&style=flat-square&label=CI)](https://github.com/SUDEEPBOTS/BotCleaner/actions)
[![Docker](https://img.shields.io/badge/Docker-Ready-2496ED?style=flat-square&logo=docker&logoColor=white)](Dockerfile)
[![Render](https://img.shields.io/badge/Render-24%2F7_Keep--Alive-46E3B7?style=flat-square&logo=render&logoColor=black)](render.yaml)
[![License](https://img.shields.io/badge/License-MIT-eab308?style=flat-square)](LICENSE)

Built &amp; maintained by **[SUDEEP MANDAL (@SUDEEPBOTS)](https://github.com/SUDEEPBOTS)**

</div>

---

## Highlights

- **Native Bot-to-Bot Communication:** Direct async `httpx` client against the latest Telegram Bot API (zero wrapper lag) to see and clean messages from *other bots* in groups/supergroups, with hard anti-loop guards and anonymous-admin (`@GroupAnonymousBot`) protection.
- **Bot API 10.1+ Rich Messages:** Native `sendRichMessage` and `editMessageText(rich_message=...)` with collapsible `<details>` sections, styled `<tg-button>` actions (`success` / `danger` / `primary`), and verified custom emoji packs (`Musiciconis`, `StatusPackNew`, `SoLo_HaMiD`, `AIActions`) with automatic HTML/Unicode fallback.
- **12 Cleaning Modes:** `off`, `standard`, `instant`, `commands`, `inline`, `strict`, `whitelist_only`, `blacklist_only`, `silent_media`, `night` (timezone-aware window), `raid` (single-bot + multi-bot burst detection), and `dry_run`.
- **100-ID Batch Deletion:** Persistent SQLite WAL queue via `deleteMessages` with restart recovery, Telegram 48h age guard, fair per-chat scheduling, and transient `429`/`5xx` deferral.
- **Link, Bot Spam-Link & Bio Guards:** ReDoS-safe linear-time scanner catching standard URLs, hidden `text_link` entities, inline button URLs, obfuscated links (`t . me / +xyz`, `[.]`, full-width dots), invites (`t.me/+`, `tg://join`), shorteners, and `?start=` referral spam — plus TTL-cached Bio scanning (optional **Kurigram MTProto** for full group coverage or Bot API fallback).
- **GC Admin & DM-First Staff Suite:** Group moderation (`/mute`, `/unmute`, `/ban`, `/unban`, `/kick`, `/warns`, `/resetwarns`, `/del`, `/reload`) with granular admin-right checks, DM deep-link `/help` (`?start=help|overview|admin|modes|guards|b2b|setup|staff`), maintenance mode, rate-limited broadcasting, audit log, and zero-dependency `/health` & `/metrics`.

---

## Required `@BotFather` Setup

1. Create a bot with **@BotFather** and copy your `BOT_TOKEN`.
2. Enable **Bot-to-Bot Communication Mode** in `@BotFather`.
3. Turn **Group Privacy Mode → OFF** (or add the bot as an Admin in every group).
4. Grant **Delete Messages** (and **Ban Users** if using `mute`/`ban`/`kick` actions).
5. Run `/diag` inside your group to verify live rights & bot-message visibility.

---

## Quick Start

```bash
cp .env.example .env
# Fill in BOT_TOKEN and OWNER_IDS (optional: API_ID & API_HASH for Kurigram bio scanning)

pip install -r requirements.txt

# Run unit & integration tests (48/48)
python3 -m unittest discover -s tests -v

# Start the bot
python3 -m botcleaner
```

> **Optional full bio scanning:** Uncomment `kurigram` and `tgcrypto` in `requirements.txt` and set `API_ID` + `API_HASH` in `.env` so `BioFetcher` reads full member bios over MTProto (`users.GetFullUser`). Without them, it falls back cleanly to Bot API `getChat(user_id).bio`.

---

## Render (24×7 Keep-Alive)

`server.py` reuses `HealthServer` to answer both **`GET`** and **`HEAD`** on `/`, `/health`, `/healthz`, `/ping`, and `/metrics` (`200 OK` when ready/healthy, `503 Service Unavailable` if `BOT_TOKEN` is missing or the scheduler stops, empty body on `HEAD`, JSON on `GET`) and runs `botcleaner` in the same process.

1. Connect **`https://github.com/SUDEEPBOTS/BotCleaner`** in Render (**Blueprint** auto-detects [`render.yaml`](render.yaml)).
2. Set `BOT_TOKEN` and `OWNER_IDS` (optional: `STAFF_IDS`, `LOG_CHAT_ID`, `API_ID`, `API_HASH`).
3. Start Command: **`python server.py`** · Health Check Path: **`/health`**.
4. Add a free `GET` / `HEAD` uptime ping (every 5–10 min) to `https://<your-service>.onrender.com/health` to prevent idle spin-down *(note: Render Free includes **750 instance-hours/month**)*.

> **Note:** On Render Free tier, local disk is ephemeral across redeploys (Persistent Disks require a paid Render plan). Use a Railway volume or Docker named volume (`botcleaner_data`) at `/app/data` for long-term SQLite history.

---

## Docker / Railway Deployment (Singapore Recommended)

1. Deploy from **`https://github.com/SUDEEPBOTS/BotCleaner`** (`railway.toml` and `Dockerfile` are preconfigured).
2. Select **Singapore (`asia-southeast1`)** for low Telegram DC5 latency.
3. Attach a persistent volume at **`/app/data`** so SQLite settings, whitelists, and stats survive redeploys.
4. Set environment variables (`BOT_TOKEN`, `OWNER_IDS`, optional `STAFF_IDS`, `LOG_CHAT_ID`, `API_ID`, `API_HASH`).

```bash
docker compose up -d --build
```

Health & metrics: `GET` / `HEAD` `/health` and `/metrics`.

---

## Commands Overview

| Scope | Commands |
|---|---|
| **Public / DM** | `/start` *(deep-links: `help`, `overview`, `admin`, `modes`, `guards`, `b2b`, `setup`, `staff`)* · `/help` · `/ping` |
| **Cleaner** | `/settings` (`/panel`) · `/modes` · `/mode` · `/timer` · `/cmdtimer` · `/cleanbots` (`/purge`) · `/stats` · `/diag` |
| **Lists & Rules** | `/wl` · `/bl` · `/cmdwl` · `/setlog` · `/clearlog` · `/night` · `/raid` |
| **Link & Bio Guards** | `/guards` · `/link` · `/linkaction` · `/linkwl` · `/bio` · `/bioaction` · `/biowl` · `/biokw` · `/warnlimit` |
| **GC Admin** | `/mute [dur]` · `/unmute` · `/ban [reason]` · `/unban` · `/kick` · `/warns` · `/resetwarns` · `/del` · `/reload` |
| **Staff / Owner (DM)** | `/staff` · `/gstats` · `/maintenance` · `/notice` · `/broadcast` · `/announce` · `/gban` · `/gunban` · `/chatinfo` · `/audit` · `/staffadd` · `/staffrm` · `/stafflist` |

---

## Custom Plugins (Auto-Loaded)

Drop any `.py` file inside **`botcleaner/plugins/`** (or set `CUSTOM_PLUGINS_DIR` in `.env`) and it loads automatically on startup — no edits to `__main__.py` or `router.py` required. See [`botcleaner/plugins/_example_plugin.py.example`](botcleaner/plugins/_example_plugin.py.example).

```python
from botcleaner.core.plugin_loader import PluginRegistry

def setup(registry: PluginRegistry) -> None:
    @registry.command("hello", description="Custom command")
    async def hello_cmd(ctx):
        await ctx.reply("Hello from custom plugin!")
```

Use `/plugins` (staff) to inspect loaded plugins and any isolated load errors.

---

## Architecture Overview

| Path | Responsibility |
|---|---|
| `server.py` | Render 24×7 entrypoint with `GET`/`HEAD` keep-alive HTTP server + bot runner |
| `render.yaml` | One-click Render Web Service Blueprint (`healthCheckPath: /health`) |
| `botcleaner/config/` | Strict ASCII-safe environment config parsing & validation |
| `botcleaner/core/api.py` | Direct async Bot API client (`sendRichMessage`, `deleteMessages` 100-batch, `429` retry, token redaction, emoji/style fallback) |
| `botcleaner/core/bio.py` | Dual-backend `BioFetcher` (optional Kurigram MTProto + Bot API) with TTL cache, negative caching, and inflight coalescing |
| `botcleaner/core/cleaner.py` | Unified wakeable batch-deletion scheduler with 48h cap, fair per-chat chunking, and transient retry deferral |
| `botcleaner/core/db.py` | SQLite WAL persistence, additive migrations, queues, tracked messages, filter lists, warns, atomic maintenance, and audit log |
| `botcleaner/core/filters.py` | ReDoS-safe link, invite, shortener, hidden `text_link`, inline button URL, obfuscation, and bio detector |
| `botcleaner/core/modes.py` | 12-mode rule engine, anonymous-admin/system exemptions, night window wraparound, and single/multi-bot raid tracker |
| `botcleaner/core/plugin_loader.py` | Recursive auto-discovering plugin registry (`@registry.command`, `@registry.callback`, `@registry.message_hook`) |
| `botcleaner/core/router.py` | Core update router, granular RBAC, link/bio enforcement, GC admin moderation, plugin dispatch, and safe broadcaster |
| `botcleaner/plugins/` | Auto-loaded plugins: `tools/`, `cleaner/`, `guards/`, `admins/`, `staff/`, plus `_example_plugin.py.example` |
| `botcleaner/utils/emoji.py` | Verified custom emoji registry (`Musiciconis`, `StatusPackNew`, `SoLo_HaMiD`, `AIActions`), `<tg-button>`, and `rich_to_plain_html` |
| `botcleaner/utils/permissions.py` | TTL-cached admin & bot-rights checker with bounded LRU eviction |
| `botcleaner/utils/ui.py` | Mature, minimal Rich Message cards with collapsible `<details>` blocks and HTML fallback |
| `botcleaner/web/health.py` | Zero-dependency asyncio `/health` & `/metrics` HTTP server (`GET` & `HEAD`) |
| `botcleaner/__main__.py` | Entrypoint: secret-safe logging, early `$PORT` bind, auto-plugin loading, concurrent polling, and graceful shutdown |

---

## Author & License

- **Contributing:** See [CONTRIBUTING.md](CONTRIBUTING.md) · **Security:** [SECURITY.md](SECURITY.md) · **Changelog:** [CHANGELOG.md](CHANGELOG.md)
- **Author & Maintainer:** **SUDEEP MANDAL ([@SUDEEPBOTS](https://github.com/SUDEEPBOTS))**
- **Repository:** [SUDEEPBOTS/BotCleaner](https://github.com/SUDEEPBOTS/BotCleaner)
- **License:** [MIT License](LICENSE) — Copyright © 2026 SUDEEP MANDAL (`@SUDEEPBOTS`)
