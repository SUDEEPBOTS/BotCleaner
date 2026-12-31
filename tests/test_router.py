"""End-to-end mocked tests for BotRouter, CleanerScheduler, DB persistence, RBAC, and maintenance."""

import asyncio
import time
import unittest
from unittest.mock import AsyncMock

from botcleaner.core.cleaner import CleanerScheduler
from botcleaner.config import Config
from botcleaner.core.db import Database
from botcleaner.utils.emoji import configure_emoji_mode
from botcleaner.core.router import BotRouter


def _make_fake_api():
    api = AsyncMock()
    api.metrics = type("M", (), {"requests": 10, "errors": 0, "rate_limits": 0, "last_rtt_ms": 12.0})()
    api.sent = []
    api.edited = []
    api.deleted = []
    api.cb_answers = []

    async def send_message(chat_id, text, **kw):
        api.sent.append((chat_id, text, kw))
        return {"message_id": 500 + len(api.sent)}

    async def edit_message_text(chat_id, message_id, text, **kw):
        api.edited.append((chat_id, message_id, text, kw))
        return {"message_id": message_id}

    async def send_rich_message(chat_id, rich_html, **kw):
        api.sent.append((chat_id, rich_html, kw))
        return {"message_id": 500 + len(api.sent)}

    async def edit_rich_message(chat_id, message_id, rich_html, **kw):
        api.edited.append((chat_id, message_id, rich_html, kw))
        return {"message_id": message_id}

    async def delete_message(chat_id, message_id):
        api.deleted.append((chat_id, [message_id]))
        return True

    async def delete_messages(chat_id, message_ids):
        api.deleted.append((chat_id, list(message_ids)))
        return len(message_ids)

    async def answer_cb(cb_id, text=None, **kw):
        api.cb_answers.append((cb_id, text, kw))
        return True

    api.send_message.side_effect = send_message
    api.edit_message_text.side_effect = edit_message_text
    api.send_rich_message.side_effect = send_rich_message
    api.edit_rich_message.side_effect = edit_rich_message
    api.delete_message.side_effect = delete_message
    api.delete_messages.side_effect = delete_messages
    api.answer_callback_query.side_effect = answer_cb
    api.get_chat_administrators.return_value = [{"user": {"id": 111}}]
    api.get_chat_member.return_value = {
        "status": "administrator",
        "can_delete_messages": True,
        "can_restrict_members": True,
    }
    api.ping.return_value = 18.0
    return api


