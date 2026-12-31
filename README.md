# BotCleaner — Production Telegram Bot Message Cleaner

A fast, lightweight (~25 MB RAM), production-ready Telegram Bot Message Cleaner built directly on the latest **Telegram Bot API** (zero wrapper lag):

- **Native Bot-to-Bot Communication** support — sees and cleans messages sent by *other bots* in groups/supergroups.
- **12 Cleaning Modes**: `off`, `standard`, `instant`, `commands`, `inline`, `strict`, `whitelist_only`, `blacklist_only`, `silent_media`, `night`, `raid`, `dry_run`.
- **100-ID Batch Deletion** via `deleteMessages` with SQLite WAL persistence across restarts and Telegram's 48-hour deletion guard.
- **Premium Custom Emojis + Styled Inline Buttons** (`icon_custom_emoji_id` + `style="primary"|"success"|"danger"`) using verified `Musiciconis`, `StatusPackNew`, `SoLo_HaMiD`, and `AIActions` packs — with automatic Unicode fallback if custom emojis are rejected.
- **Staff Panel, Maintenance Mode & Safe Broadcasting** with strict Owner/Staff RBAC, audit log, global stats, chat ban/unban, and rate-limited broadcasting.
- **Zero-dependency `/health` & `/metrics` server** for Railway/Docker uptime monitoring.

## Required `@BotFather` Setup (Bot-to-Bot Update)
Telegram allows bots to see other bots' messages when opted in:
1. Create a bot with **@BotFather** and grab your `BOT_TOKEN`.
2. Enable **Bot-to-Bot Communication Mode** for this bot in `@BotFather`.
3. Set **Group Privacy → OFF** (or add the bot as an **Admin** with **Delete Messages** in every group).
4. Run `/diag` inside your group to verify live rights & bot-message detection.

## Quick Start
```bash
cp .env.example .env
# Edit .env and set BOT_TOKEN and OWNER_IDS
pip install -r requirements.txt
python3 -m botcleaner
```

### Run Tests
```bash
python3 -m unittest discover -s tests -v
```

### Deploy with Docker / Railway
```bash
docker compose up -d --build
```
On Railway, connect this repo — `railway.toml` and `Dockerfile` automatically configure the `/health` check. Attach a persistent volume at `/app/data` so settings and stats survive redeploys.
