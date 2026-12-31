"""Unit tests for all 12 modes, bot-to-bot logic, exemptions, night window, and raid detection."""

import datetime as dt
import unittest

from botcleaner.config import parse_ascii_int
from botcleaner.core.db import ChatSettings
from botcleaner.utils.emoji import VERIFIED_EMOJIS
from botcleaner.core.modes import MODE_KEYS, RaidTracker, evaluate_message, extract_command, is_in_night_window


def _bot_msg(msg_id=1, bot_id=200, uname="spam_bot", text="hello", **extra):
    m = {
        "message_id": msg_id,
        "chat": {"id": -1001, "type": "supergroup"},
        "from": {"id": bot_id, "is_bot": True, "username": uname, "first_name": uname},
        "text": text,
    }
    m.update(extra)
    return m


def _user_msg(msg_id=2, uid=999, text="/play song", **extra):
    m = {
        "message_id": msg_id,
        "chat": {"id": -1001, "type": "supergroup"},
        "from": {"id": uid, "is_bot": False, "first_name": "Alice"},
        "text": text,
    }
    m.update(extra)
    return m


class ModesTest(unittest.TestCase):
    def test_twelve_modes_registered(self):
        self.assertEqual(len(MODE_KEYS), 12)

    def test_never_deletes_self(self):
        s = ChatSettings(chat_id=-1001, mode="strict")
        d = evaluate_message(_bot_msg(bot_id=100), s, self_bot_id=100)
        self.assertEqual(d.action, "keep")
        self.assertEqual(d.reason, "self_message")

    def test_off_keeps_everything(self):
        s = ChatSettings(chat_id=-1001, mode="off")
        self.assertEqual(evaluate_message(_bot_msg(), s, self_bot_id=100).action, "keep")
        self.assertEqual(evaluate_message(_user_msg(), s, self_bot_id=100).action, "keep")

    def test_standard_cleans_bot_and_command(self):
        s = ChatSettings(chat_id=-1001, mode="standard", bot_delay=30, cmd_delay=15)
        dbot = evaluate_message(_bot_msg(), s, self_bot_id=100)
        self.assertEqual((dbot.action, dbot.delay), ("delete", 30))
        dcmd = evaluate_message(_user_msg(), s, self_bot_id=100)
        self.assertEqual((dcmd.action, dcmd.delay), ("delete", 15))
        dtxt = evaluate_message(_user_msg(text="just chatting"), s, self_bot_id=100)
        self.assertEqual(dtxt.action, "keep")

    def test_instant_zero_delay(self):
        s = ChatSettings(chat_id=-1001, mode="instant")
        d = evaluate_message(_bot_msg(), s, self_bot_id=100)
        self.assertEqual((d.action, d.delay), ("delete", 0))

    def test_whitelist_and_blacklist(self):
        s = ChatSettings(chat_id=-1001, mode="whitelist_only")
        self.assertEqual(evaluate_message(_bot_msg(uname="music_bot"), s, self_bot_id=100, whitelist=["@music_bot"]).action, "keep")
        self.assertEqual(evaluate_message(_bot_msg(uname="other_bot"), s, self_bot_id=100, whitelist=["music_bot"]).action, "delete")

        s2 = ChatSettings(chat_id=-1001, mode="blacklist_only")
        self.assertEqual(evaluate_message(_bot_msg(bot_id=555), s2, self_bot_id=100, blacklist=["555"]).action, "delete")
        self.assertEqual(evaluate_message(_bot_msg(bot_id=666), s2, self_bot_id=100, blacklist=["555"]).action, "keep")

    def test_inline_via_bot(self):
        m = _user_msg(text="gif", via_bot={"id": 777, "is_bot": True, "username": "gif"})
        s = ChatSettings(chat_id=-1001, mode="inline")
        d = evaluate_message(m, s, self_bot_id=100)
        self.assertEqual((d.action, d.delay, d.category), ("delete", 0, "inline"))
        # Plain bot message kept in inline-only mode
        self.assertEqual(evaluate_message(_bot_msg(), s, self_bot_id=100).action, "keep")

    def test_silent_media(self):
        s = ChatSettings(chat_id=-1001, mode="silent_media")
        self.assertEqual(evaluate_message(_bot_msg(text="text only"), s, self_bot_id=100).action, "keep")
        d = evaluate_message(_bot_msg(photo=[{"file_id": "x"}]), s, self_bot_id=100)
        self.assertEqual((d.action, d.delay), ("delete", 0))

    def test_commands_mode_and_cmd_whitelist(self):
        s = ChatSettings(chat_id=-1001, mode="commands", bot_delay=20, cmd_delay=10)
        self.assertEqual(evaluate_message(_user_msg(text="/rules"), s, self_bot_id=100, cmd_whitelist=["rules"]).action, "keep")
        self.assertEqual(evaluate_message(_user_msg(text="/play abc"), s, self_bot_id=100, cmd_whitelist=["rules"]).action, "delete")
        # Bot reply to a command is deleted
        bot_reply = _bot_msg(reply_to_message=_user_msg(text="/play abc"))
        self.assertEqual(evaluate_message(bot_reply, s, self_bot_id=100).action, "delete")
        # Unsolicited bot message kept in commands mode
        self.assertEqual(evaluate_message(_bot_msg(), s, self_bot_id=100).action, "keep")

    def test_keep_reply_to_admin(self):
        s = ChatSettings(chat_id=-1001, mode="standard", keep_reply_to_admin=True)
        reply = _bot_msg(reply_to_message=_user_msg(uid=42, text="hi"))
        self.assertEqual(evaluate_message(reply, s, self_bot_id=100, admin_ids={42}).action, "keep")
        self.assertEqual(evaluate_message(reply, s, self_bot_id=100, admin_ids={99}).action, "delete")

    def test_night_window_wraparound(self):
        s = ChatSettings(chat_id=-1001, mode="night", night_start=23, night_end=7, night_tz_offset=0)
        self.assertTrue(is_in_night_window(s, now_utc=dt.datetime(2026, 12, 31, 23, 30, tzinfo=dt.timezone.utc)))
        self.assertTrue(is_in_night_window(s, now_utc=dt.datetime(2026, 12, 31, 3, 0, tzinfo=dt.timezone.utc)))
        self.assertFalse(is_in_night_window(s, now_utc=dt.datetime(2026, 12, 31, 12, 0, tzinfo=dt.timezone.utc)))

    def test_raid_trigger(self):
        tracker = RaidTracker()
        s = ChatSettings(chat_id=-1001, mode="standard", bot_delay=30, raid_enabled=True, raid_threshold=3, raid_window=10)
        d1 = evaluate_message(_bot_msg(1), s, self_bot_id=100, raid_tracker=tracker)
        d2 = evaluate_message(_bot_msg(2), s, self_bot_id=100, raid_tracker=tracker)
        d3 = evaluate_message(_bot_msg(3), s, self_bot_id=100, raid_tracker=tracker)
        self.assertFalse(d1.trigger_raid)
        self.assertFalse(d2.trigger_raid)
        self.assertTrue(d3.trigger_raid)
        self.assertEqual(d3.delay, 0)

    def test_dry_run_never_deletes(self):
        s = ChatSettings(chat_id=-1001, mode="dry_run")
        d = evaluate_message(_bot_msg(), s, self_bot_id=100)
        self.assertEqual(d.action, "dry_run")

    def test_auto_forward_and_system_exempt(self):
        s = ChatSettings(chat_id=-1001, mode="strict")
        fwd = _bot_msg(bot_id=777000, is_automatic_forward=True)
        self.assertEqual(evaluate_message(fwd, s, self_bot_id=100).action, "keep")

    def test_extract_command_rejects_numeric_and_stop_emoji_present(self):
        self.assertIsNone(extract_command({"text": "/2026"}))
        self.assertEqual(extract_command({"text": "/cleanbots@my_bot 10"}), "cleanbots")
        self.assertIn("STOP", VERIFIED_EMOJIS)
        self.assertIsNone(parse_ascii_int("---1"))
        self.assertIsNone(parse_ascii_int("²"))
        self.assertEqual(parse_ascii_int("-100123"), -100123)

    def test_multi_bot_raid_aggregate_detection(self):
        tracker = RaidTracker()
        s = ChatSettings(chat_id=-1001, mode="standard", raid_enabled=True, raid_threshold=3, raid_window=10)
        triggered = False
        for i in range(6):
            d = evaluate_message(_bot_msg(i, bot_id=300 + i), s, self_bot_id=100, raid_tracker=tracker)
            triggered = triggered or d.trigger_raid
        self.assertTrue(triggered)


if __name__ == "__main__":
    unittest.main()