class CleanerAndRouterTest(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        configure_emoji_mode("auto")
        self.db = Database(":memory:")
        self.api = _make_fake_api()
        self.cfg = Config(bot_token="1:TEST", owner_ids=frozenset({999}), staff_ids=frozenset({888}))
        self.sched = CleanerScheduler(self.api, self.db, interval=0.5)
        self.router = BotRouter(self.api, self.db, self.cfg, self.sched, bot_id=100, bot_username="clean_test_bot")

    async def asyncTearDown(self):
        self.db.close()

    async def test_bot_to_bot_message_scheduled_and_batch_deleted(self):
        # Incoming message from ANOTHER bot in a group
        await self.router.handle_update({
            "update_id": 1,
            "message": {
                "message_id": 77,
                "chat": {"id": -1001, "type": "supergroup", "title": "Test Group"},
                "from": {"id": 222, "is_bot": True, "username": "noisy_bot"},
                "text": "spam",
            },
        })
        await self.db.update_settings(-1001, bot_delay=0)
        q = await self.db.queue_depth()
        self.assertEqual(q, 1)

        # Flush after due timestamp
        deleted = await self.sched.flush_once(now_ts=int(time.time()) + 60)
        self.assertEqual(deleted, 1)
        self.assertEqual(await self.db.queue_depth(), 0)
        st = await self.db.get_chat_stats(-1001)
        self.assertEqual(st["total_deleted"], 1)
        self.assertEqual(st["total_bot_seen"], 1)

    async def test_never_replies_to_other_bot_commands(self):
        await self.router.handle_update({
            "update_id": 2,
            "message": {
                "message_id": 88,
                "chat": {"id": -1001, "type": "supergroup", "title": "Test Group"},
                "from": {"id": 222, "is_bot": True, "username": "other_bot"},
                "text": "/start",
            },
        })
        self.assertEqual(len(self.api.sent), 0)

    async def test_expired_48h_message_dropped_cleanly(self):
        old_ts = int(time.time()) - 50 * 3600
        await self.db.upsert_chat(-1001, "supergroup", "G")
        async with self.db._lock:
            self.db._conn.execute(
                "INSERT INTO scheduled_deletes (chat_id, message_id, delete_at, created_at) VALUES (?, ?, ?, ?)",
                (-1001, 12, old_ts + 10, old_ts),
            )
            self.db._conn.commit()
        deleted = await self.sched.flush_once()
        self.assertEqual(deleted, 0)
        self.assertEqual(len(self.api.deleted), 0)
        self.assertEqual(await self.db.queue_depth(), 0)

    async def test_maintenance_blocks_non_staff_allows_staff(self):
        await self.router.handle_update({
            "update_id": 3,
            "message": {
                "message_id": 1,
                "chat": {"id": 999, "type": "private"},
                "from": {"id": 999, "is_bot": False, "first_name": "Owner"},
                "text": "/maintenance on Upgrading DB",
            },
        })
        m = await self.db.get_maintenance()
        self.assertTrue(m.enabled)
        self.assertIn("Upgrading DB", m.reason)

        # Regular admin trying /settings in group gets maintenance notice
        self.api.sent.clear()
        await self.router.handle_update({
            "update_id": 4,
            "message": {
                "message_id": 2,
                "chat": {"id": -1001, "type": "supergroup", "title": "G"},
                "from": {"id": 111, "is_bot": False, "first_name": "Admin"},
                "text": "/settings",
            },
        })
        self.assertEqual(len(self.api.sent), 1)
        self.assertIn("Upgrading DB", self.api.sent[0][1])

        # Staff user still gets /staff dashboard
        self.api.sent.clear()
        await self.router.handle_update({
            "update_id": 5,
            "message": {
                "message_id": 3,
                "chat": {"id": 888, "type": "private"},
                "from": {"id": 888, "is_bot": False, "first_name": "Staff"},
                "text": "/staff",
            },
        })
        self.assertEqual(len(self.api.sent), 1)
        self.assertIn("Staff Console", self.api.sent[0][1])

    async def test_callback_rbac_blocks_non_admin_and_non_staff(self):
        await self.router.handle_update({
            "update_id": 6,
            "callback_query": {
                "id": "cb1",
                "from": {"id": 555, "is_bot": False},
                "data": "mode:strict",
                "message": {"message_id": 10, "chat": {"id": -1001, "type": "supergroup"}},
            },
        })
        self.assertTrue(self.api.cb_answers[0][2].get("show_alert"))
        self.assertEqual((await self.db.get_settings(-1001)).mode, "standard")

        self.api.cb_answers.clear()
        await self.router.handle_update({
            "update_id": 7,
            "callback_query": {
                "id": "cb2",
                "from": {"id": 111, "is_bot": False},
                "data": "staff:maint_toggle",
                "message": {"message_id": 10, "chat": {"id": -1001, "type": "supergroup"}},
            },
        })
        self.assertIn("Staff only", self.api.cb_answers[0][1])
        self.assertFalse((await self.db.get_maintenance()).enabled)

    async def test_instant_delete_fast_path(self):
        await self.db.upsert_chat(-1001, "supergroup", "G")
        await self.db.update_settings(-1001, mode="instant")
        await self.router.handle_update({
            "update_id": 8,
            "message": {
                "message_id": 99,
                "chat": {"id": -1001, "type": "supergroup", "title": "G"},
                "from": {"id": 222, "is_bot": True, "username": "spam"},
                "text": "boom",
            },
        })
        # Unified batcher wakes immediately for 0s deletes and batches cleanly
        self.assertTrue(self.sched._wake.is_set())
        deleted = await self.sched.flush_once()
        self.assertEqual(deleted, 1)
        self.assertIn((-1001, [99]), self.api.deleted)
        st = await self.db.get_chat_stats(-1001)
        self.assertEqual(st["total_deleted"], 1)

    async def test_anonymous_group_admin_exempt_and_allowed_commands(self):
        await self.db.upsert_chat(-1001, "supergroup", "G")
        await self.db.update_settings(-1001, mode="strict")
        # Anon admin message is NOT deleted or tracked as bot
        await self.router.handle_update({
            "update_id": 9,
            "message": {
                "message_id": 101,
                "chat": {"id": -1001, "type": "supergroup", "title": "G"},
                "from": {"id": 1087968824, "is_bot": True, "username": "GroupAnonymousBot"},
                "sender_chat": {"id": -1001, "type": "supergroup"},
                "text": "Admin announcement",
            },
        })
        self.assertEqual(await self.db.queue_depth(), 0)
        self.assertEqual((await self.db.get_chat_stats(-1001))["total_bot_seen"], 0)
        # Anon admin CAN run /settings
        await self.router.handle_update({
            "update_id": 10,
            "message": {
                "message_id": 102,
                "chat": {"id": -1001, "type": "supergroup", "title": "G"},
                "from": {"id": 1087968824, "is_bot": True, "username": "GroupAnonymousBot"},
                "sender_chat": {"id": -1001, "type": "supergroup"},
                "text": "/settings",
            },
        })
        self.assertEqual(len(self.api.sent), 1)
        self.assertIn("Cleaner Settings", self.api.sent[0][1])

    async def test_cleanbots_removes_tracked_no_double_count(self):
        await self.db.upsert_chat(-1001, "supergroup", "G")
        await self.db.update_settings(-1001, mode="off")
        await self.router.handle_update({
            "update_id": 11,
            "message": {
                "message_id": 200,
                "chat": {"id": -1001, "type": "supergroup", "title": "G"},
                "from": {"id": 222, "is_bot": True, "username": "b"},
                "text": "hi",
                "date": int(time.time()),
            },
        })
        await self.router.handle_update({
            "update_id": 12,
            "message": {
                "message_id": 201,
                "chat": {"id": -1001, "type": "supergroup", "title": "G"},
                "from": {"id": 111, "is_bot": False},
                "text": "/cleanbots 50",
            },
        })
        await self.router.handle_update({
            "update_id": 13,
            "message": {
                "message_id": 202,
                "chat": {"id": -1001, "type": "supergroup", "title": "G"},
                "from": {"id": 111, "is_bot": False},
                "text": "/cleanbots 50",
            },
        })
        self.assertEqual((await self.db.get_chat_stats(-1001))["total_deleted"], 1)

    async def test_setlog_rejects_non_admin_target_chat(self):
        await self.db.upsert_chat(-1001, "supergroup", "G")
        self.api.get_chat_member.return_value = {"status": "member"}
        await self.router.handle_update({
            "update_id": 14,
            "message": {
                "message_id": 300,
                "chat": {"id": -1001, "type": "supergroup", "title": "G"},
                "from": {"id": 111, "is_bot": False},
                "text": "/setlog -100999",
            },
        })
        self.assertIsNone((await self.db.get_settings(-1001)).log_chat_id)

    async def test_dry_run_does_not_trigger_raid_alert(self):
        await self.db.upsert_chat(-1001, "supergroup", "G")
        await self.db.update_settings(-1001, mode="dry_run", raid_threshold=2, raid_window=10)
        for i in range(4):
            await self.router.handle_update({
                "update_id": 20 + i,
                "message": {
                    "message_id": 400 + i,
                    "chat": {"id": -1001, "type": "supergroup", "title": "G"},
                    "from": {"id": 222, "is_bot": True, "username": "b"},
                    "text": "msg",
                },
            })
        self.assertEqual((await self.db.get_settings(-1001)).raid_until, 0)
        self.assertEqual(len(self.api.sent), 0)

    async def test_staff_command_blocked_in_public_group(self):
        await self.router.handle_update({
            "update_id": 30,
            "message": {
                "message_id": 450,
                "chat": {"id": -1001, "type": "supergroup", "title": "Public"},
                "from": {"id": 999, "is_bot": False},
                "text": "/staff",
            },
        })
        self.assertIn("DM", self.api.sent[-1][1])

    async def test_transient_delete_error_defers_instead_of_dropping(self):
        from botcleaner.core.api import TelegramAPIError
        await self.db.upsert_chat(-1001, "supergroup", "G")
        await self.db.schedule_delete(-1001, 777, int(time.time()) - 5, bot_id=222, bot_name="@spam")
        self.api.delete_messages.side_effect = TelegramAPIError("deleteMessages", 429, "Too Many Requests", retry_after=15)
        deleted = await self.sched.flush_once()
        self.assertEqual(deleted, 0)
        self.assertEqual(await self.db.queue_depth(), 1)

    async def test_group_help_redirects_to_dm_and_deeplink_opens_rich_help(self):
        await self.router.handle_update({
            "update_id": 40,
            "message": {
                "message_id": 500,
                "chat": {"id": -1001, "type": "supergroup", "title": "G"},
                "from": {"id": 555, "is_bot": False},
                "text": "/help",
            },
        })
        self.assertIn("start=help", self.api.sent[-1][1])

        self.api.sent.clear()
        await self.router.handle_update({
            "update_id": 41,
            "message": {
                "message_id": 501,
                "chat": {"id": 555, "type": "private"},
                "from": {"id": 555, "is_bot": False},
                "text": "/start admin",
            },
        })
        self.assertIn("Group Admin", self.api.sent[-1][1])

    async def test_gc_admin_moderation_commands_and_admin_protection(self):
        await self.db.upsert_chat(-1001, "supergroup", "G")
        # Non-admin blocked from /ban
        await self.router.handle_update({
            "update_id": 50,
            "message": {
                "message_id": 600,
                "chat": {"id": -1001, "type": "supergroup"},
                "from": {"id": 555, "is_bot": False},
                "text": "/ban 333",
            },
        })
        self.api.ban_chat_member.assert_not_awaited()

        # Admin cannot mute another admin (111)
        await self.router.handle_update({
            "update_id": 51,
            "message": {
                "message_id": 601,
                "chat": {"id": -1001, "type": "supergroup"},
                "from": {"id": 111, "is_bot": False},
                "text": "/mute 111 10m",
            },
        })
        self.api.restrict_chat_member.assert_not_awaited()

        # Admin mutes regular user 333 for 2h
        await self.router.handle_update({
            "update_id": 52,
            "message": {
                "message_id": 602,
                "chat": {"id": -1001, "type": "supergroup"},
                "from": {"id": 111, "is_bot": False},
                "text": "/mute 333 2h",
            },
        })
        self.api.restrict_chat_member.assert_awaited_once()
        # Admin kicks user 333 -> ban + unban
        await self.router.handle_update({
            "update_id": 53,
            "message": {
                "message_id": 603,
                "chat": {"id": -1001, "type": "supergroup"},
                "from": {"id": 111, "is_bot": False},
                "text": "/kick 333",
            },
        })
        self.api.ban_chat_member.assert_awaited_once()
        self.api.unban_chat_member.assert_awaited_once()

        # /warns & /resetwarns
        await self.db.add_warn(-1001, 333, "anti_link")
        await self.router.handle_update({
            "update_id": 54,
            "message": {
                "message_id": 604,
                "chat": {"id": -1001, "type": "supergroup"},
                "from": {"id": 111, "is_bot": False},
                "text": "/warns 333",
            },
        })
        self.assertIn("1/3", self.api.sent[-1][1])
        await self.router.handle_update({
            "update_id": 55,
            "message": {
                "message_id": 605,
                "chat": {"id": -1001, "type": "supergroup"},
                "from": {"id": 111, "is_bot": False},
                "text": "/resetwarns 333",
            },
        })
        cnt, _ = await self.db.get_warns(-1001, 333)
        self.assertEqual(cnt, 0)

        # /reload forces cache refresh
        await self.router.handle_update({
            "update_id": 56,
            "message": {
                "message_id": 606,
                "chat": {"id": -1001, "type": "supergroup"},
                "from": {"id": 111, "is_bot": False},
                "text": "/reload",
            },
        })
        self.assertIn("Refreshed", self.api.sent[-1][1])

        # /mute rejects bad duration or <30s (no silent permanent mute)
        self.api.restrict_chat_member.reset_mock()
        await self.router.handle_update({
            "update_id": 57,
            "message": {
                "message_id": 607,
                "chat": {"id": -1001, "type": "supergroup"},
                "from": {"id": 111, "is_bot": False},
                "text": "/mute 333 10s",
            },
        })
        self.api.restrict_chat_member.assert_not_awaited()

        # Minimal admin without can_restrict_members blocked from /ban
        self.api.get_chat_member.return_value = {"status": "administrator", "can_delete_messages": True, "can_restrict_members": False}
        self.api.ban_chat_member.reset_mock()
        await self.router.handle_update({
            "update_id": 58,
            "message": {
                "message_id": 608,
                "chat": {"id": -1001, "type": "supergroup"},
                "from": {"id": 111, "is_bot": False},
                "text": "/ban 333",
            },
        })
        self.api.ban_chat_member.assert_not_awaited()

    async def test_small_caps_commands_and_group_staff_help_blocked(self):
        # Regression test: small_caps must be imported (/wl list, /stafflist)
        await self.router.handle_update({
            "update_id": 60,
            "message": {
                "message_id": 700,
                "chat": {"id": -1001, "type": "supergroup"},
                "from": {"id": 111, "is_bot": False},
                "text": "/wl list",
            },
        })
        self.assertIn("empty", self.api.sent[-1][1].lower())

        # Staff clicking help:staff in a public group must NOT expose Staff tab
        await self.router.handle_update({
            "update_id": 61,
            "callback_query": {
                "id": "cbs1",
                "from": {"id": 999, "is_bot": False},
                "data": "help:staff",
                "message": {"message_id": 10, "chat": {"id": -1001, "type": "supergroup"}},
            },
        })
        self.assertNotIn("Staff &amp; Maintenance", self.api.edited[-1][2])

        # /biowl add @promo strips @ cleanly
        norm = await self.db.add_filter_item(-1001, "bio_wl", "@PromoUser")
        self.assertEqual(norm, "promouser")
        self.assertTrue(await self.db.remove_filter_item(-1001, "bio_wl", "@PromoUser"))


if __name__ == "__main__":
    unittest.main()
