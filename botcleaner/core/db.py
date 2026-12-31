from __future__ import annotations

import asyncio
import datetime as dt
import os
import sqlite3
import time
from dataclasses import asdict, dataclass, field
from typing import Any, Dict, List, Optional, Tuple


@dataclass
class ChatSettings:
    chat_id: int
    mode: str = "standard"
    clean_bots: bool = True
    bot_delay: int = 30
    clean_commands: bool = True
    cmd_delay: int = 15
    clean_inline: bool = True
    clean_media_only: bool = False
    clean_edited_bots: bool = False
    keep_pinned: bool = True
    keep_reply_to_admin: bool = False
    panel_ttl: int = 90
    log_chat_id: Optional[int] = None
    night_start: int = 23
    night_end: int = 7
    night_tz_offset: int = 330
    night_mode_target: str = "strict"
    raid_enabled: bool = True
    raid_threshold: int = 6
    raid_window: int = 10
    raid_duration: int = 120
    raid_until: int = 0

    anti_link: bool = True
    link_bots_always: bool = True
    link_block_invites: bool = True
    link_block_shorteners: bool = True
    link_block_mentions: bool = False
    link_action: str = "delete"

    anti_bio_link: bool = False
    bio_action: str = "delete"
    bio_check_invites: bool = True
    bio_block_mentions: bool = True
    bio_exempt_admins: bool = True
    warn_limit: int = 3
    total_deleted: int = 0
    total_bot_seen: int = 0
    last_bot_seen_at: int = 0
    last_bot_seen_name: str = ""
    updated_at: int = field(default_factory=lambda: int(time.time()))


@dataclass
class MaintenanceState:
    enabled: bool = False
    reason: str = "Scheduled maintenance in progress. Please try again shortly."
    eta: str = ""
    pause_engine: bool = False
    notice: str = ""
    updated_by: int = 0
    updated_at: int = 0


