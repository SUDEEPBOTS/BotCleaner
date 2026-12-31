# Changelog

All notable changes to **BotCleaner** are documented in this file.

## [1.0.0] - 2026-12-31

### Added
- Native Telegram **Bot-to-Bot Communication** cleaner via direct async `httpx` client (`botcleaner/api.py`).
- **Bot API 10.1+ Rich Messages** (`sendRichMessage` / `editMessageText(rich_message=...)`) with collapsible `<details>` sections, colored `<tg-button>` actions (`success` / `danger` / `primary`), and verified custom emoji packs (`Musiciconis`, `StatusPackNew`, `SoLo_HaMiD`, `AIActions`) with graceful HTML/Unicode fallback.
- **12 Cleaning Modes:** `off`, `standard`, `instant`, `commands`, `inline`, `strict`, `whitelist_only`, `blacklist_only`, `silent_media`, `night`, `raid`, and `dry_run`.
- **100-ID Batch Deletion** scheduler backed by persistent SQLite WAL queue (`botcleaner/cleaner.py`, `botcleaner/db.py`).
- **Link, Bot Spam-Link & Bio Guards** (`botcleaner/filters.py`, `botcleaner/bio.py`) with ReDoS-safe linear matching, hidden `text_link` and inline button URL inspection, obfuscation normalization, warning escalation, and optional **Kurigram MTProto** bio scanning.
- **GC Admin & DM-First Staff Suite:** `/mute`, `/unmute`, `/ban`, `/unban`, `/kick`, `/warns`, `/resetwarns`, `/del`, `/reload`, `/panel`, DM deep-link `/help`, maintenance mode, rate-limited broadcasting, audit log, and granular admin-right checks.
- **Render 24×7 Keep-Alive Server (`server.py`):** Supports both `GET` and `HEAD` on `/`, `/health`, `/healthz`, `/ping`, and `/metrics`, plus `render.yaml` Blueprint.
- **GitHub CI & Community Files:** Actions workflow, Dependabot, PR/Issue templates, `SECURITY.md`, `CONTRIBUTING.md`, and MIT `LICENSE`.