class Database:


    def __init__(self, path: str = "data/botcleaner.db") -> None:
        self.path = path
        if path != ":memory:":
            parent = os.path.dirname(os.path.abspath(path))
            if parent:
                os.makedirs(parent, exist_ok=True)
        self._conn = sqlite3.connect(path, check_same_thread=False)
        self._conn.row_factory = sqlite3.Row
        self._lock = asyncio.Lock()
        self._track_writes = 0
        self._audit_writes = 0
        self._init_schema()

    def _init_schema(self) -> None:
        cur = self._conn.cursor()
        cur.executescript(
            """
            PRAGMA journal_mode=WAL;
            PRAGMA synchronous=NORMAL;
            PRAGMA foreign_keys=ON;
            PRAGMA busy_timeout=5000;

            CREATE TABLE IF NOT EXISTS chats (
                chat_id INTEGER PRIMARY KEY,
                chat_type TEXT NOT NULL,
                title TEXT NOT NULL DEFAULT '',
                username TEXT NOT NULL DEFAULT '',
                active INTEGER NOT NULL DEFAULT 1,
                banned INTEGER NOT NULL DEFAULT 0,
                ban_reason TEXT NOT NULL DEFAULT '',
                joined_at INTEGER NOT NULL,
                last_seen_at INTEGER NOT NULL
            );

            CREATE TABLE IF NOT EXISTS chat_settings (
                chat_id INTEGER PRIMARY KEY,
                mode TEXT NOT NULL DEFAULT 'standard',
                clean_bots INTEGER NOT NULL DEFAULT 1,
                bot_delay INTEGER NOT NULL DEFAULT 30,
                clean_commands INTEGER NOT NULL DEFAULT 1,
                cmd_delay INTEGER NOT NULL DEFAULT 15,
                clean_inline INTEGER NOT NULL DEFAULT 1,
                clean_media_only INTEGER NOT NULL DEFAULT 0,
                clean_edited_bots INTEGER NOT NULL DEFAULT 0,
                keep_pinned INTEGER NOT NULL DEFAULT 1,
                keep_reply_to_admin INTEGER NOT NULL DEFAULT 0,
                panel_ttl INTEGER NOT NULL DEFAULT 90,
                log_chat_id INTEGER,
                night_start INTEGER NOT NULL DEFAULT 23,
                night_end INTEGER NOT NULL DEFAULT 7,
                night_tz_offset INTEGER NOT NULL DEFAULT 330,
                night_mode_target TEXT NOT NULL DEFAULT 'strict',
                raid_enabled INTEGER NOT NULL DEFAULT 1,
                raid_threshold INTEGER NOT NULL DEFAULT 6,
                raid_window INTEGER NOT NULL DEFAULT 10,
                raid_duration INTEGER NOT NULL DEFAULT 120,
                raid_until INTEGER NOT NULL DEFAULT 0,
                anti_link INTEGER NOT NULL DEFAULT 1,
                link_bots_always INTEGER NOT NULL DEFAULT 1,
                link_block_invites INTEGER NOT NULL DEFAULT 1,
                link_block_shorteners INTEGER NOT NULL DEFAULT 1,
                link_block_mentions INTEGER NOT NULL DEFAULT 0,
                link_action TEXT NOT NULL DEFAULT 'delete',
                anti_bio_link INTEGER NOT NULL DEFAULT 0,
                bio_action TEXT NOT NULL DEFAULT 'delete',
                bio_check_invites INTEGER NOT NULL DEFAULT 1,
                bio_block_mentions INTEGER NOT NULL DEFAULT 1,
                bio_exempt_admins INTEGER NOT NULL DEFAULT 1,
                warn_limit INTEGER NOT NULL DEFAULT 3,
                total_deleted INTEGER NOT NULL DEFAULT 0,
                total_bot_seen INTEGER NOT NULL DEFAULT 0,
                last_bot_seen_at INTEGER NOT NULL DEFAULT 0,
                last_bot_seen_name TEXT NOT NULL DEFAULT '',
                updated_at INTEGER NOT NULL DEFAULT 0
            );

            CREATE TABLE IF NOT EXISTS bot_lists (
                chat_id INTEGER NOT NULL,
                list_type TEXT NOT NULL CHECK(list_type IN ('whitelist', 'blacklist')),
                target TEXT NOT NULL,
                display_name TEXT NOT NULL DEFAULT '',
                added_by INTEGER NOT NULL DEFAULT 0,
                added_at INTEGER NOT NULL,
                PRIMARY KEY (chat_id, list_type, target)
            );

            CREATE TABLE IF NOT EXISTS cmd_whitelist (
                chat_id INTEGER NOT NULL,
                command TEXT NOT NULL,
                added_by INTEGER NOT NULL DEFAULT 0,
                added_at INTEGER NOT NULL,
                PRIMARY KEY (chat_id, command)
            );

            CREATE TABLE IF NOT EXISTS scheduled_deletes (
                chat_id INTEGER NOT NULL,
                message_id INTEGER NOT NULL,
                delete_at INTEGER NOT NULL,
                created_at INTEGER NOT NULL,
                reason TEXT NOT NULL DEFAULT '',
                bot_id INTEGER,
                bot_name TEXT NOT NULL DEFAULT '',
                PRIMARY KEY (chat_id, message_id)
            );
            CREATE INDEX IF NOT EXISTS idx_sched_due ON scheduled_deletes(delete_at);

            CREATE TABLE IF NOT EXISTS tracked_bot_msgs (
                chat_id INTEGER NOT NULL,
                message_id INTEGER NOT NULL,
                bot_id INTEGER,
                bot_name TEXT NOT NULL DEFAULT '',
                created_at INTEGER NOT NULL,
                is_pinned INTEGER NOT NULL DEFAULT 0,
                PRIMARY KEY (chat_id, message_id)
            );
            CREATE INDEX IF NOT EXISTS idx_tracked_chat_time ON tracked_bot_msgs(chat_id, created_at DESC);

            CREATE TABLE IF NOT EXISTS staff_users (
                user_id INTEGER PRIMARY KEY,
                role TEXT NOT NULL DEFAULT 'staff',
                added_by INTEGER NOT NULL DEFAULT 0,
                added_at INTEGER NOT NULL
            );

            CREATE TABLE IF NOT EXISTS global_state (
                key TEXT PRIMARY KEY,
                value TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS stats_daily (
                day TEXT NOT NULL,
                chat_id INTEGER NOT NULL,
                deleted_count INTEGER NOT NULL DEFAULT 0,
                bot_seen_count INTEGER NOT NULL DEFAULT 0,
                PRIMARY KEY (day, chat_id)
            );

            CREATE TABLE IF NOT EXISTS bot_offenders (
                chat_id INTEGER NOT NULL,
                bot_key TEXT NOT NULL,
                bot_name TEXT NOT NULL DEFAULT '',
                deleted_count INTEGER NOT NULL DEFAULT 0,
                PRIMARY KEY (chat_id, bot_key)
            );

            CREATE TABLE IF NOT EXISTS audit_log (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                ts INTEGER NOT NULL,
                chat_id INTEGER,
                actor_id INTEGER,
                event TEXT NOT NULL,
                detail TEXT NOT NULL DEFAULT ''
            );

            CREATE TABLE IF NOT EXISTS filter_lists (
                chat_id INTEGER NOT NULL,
                kind TEXT NOT NULL CHECK(kind IN ('link_wl', 'bio_wl', 'bio_kw')),
                value TEXT NOT NULL,
                added_by INTEGER NOT NULL DEFAULT 0,
                added_at INTEGER NOT NULL,
                PRIMARY KEY (chat_id, kind, value)
            );

            CREATE TABLE IF NOT EXISTS user_warns (
                chat_id INTEGER NOT NULL,
                user_id INTEGER NOT NULL,
                count INTEGER NOT NULL DEFAULT 0,
                last_reason TEXT NOT NULL DEFAULT '',
                updated_at INTEGER NOT NULL DEFAULT 0,
                PRIMARY KEY (chat_id, user_id)
            );

            CREATE TABLE IF NOT EXISTS seen_users (
                chat_id INTEGER NOT NULL,
                username TEXT NOT NULL,
                user_id INTEGER NOT NULL,
                updated_at INTEGER NOT NULL,
                PRIMARY KEY (chat_id, username)
            );
            CREATE INDEX IF NOT EXISTS idx_seen_users_username ON seen_users(username);
            """
        )

        existing_cols = {
            row["name"] for row in cur.execute("PRAGMA table_info(chat_settings)").fetchall()
        }
        migrations = [
            ("anti_link", "INTEGER NOT NULL DEFAULT 1"),
            ("link_bots_always", "INTEGER NOT NULL DEFAULT 1"),
            ("link_block_invites", "INTEGER NOT NULL DEFAULT 1"),
            ("link_block_shorteners", "INTEGER NOT NULL DEFAULT 1"),
            ("link_block_mentions", "INTEGER NOT NULL DEFAULT 0"),
            ("link_action", "TEXT NOT NULL DEFAULT 'delete'"),
            ("anti_bio_link", "INTEGER NOT NULL DEFAULT 0"),
            ("bio_action", "TEXT NOT NULL DEFAULT 'delete'"),
            ("bio_check_invites", "INTEGER NOT NULL DEFAULT 1"),
            ("bio_block_mentions", "INTEGER NOT NULL DEFAULT 1"),
            ("bio_exempt_admins", "INTEGER NOT NULL DEFAULT 1"),
            ("warn_limit", "INTEGER NOT NULL DEFAULT 3"),
        ]
        for col, ddl in migrations:
            if col not in existing_cols:
                cur.execute(f"ALTER TABLE chat_settings ADD COLUMN {col} {ddl}")
        self._conn.commit()

    def close(self) -> None:
        self._conn.close()

    @staticmethod
    def _today() -> str:
        return dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%d")

    async def ping(self) -> float:
        t0 = time.monotonic()
        async with self._lock:
            self._conn.execute("SELECT 1").fetchone()
        return (time.monotonic() - t0) * 1000.0


    async def upsert_chat(
        self,
        chat_id: int,
        chat_type: str,
        title: str = "",
        username: str = "",
        *,
        active: bool = True,
    ) -> None:
        now = int(time.time())
        async with self._lock:
            self._conn.execute(
                """
                INSERT INTO chats (chat_id, chat_type, title, username, active, joined_at, last_seen_at)
                VALUES (?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(chat_id) DO UPDATE SET
                    chat_type = excluded.chat_type,
                    title = CASE WHEN excluded.title != '' THEN excluded.title ELSE chats.title END,
                    username = excluded.username,
                    active = excluded.active,
                    last_seen_at = excluded.last_seen_at
                """,
                (chat_id, chat_type, title, username or "", int(active), now, now),
            )
            self._conn.execute(
                "INSERT OR IGNORE INTO chat_settings (chat_id, updated_at) VALUES (?, ?)",
                (chat_id, now),
            )
            self._conn.commit()

    async def set_chat_active(self, chat_id: int, active: bool) -> None:
        async with self._lock:
            self._conn.execute("UPDATE chats SET active = ?, last_seen_at = ? WHERE chat_id = ?", (int(active), int(time.time()), chat_id))
            self._conn.commit()

    async def set_chat_ban(self, chat_id: int, banned: bool, reason: str = "") -> None:
        now = int(time.time())
        async with self._lock:
            self._conn.execute(
                """
                INSERT INTO chats (chat_id, chat_type, banned, ban_reason, joined_at, last_seen_at)
                VALUES (?, 'unknown', ?, ?, ?, ?)
                ON CONFLICT(chat_id) DO UPDATE SET banned = excluded.banned, ban_reason = excluded.ban_reason
                """,
                (chat_id, int(banned), reason[:200], now, now),
            )
            self._conn.commit()

    async def is_chat_banned(self, chat_id: int) -> Tuple[bool, str]:
        async with self._lock:
            row = self._conn.execute("SELECT banned, ban_reason FROM chats WHERE chat_id = ?", (chat_id,)).fetchone()
            if not row:
                return False, ""
            return bool(row["banned"]), str(row["ban_reason"] or "")

    async def get_chat_row(self, chat_id: int) -> Optional[dict]:
        async with self._lock:
            row = self._conn.execute("SELECT * FROM chats WHERE chat_id = ?", (chat_id,)).fetchone()
            return dict(row) if row else None

    async def list_target_chats(self, target: str = "all") -> List[int]:
        now = int(time.time())
        clauses = ["active = 1", "banned = 0"]
        params: List[Any] = []
        if target == "groups":
            clauses.append("chat_type IN ('group', 'supergroup')")
        elif target == "private":
            clauses.append("chat_type = 'private'")
        elif target == "active7d":
            clauses.append("last_seen_at >= ?")
            params.append(now - 7 * 86400)
        sql = f"SELECT chat_id FROM chats WHERE {' AND '.join(clauses)} ORDER BY last_seen_at DESC"
        async with self._lock:
            rows = self._conn.execute(sql, params).fetchall()
            return [int(r["chat_id"]) for r in rows]


    _BOOL_FIELDS = {
        "clean_bots",
        "clean_commands",
        "clean_inline",
        "clean_media_only",
        "clean_edited_bots",
        "keep_pinned",
        "keep_reply_to_admin",
        "raid_enabled",
        "anti_link",
        "link_bots_always",
        "link_block_invites",
        "link_block_shorteners",
        "link_block_mentions",
        "anti_bio_link",
        "bio_check_invites",
        "bio_block_mentions",
        "bio_exempt_admins",
    }

    _ALLOWED_SETTINGS = {
        "mode",
        "clean_bots",
        "bot_delay",
        "clean_commands",
        "cmd_delay",
        "clean_inline",
        "clean_media_only",
        "clean_edited_bots",
        "keep_pinned",
        "keep_reply_to_admin",
        "panel_ttl",
        "log_chat_id",
        "night_start",
        "night_end",
        "night_tz_offset",
        "night_mode_target",
        "raid_enabled",
        "raid_threshold",
        "raid_window",
        "raid_duration",
        "raid_until",
        "anti_link",
        "link_bots_always",
        "link_block_invites",
        "link_block_shorteners",
        "link_block_mentions",
        "link_action",
        "anti_bio_link",
        "bio_action",
        "bio_check_invites",
        "bio_block_mentions",
        "bio_exempt_admins",
        "warn_limit",
    }

    async def get_settings(self, chat_id: int) -> ChatSettings:
        async with self._lock:
            row = self._conn.execute("SELECT * FROM chat_settings WHERE chat_id = ?", (chat_id,)).fetchone()
            if not row:
                now = int(time.time())
                self._conn.execute(
                    "INSERT OR IGNORE INTO chat_settings (chat_id, updated_at) VALUES (?, ?)",
                    (chat_id, now),
                )
                self._conn.commit()
                return ChatSettings(chat_id=chat_id, updated_at=now)
            data = dict(row)
            for key in self._BOOL_FIELDS:
                data[key] = bool(data.get(key))
            return ChatSettings(**data)

    async def update_settings(self, chat_id: int, **updates: Any) -> ChatSettings:
        clean_updates: Dict[str, Any] = {}
        for k, v in updates.items():
            if k not in self._ALLOWED_SETTINGS:
                raise ValueError(f"Unsupported setting field: {k}")
            clean_updates[k] = int(v) if k in self._BOOL_FIELDS else v
        if not clean_updates:
            return await self.get_settings(chat_id)
        now = int(time.time())
        clean_updates["updated_at"] = now
        async with self._lock:
            self._conn.execute(
                "INSERT OR IGNORE INTO chat_settings (chat_id, updated_at) VALUES (?, ?)",
                (chat_id, now),
            )
            sets = ", ".join(f"{k} = ?" for k in clean_updates)
            self._conn.execute(
                f"UPDATE chat_settings SET {sets} WHERE chat_id = ?",
                (*clean_updates.values(), chat_id),
            )
            self._conn.commit()
        return await self.get_settings(chat_id)


    @staticmethod
    def normalize_target(raw: str) -> str:
        t = raw.strip().lower()
        for prefix in ("https://t.me/", "http://t.me/", "t.me/"):
            if t.startswith(prefix):
                t = t.split(prefix, 1)[1].split("?", 1)[0].strip("/")
                break
        if t.startswith("@"):
            t = t[1:]
        return t

    async def add_bot_list(
        self,
        chat_id: int,
        list_type: str,
        target: str,
        *,
        display_name: str = "",
        added_by: int = 0,
    ) -> str:
        if list_type not in {"whitelist", "blacklist"}:
            raise ValueError("Invalid list_type")
        norm = self.normalize_target(target)
        if not norm:
            raise ValueError("Empty bot target")
        async with self._lock:
            self._conn.execute(
                """
                INSERT INTO bot_lists (chat_id, list_type, target, display_name, added_by, added_at)
                VALUES (?, ?, ?, ?, ?, ?)
                ON CONFLICT(chat_id, list_type, target) DO UPDATE SET
                    display_name = excluded.display_name,
                    added_by = excluded.added_by,
                    added_at = excluded.added_at
                """,
                (chat_id, list_type, norm, display_name or norm, added_by, int(time.time())),
            )
            self._conn.commit()
        return norm

    async def remove_bot_list(self, chat_id: int, list_type: str, target: str) -> bool:
        norm = self.normalize_target(target)
        async with self._lock:
            cur = self._conn.execute(
                "DELETE FROM bot_lists WHERE chat_id = ? AND list_type = ? AND target = ?",
                (chat_id, list_type, norm),
            )
            self._conn.commit()
            return cur.rowcount > 0

    async def get_bot_list(self, chat_id: int, list_type: str) -> List[str]:
        async with self._lock:
            rows = self._conn.execute(
                "SELECT target FROM bot_lists WHERE chat_id = ? AND list_type = ? ORDER BY target ASC",
                (chat_id, list_type),
            ).fetchall()
            return [str(r["target"]) for r in rows]


    async def add_cmd_whitelist(self, chat_id: int, command: str, added_by: int = 0) -> str:
        cmd = command.strip().lower().lstrip("/").split("@", 1)[0]
        if not cmd:
            raise ValueError("Empty command")
        async with self._lock:
            self._conn.execute(
                "INSERT OR REPLACE INTO cmd_whitelist (chat_id, command, added_by, added_at) VALUES (?, ?, ?, ?)",
                (chat_id, cmd, added_by, int(time.time())),
            )
            self._conn.commit()
        return cmd

    async def remove_cmd_whitelist(self, chat_id: int, command: str) -> bool:
        cmd = command.strip().lower().lstrip("/").split("@", 1)[0]
        async with self._lock:
            cur = self._conn.execute(
                "DELETE FROM cmd_whitelist WHERE chat_id = ? AND command = ?",
                (chat_id, cmd),
            )
            self._conn.commit()
            return cur.rowcount > 0

    async def get_cmd_whitelist(self, chat_id: int) -> List[str]:
        async with self._lock:
            rows = self._conn.execute(
                "SELECT command FROM cmd_whitelist WHERE chat_id = ? ORDER BY command ASC",
                (chat_id,),
            ).fetchall()
            return [str(r["command"]) for r in rows]


    async def schedule_delete(
        self,
        chat_id: int,
        message_id: int,
        delete_at: int,
        *,
        reason: str = "",
        bot_id: Optional[int] = None,
        bot_name: str = "",
        created_at: Optional[int] = None,
    ) -> None:
        created = int(time.time()) if created_at is None else int(created_at)
        async with self._lock:
            self._conn.execute(
                """
                INSERT INTO scheduled_deletes (chat_id, message_id, delete_at, created_at, reason, bot_id, bot_name)
                VALUES (?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(chat_id, message_id) DO UPDATE SET
                    delete_at = MIN(scheduled_deletes.delete_at, excluded.delete_at),
                    reason = excluded.reason
                """,
                (chat_id, message_id, delete_at, created, reason[:80], bot_id, bot_name[:80]),
            )
            self._conn.commit()

    async def defer_scheduled(self, chat_id: int, message_ids: List[int], new_delete_at: int) -> None:
        if not message_ids:
            return
        async with self._lock:
            for i in range(0, len(message_ids), 200):
                chunk = message_ids[i : i + 200]
                q = ",".join("?" * len(chunk))
                self._conn.execute(
                    f"UPDATE scheduled_deletes SET delete_at = ? WHERE chat_id = ? AND message_id IN ({q})",
                    (int(new_delete_at), chat_id, *chunk),
                )
            self._conn.commit()

    async def fetch_due_deletes(self, now_ts: Optional[int] = None, limit: int = 500, per_chat_cap: int = 100) -> List[dict]:
        now = int(time.time()) if now_ts is None else now_ts
        async with self._lock:
            rows = self._conn.execute(
                """
                SELECT chat_id, message_id, delete_at, created_at, reason, bot_id, bot_name
                FROM (
                    SELECT *, ROW_NUMBER() OVER (PARTITION BY chat_id ORDER BY delete_at ASC) AS rn
                    FROM scheduled_deletes
                    WHERE delete_at <= ?
                )
                WHERE rn <= ?
                ORDER BY delete_at ASC
                LIMIT ?
                """,
                (now, per_chat_cap, limit),
            ).fetchall()
            return [dict(r) for r in rows]

    async def remove_scheduled(self, chat_id: int, message_ids: List[int]) -> None:
        if not message_ids:
            return
        async with self._lock:
            for i in range(0, len(message_ids), 200):
                chunk = message_ids[i : i + 200]
                q = ",".join("?" * len(chunk))
                self._conn.execute(
                    f"DELETE FROM scheduled_deletes WHERE chat_id = ? AND message_id IN ({q})",
                    (chat_id, *chunk),
                )
            self._conn.commit()

    async def cancel_scheduled_message(self, chat_id: int, message_id: int) -> None:
        async with self._lock:
            self._conn.execute(
                "DELETE FROM scheduled_deletes WHERE chat_id = ? AND message_id = ?",
                (chat_id, message_id),
            )
            self._conn.commit()

    async def queue_depth(self) -> int:
        async with self._lock:
            row = self._conn.execute("SELECT COUNT(*) AS c FROM scheduled_deletes").fetchone()
            return int(row["c"] if row else 0)


    async def track_bot_message(
        self,
        chat_id: int,
        message_id: int,
        *,
        bot_id: Optional[int],
        bot_name: str,
        is_pinned: bool = False,
        created_at: Optional[int] = None,
        max_per_chat: int = 2000,
    ) -> None:
        now = int(time.time()) if created_at is None else int(created_at)
        day = self._today()
        async with self._lock:
            self._conn.execute(
                """
                INSERT OR REPLACE INTO tracked_bot_msgs (chat_id, message_id, bot_id, bot_name, created_at, is_pinned)
                VALUES (?, ?, ?, ?, ?, ?)
                """,
                (chat_id, message_id, bot_id, bot_name[:80], now, int(is_pinned)),
            )
            self._conn.execute(
                """
                UPDATE chat_settings
                SET total_bot_seen = total_bot_seen + 1,
                    last_bot_seen_at = ?,
                    last_bot_seen_name = ?
                WHERE chat_id = ?
                """,
                (int(time.time()), bot_name[:80], chat_id),
            )
            self._conn.execute(
                """
                INSERT INTO stats_daily (day, chat_id, bot_seen_count) VALUES (?, ?, 1)
                ON CONFLICT(day, chat_id) DO UPDATE SET bot_seen_count = bot_seen_count + 1
                """,
                (day, chat_id),
            )

            self._track_writes += 1
            if self._track_writes % 50 == 0:
                self._conn.execute(
                    """
                    DELETE FROM tracked_bot_msgs
                    WHERE chat_id = ? AND message_id NOT IN (
                        SELECT message_id FROM tracked_bot_msgs
                        WHERE chat_id = ? ORDER BY created_at DESC LIMIT ?
                    )
                    """,
                    (chat_id, chat_id, max_per_chat),
                )
            self._conn.commit()

    async def remove_tracked(self, chat_id: int, message_ids: List[int]) -> None:
        if not message_ids:
            return
        async with self._lock:
            for i in range(0, len(message_ids), 200):
                chunk = message_ids[i : i + 200]
                q = ",".join("?" * len(chunk))
                self._conn.execute(
                    f"DELETE FROM tracked_bot_msgs WHERE chat_id = ? AND message_id IN ({q})",
                    (chat_id, *chunk),
                )
            self._conn.commit()

    async def mark_pinned(self, chat_id: int, message_id: int, pinned: bool = True, *, cancel_scheduled: bool = True) -> None:
        async with self._lock:
            self._conn.execute(
                "UPDATE tracked_bot_msgs SET is_pinned = ? WHERE chat_id = ? AND message_id = ?",
                (int(pinned), chat_id, message_id),
            )
            if pinned and cancel_scheduled:
                self._conn.execute(
                    "DELETE FROM scheduled_deletes WHERE chat_id = ? AND message_id = ?",
                    (chat_id, message_id),
                )
            self._conn.commit()

    async def get_recent_tracked_bot_msgs(
        self,
        chat_id: int,
        limit: int = 100,
        *,
        skip_pinned: bool = True,
        min_age_ts: Optional[int] = None,
    ) -> List[int]:
        clauses = ["chat_id = ?"]
        params: List[Any] = [chat_id]
        if skip_pinned:
            clauses.append("is_pinned = 0")
        if min_age_ts is not None:
            clauses.append("created_at >= ?")
            params.append(min_age_ts)
        params.append(max(1, min(1000, limit)))
        async with self._lock:
            rows = self._conn.execute(
                f"SELECT message_id FROM tracked_bot_msgs WHERE {' AND '.join(clauses)} ORDER BY created_at DESC LIMIT ?",
                params,
            ).fetchall()
            return [int(r["message_id"]) for r in rows]


    async def record_deleted(
        self,
        chat_id: int,
        count: int,
        offenders: Optional[Dict[str, Tuple[str, int]]] = None,
    ) -> None:
        if count <= 0:
            return
        day = self._today()
        async with self._lock:
            self._conn.execute(
                "UPDATE chat_settings SET total_deleted = total_deleted + ? WHERE chat_id = ?",
                (count, chat_id),
            )
            self._conn.execute(
                """
                INSERT INTO stats_daily (day, chat_id, deleted_count) VALUES (?, ?, ?)
                ON CONFLICT(day, chat_id) DO UPDATE SET deleted_count = deleted_count + excluded.deleted_count
                """,
                (day, chat_id, count),
            )
            if offenders:
                for bot_key, (bot_name, c) in offenders.items():
                    self._conn.execute(
                        """
                        INSERT INTO bot_offenders (chat_id, bot_key, bot_name, deleted_count)
                        VALUES (?, ?, ?, ?)
                        ON CONFLICT(chat_id, bot_key) DO UPDATE SET
                            bot_name = excluded.bot_name,
                            deleted_count = deleted_count + excluded.deleted_count
                        """,
                        (chat_id, bot_key, bot_name[:80], c),
                    )
            self._conn.commit()

    async def get_chat_stats(self, chat_id: int) -> dict:
        day = self._today()
        async with self._lock:
            cs = self._conn.execute("SELECT * FROM chat_settings WHERE chat_id = ?", (chat_id,)).fetchone()
            today = self._conn.execute(
                "SELECT deleted_count, bot_seen_count FROM stats_daily WHERE day = ? AND chat_id = ?",
                (day, chat_id),
            ).fetchone()
            top = self._conn.execute(
                "SELECT bot_name, bot_key, deleted_count FROM bot_offenders WHERE chat_id = ? ORDER BY deleted_count DESC LIMIT 5",
                (chat_id,),
            ).fetchall()
            wl = self._conn.execute(
                "SELECT COUNT(*) AS c FROM bot_lists WHERE chat_id = ? AND list_type = 'whitelist'", (chat_id,)
            ).fetchone()
            bl = self._conn.execute(
                "SELECT COUNT(*) AS c FROM bot_lists WHERE chat_id = ? AND list_type = 'blacklist'", (chat_id,)
            ).fetchone()
            q = self._conn.execute("SELECT COUNT(*) AS c FROM scheduled_deletes WHERE chat_id = ?", (chat_id,)).fetchone()
            return {
                "total_deleted": int(cs["total_deleted"]) if cs else 0,
                "total_bot_seen": int(cs["total_bot_seen"]) if cs else 0,
                "deleted_today": int(today["deleted_count"]) if today else 0,
                "bot_seen_today": int(today["bot_seen_count"]) if today else 0,
                "whitelist_count": int(wl["c"]) if wl else 0,
                "blacklist_count": int(bl["c"]) if bl else 0,
                "queued": int(q["c"]) if q else 0,
                "top_offenders": [dict(r) for r in top],
            }

    async def get_global_stats(self) -> dict:
        now = int(time.time())
        day = self._today()
        async with self._lock:
            total_chats = self._conn.execute("SELECT COUNT(*) AS c FROM chats").fetchone()["c"]
            active_groups = self._conn.execute(
                "SELECT COUNT(*) AS c FROM chats WHERE active = 1 AND banned = 0 AND chat_type IN ('group','supergroup')"
            ).fetchone()["c"]
            active_private = self._conn.execute(
                "SELECT COUNT(*) AS c FROM chats WHERE active = 1 AND banned = 0 AND chat_type = 'private'"
            ).fetchone()["c"]
            active_24h = self._conn.execute(
                "SELECT COUNT(*) AS c FROM chats WHERE active = 1 AND last_seen_at >= ?", (now - 86400,)
            ).fetchone()["c"]
            active_7d = self._conn.execute(
                "SELECT COUNT(*) AS c FROM chats WHERE active = 1 AND last_seen_at >= ?", (now - 7 * 86400,)
            ).fetchone()["c"]
            banned = self._conn.execute("SELECT COUNT(*) AS c FROM chats WHERE banned = 1").fetchone()["c"]
            totals = self._conn.execute(
                "SELECT COALESCE(SUM(total_deleted), 0) AS d, COALESCE(SUM(total_bot_seen), 0) AS s FROM chat_settings"
            ).fetchone()
            today = self._conn.execute(
                "SELECT COALESCE(SUM(deleted_count), 0) AS d, COALESCE(SUM(bot_seen_count), 0) AS s FROM stats_daily WHERE day = ?",
                (day,),
            ).fetchone()
            modes = self._conn.execute(
                """
                SELECT cs.mode, COUNT(*) AS c FROM chat_settings cs
                JOIN chats ch ON ch.chat_id = cs.chat_id
                WHERE ch.active = 1 AND ch.chat_type IN ('group','supergroup')
                GROUP BY cs.mode ORDER BY c DESC LIMIT 6
                """
            ).fetchall()
            top_bots = self._conn.execute(
                """
                SELECT bot_name, bot_key, SUM(deleted_count) AS c
                FROM bot_offenders GROUP BY bot_key ORDER BY c DESC LIMIT 5
                """
            ).fetchall()
            queued = self._conn.execute("SELECT COUNT(*) AS c FROM scheduled_deletes").fetchone()["c"]
            return {
                "total_chats": int(total_chats),
                "active_groups": int(active_groups),
                "active_private": int(active_private),
                "active_24h": int(active_24h),
                "active_7d": int(active_7d),
                "banned_chats": int(banned),
                "total_deleted": int(totals["d"]),
                "total_bot_seen": int(totals["s"]),
                "deleted_today": int(today["d"]),
                "bot_seen_today": int(today["s"]),
                "queued": int(queued),
                "modes": [(str(r["mode"]), int(r["c"])) for r in modes],
                "top_bots": [dict(r) for r in top_bots],
            }

    async def add_audit(self, event: str, detail: str = "", chat_id: Optional[int] = None, actor_id: Optional[int] = None) -> None:
        async with self._lock:
            self._conn.execute(
                "INSERT INTO audit_log (ts, chat_id, actor_id, event, detail) VALUES (?, ?, ?, ?, ?)",
                (int(time.time()), chat_id, actor_id, event[:60], detail[:350]),
            )
            self._audit_writes += 1
            if self._audit_writes % 50 == 0:
                self._conn.execute(
                    "DELETE FROM audit_log WHERE id NOT IN (SELECT id FROM audit_log ORDER BY id DESC LIMIT 2000)"
                )
            self._conn.commit()

    async def get_audit(self, limit: int = 15, chat_id: Optional[int] = None) -> List[dict]:
        lim = max(1, min(50, limit))
        async with self._lock:
            if chat_id is not None:
                rows = self._conn.execute(
                    "SELECT * FROM audit_log WHERE chat_id = ? ORDER BY id DESC LIMIT ?", (chat_id, lim)
                ).fetchall()
            else:
                rows = self._conn.execute(
                    "SELECT * FROM audit_log ORDER BY id DESC LIMIT ?", (lim,)
                ).fetchall()
            return [dict(r) for r in rows]


    async def add_staff(self, user_id: int, added_by: int = 0, role: str = "staff") -> None:
        async with self._lock:
            self._conn.execute(
                "INSERT OR REPLACE INTO staff_users (user_id, role, added_by, added_at) VALUES (?, ?, ?, ?)",
                (user_id, role, added_by, int(time.time())),
            )
            self._conn.commit()

    async def remove_staff(self, user_id: int) -> bool:
        async with self._lock:
            cur = self._conn.execute("DELETE FROM staff_users WHERE user_id = ?", (user_id,))
            self._conn.commit()
            return cur.rowcount > 0

    async def list_staff(self) -> List[int]:
        async with self._lock:
            rows = self._conn.execute("SELECT user_id FROM staff_users ORDER BY user_id ASC").fetchall()
            return [int(r["user_id"]) for r in rows]

    async def get_state(self, key: str, default: str = "") -> str:
        async with self._lock:
            row = self._conn.execute("SELECT value FROM global_state WHERE key = ?", (key,)).fetchone()
            return str(row["value"]) if row else default

    async def set_state(self, key: str, value: str) -> None:
        async with self._lock:
            self._conn.execute(
                "INSERT OR REPLACE INTO global_state (key, value) VALUES (?, ?)", (key, value)
            )
            self._conn.commit()

    def _read_maintenance_unlocked(self) -> MaintenanceState:
        rows = self._conn.execute(
            """
            SELECT key, value FROM global_state
            WHERE key IN (
                'maint_enabled','maint_reason','maint_eta',
                'maint_pause_engine','staff_notice','maint_updated_by','maint_updated_at'
            )
            """
        ).fetchall()
        kv = {str(r["key"]): str(r["value"]) for r in rows}
        updated_by_raw = kv.get("maint_updated_by", "0")
        updated_at_raw = kv.get("maint_updated_at", "0")
        return MaintenanceState(
            enabled=kv.get("maint_enabled", "0") == "1",
            reason=kv.get("maint_reason", "Scheduled maintenance in progress. Please try again shortly."),
            eta=kv.get("maint_eta", ""),
            pause_engine=kv.get("maint_pause_engine", "0") == "1",
            notice=kv.get("staff_notice", ""),
            updated_by=int(updated_by_raw) if updated_by_raw.isdigit() and updated_by_raw.isascii() else 0,
            updated_at=int(updated_at_raw) if updated_at_raw.isdigit() and updated_at_raw.isascii() else 0,
        )

    async def get_maintenance(self) -> MaintenanceState:
        async with self._lock:
            return self._read_maintenance_unlocked()

    async def set_maintenance(
        self,
        *,
        enabled: Optional[bool] = None,
        reason: Optional[str] = None,
        eta: Optional[str] = None,
        pause_engine: Optional[bool] = None,
        notice: Optional[str] = None,
        updated_by: int = 0,
    ) -> MaintenanceState:
        updates: Dict[str, str] = {
            "maint_updated_by": str(updated_by),
            "maint_updated_at": str(int(time.time())),
        }
        if enabled is not None:
            updates["maint_enabled"] = "1" if enabled else "0"
        if reason is not None:
            updates["maint_reason"] = reason[:400]
        if eta is not None:
            updates["maint_eta"] = eta[:120]
        if pause_engine is not None:
            updates["maint_pause_engine"] = "1" if pause_engine else "0"
        if notice is not None:
            updates["staff_notice"] = notice[:400]
        async with self._lock:
            self._conn.executemany(
                "INSERT OR REPLACE INTO global_state (key, value) VALUES (?, ?)",
                list(updates.items()),
            )
            self._conn.commit()
            return self._read_maintenance_unlocked()

    def settings_to_dict(self, s: ChatSettings) -> dict:
        return asdict(s)


    @staticmethod
    def _normalize_filter_val(kind: str, value: str) -> str:
        val = value.strip().lower()
        if kind == "link_wl":
            val = val.removeprefix("https://").removeprefix("http://").removeprefix("www.")
            val = val.split("/", 1)[0].split("?", 1)[0].split("#", 1)[0].split(":", 1)[0].lstrip(".")
        elif kind == "bio_wl":
            val = val.lstrip("@")
        return val[:120]

    async def add_filter_item(self, chat_id: int, kind: str, value: str, added_by: int = 0) -> str:
        if kind not in {"link_wl", "bio_wl", "bio_kw"}:
            raise ValueError("Invalid filter kind")
        val = self._normalize_filter_val(kind, value)
        if not val:
            raise ValueError("Empty value")
        async with self._lock:
            self._conn.execute(
                "INSERT OR REPLACE INTO filter_lists (chat_id, kind, value, added_by, added_at) VALUES (?, ?, ?, ?, ?)",
                (chat_id, kind, val, added_by, int(time.time())),
            )
            self._conn.commit()
        return val

    async def remove_filter_item(self, chat_id: int, kind: str, value: str) -> bool:
        val = self._normalize_filter_val(kind, value)
        async with self._lock:
            cur = self._conn.execute(
                "DELETE FROM filter_lists WHERE chat_id = ? AND kind = ? AND value = ?",
                (chat_id, kind, val),
            )
            self._conn.commit()
            return cur.rowcount > 0

    async def get_filter_list(self, chat_id: int, kind: str) -> List[str]:
        async with self._lock:
            rows = self._conn.execute(
                "SELECT value FROM filter_lists WHERE chat_id = ? AND kind = ? ORDER BY value ASC",
                (chat_id, kind),
            ).fetchall()
            return [str(r["value"]) for r in rows]


    async def add_warn(self, chat_id: int, user_id: int, reason: str = "") -> int:
        now = int(time.time())
        async with self._lock:
            self._conn.execute(
                """
                INSERT INTO user_warns (chat_id, user_id, count, last_reason, updated_at)
                VALUES (?, ?, 1, ?, ?)
                ON CONFLICT(chat_id, user_id) DO UPDATE SET
                    count = user_warns.count + 1,
                    last_reason = excluded.last_reason,
                    updated_at = excluded.updated_at
                """,
                (chat_id, user_id, reason[:120], now),
            )
            row = self._conn.execute(
                "SELECT count FROM user_warns WHERE chat_id = ? AND user_id = ?",
                (chat_id, user_id),
            ).fetchone()
            self._conn.commit()
            return int(row["count"]) if row else 1

    async def get_warns(self, chat_id: int, user_id: int) -> Tuple[int, str]:
        async with self._lock:
            row = self._conn.execute(
                "SELECT count, last_reason FROM user_warns WHERE chat_id = ? AND user_id = ?",
                (chat_id, user_id),
            ).fetchone()
            if not row:
                return 0, ""
            return int(row["count"]), str(row["last_reason"] or "")

    async def reset_warns(self, chat_id: int, user_id: int) -> None:
        async with self._lock:
            self._conn.execute("DELETE FROM user_warns WHERE chat_id = ? AND user_id = ?", (chat_id, user_id))
            self._conn.commit()

    async def record_seen_user(self, chat_id: int, user_id: int, username: str) -> None:
        uname = username.strip().lstrip("@").lower()
        if not uname or not user_id:
            return
        now = int(time.time())
        async with self._lock:
            self._conn.execute(
                """
                INSERT INTO seen_users (chat_id, username, user_id, updated_at)
                VALUES (?, ?, ?, ?)
                ON CONFLICT(chat_id, username) DO UPDATE SET
                    user_id = excluded.user_id,
                    updated_at = excluded.updated_at
                """,
                (int(chat_id), uname, int(user_id), now),
            )
            self._conn.commit()

    async def resolve_seen_user(self, chat_id: int, username: str) -> Optional[int]:
        uname = username.strip().lstrip("@").lower()
        if not uname:
            return None
        async with self._lock:
            row = self._conn.execute(
                "SELECT user_id FROM seen_users WHERE chat_id = ? AND username = ?",
                (int(chat_id), uname),
            ).fetchone()
            if row:
                return int(row["user_id"])
            row = self._conn.execute(
                "SELECT user_id FROM seen_users WHERE username = ? ORDER BY updated_at DESC LIMIT 1",
                (uname,),
            ).fetchone()
            return int(row["user_id"]) if row else None
