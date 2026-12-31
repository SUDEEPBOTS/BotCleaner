"""Tests for Link/Spam-Link detector, Bio detector, Rich Messages, and fallback."""

import json
import unittest
from unittest.mock import AsyncMock

import httpx

from botcleaner.core.api import TelegramAPI
from botcleaner.core.bio import BioFetcher
from botcleaner.core.cleaner import CleanerScheduler
from botcleaner.config import Config
from botcleaner.core.db import Database, MaintenanceState
from botcleaner.utils.emoji import configure_emoji_mode, configure_rich_mode, rich_messages_active, rich_to_plain_html
from botcleaner.core.filters import scan_bio, scan_message_links
from botcleaner.core.router import BotRouter
from botcleaner.utils.ui import start_card


class FiltersTest(unittest.TestCase):
    def test_detects_urls_invites_shorteners_hidden_and_obfuscated_links(self):
        # Standard URL
        self.assertEqual(scan_message_links({"text": "visit https://evil.example"}).kind, "link")
        # Telegram invite link
        self.assertEqual(scan_message_links({"text": "join t.me/+AbCdEf123"}).kind, "invite")
        # Shortener
        self.assertEqual(scan_message_links({"text": "https://bit.ly/free"}).kind, "shortener")
        # Bot ?start= spam link
        self.assertEqual(scan_message_links({"text": "https://t.me/airdrop_bot?start=ref9"}).kind, "spam_link")
        # Obfuscated spacing / brackets / zero-width
        self.assertEqual(scan_message_links({"text": "t . me / +xyz"}).kind, "invite")
        self.assertEqual(scan_message_links({"text": "spam[.]xyz/deal"}).kind, "link")
        # Hidden text_link entity
        hidden = {
            "text": "click here",
            "entities": [{"type": "text_link", "offset": 0, "length": 10, "url": "https://scam.xyz"}],
        }
        self.assertEqual(scan_message_links(hidden).kind, "link")
        # Inline button URL sent by spam bot
        btn_msg = {"text": "offer", "reply_markup": {"inline_keyboard": [[{"text": "Claim", "url": "https://bit.ly/x"}]]}}
        self.assertEqual(scan_message_links(btn_msg).kind, "shortener")
        # Whitelisted domain allowed
        self.assertIsNone(scan_message_links({"text": "https://www.youtube.com/watch?v=1"}, allowed_domains=["youtube.com"]))

    def test_bio_detector(self):
        self.assertEqual(scan_bio("DM @promo_channel").kind, "bio_link")
        self.assertEqual(scan_bio("Join https://t.me/+secret").kind, "bio_invite")
        self.assertEqual(scan_bio("Best casino offers", banned_keywords=["casino"]).kind, "bio_keyword")
        self.assertIsNone(scan_bio("Music lover | Delhi"))
        self.assertIsNone(scan_bio("Check https://github.com/sudeep", allowed_domains=["github.com"]))

    def test_uppercase_scheme_invites_filenames_and_redos_safety(self):
        import time
        # Uppercase scheme handled properly
        self.assertEqual(scan_message_links({"text": "HTTPS://BIT.LY/abc"}).kind, "shortener")
        self.assertIsNone(scan_message_links({"text": "HTTPS://YOUTUBE.COM/watch?v=1"}, allowed_domains=["youtube.com"]))
        # tg://join?invite= and invite priority over allowlisted t.me
        self.assertEqual(scan_message_links({"text": "tg://join?invite=abc123"}).kind, "invite")
        self.assertEqual(scan_message_links({"text": "https://t.me/+secret"}, allowed_domains=["t.me"]).kind, "invite")
        # Common words/filenames do NOT false-positive
        self.assertIsNone(scan_message_links({"text": "edit index.pro and main.app or go.live"}))
        # Adversarial ReDoS payloads complete in milliseconds
        t0 = time.monotonic()
        scan_message_links({"text": " " * 50000 + "a." * 15000})
        self.assertLess(time.monotonic() - t0, 0.25)


class RichMessageAndBioRouterTest(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        configure_emoji_mode("auto")
        configure_rich_mode("auto")

    async def test_start_card_has_collapsible_details_and_colored_tg_buttons(self):
        cfg = Config(bot_token="1:X")
        rich, fb = start_card("clean_bot", cfg, MaintenanceState(), is_group=False)
        self.assertIn("<details>", rich)
        self.assertIn("<summary>", rich)
        self.assertIn("<tg-button", rich)
        self.assertIn('style="success"', rich)
        self.assertIn('style="primary"', rich)
        self.assertIn("<tg-emoji emoji-id=", rich)
        plain = rich_to_plain_html(rich)
        self.assertIn("<blockquote expandable>", plain)
        self.assertNotIn("<tg-button", plain)
        self.assertTrue(fb["inline_keyboard"])

    async def test_send_rich_message_falls_back_cleanly(self):
        calls = []

        def handler(request: httpx.Request) -> httpx.Response:
            calls.append((request.url.path, json.loads(request.content.decode())))
            if request.url.path.endswith("/sendRichMessage"):
                return httpx.Response(404, json={"ok": False, "error_code": 404, "description": "Not Found: method sendRichMessage not found"})
            return httpx.Response(200, json={"ok": True, "result": {"message_id": 42}})

        client = httpx.AsyncClient(transport=httpx.MockTransport(handler))
        api = TelegramAPI("123:ABC", client=client)
        try:
            res = await api.send_rich_message(
                1,
                '<h3>Hi</h3><details><summary>More</summary>Info</details><p><tg-button type="callback_data" style="success" data="ok">Go</tg-button></p>',
                fallback_reply_markup={"inline_keyboard": [[{"text": "Go", "callback_data": "ok"}]]},
            )
            self.assertEqual(res["message_id"], 42)
            self.assertEqual(len(calls), 2)
            self.assertTrue(calls[1][0].endswith("/sendMessage"))
            self.assertFalse(rich_messages_active())
        finally:
            await client.aclose()

    async def test_bio_and_bot_spam_link_enforcement_with_warn_escalation(self):
        db = Database(":memory:")
        api = AsyncMock()
        api.metrics = type("M", (), {"requests": 0, "errors": 0, "rate_limits": 0, "last_rtt_ms": 1.0})()
        sent = []
        restricted = []

        async def _send(chat_id, text, **kw):
            sent.append((chat_id, text))
            return {"message_id": 800 + len(sent)}

        async def _restrict(chat_id, uid, **kw):
            restricted.append((chat_id, uid))
            return True

        api.send_message.side_effect = _send
        api.restrict_chat_member.side_effect = _restrict
        api.get_chat_administrators.return_value = [{"user": {"id": 111}}]
        api.get_chat.return_value = {"id": 333, "bio": "Free crypto t.me/+scam"}

        bio = BioFetcher(api, backend="botapi", cache_ttl=300)
        await bio.start()
        sched = CleanerScheduler(api, db, interval=1.0)
        cfg = Config(bot_token="1:T", owner_ids=frozenset({999}))
        router = BotRouter(api, db, cfg, sched, bot_id=100, bot_username="clean_bot", bio_fetcher=bio)

        try:
            await db.upsert_chat(-1001, "supergroup", "G")
            await db.update_settings(-1001, anti_link=True, anti_bio_link=True, bio_action="warn", warn_limit=2)

            # Bot sends spam link -> queued for instant delete even if mode=off
            await db.update_settings(-1001, mode="off")
            await router.handle_update({
                "update_id": 1,
                "message": {
                    "message_id": 10,
                    "chat": {"id": -1001, "type": "supergroup"},
                    "from": {"id": 222, "is_bot": True, "username": "spambot"},
                    "text": "Claim airdrop https://bit.ly/scam",
                },
            })
            # Spam message queued for instant delete + auto-clean notice scheduled (ttl=18)
            due_ids = [r["message_id"] for r in await db.fetch_due_deletes(now_ts=10**12)]
            self.assertIn(10, due_ids)

            # Human user with invite link in bio triggers warn 1, then mute on warn 2
            for i in range(2):
                await router.handle_update({
                    "update_id": 10 + i,
                    "message": {
                        "message_id": 20 + i,
                        "chat": {"id": -1001, "type": "supergroup"},
                        "from": {"id": 333, "is_bot": False, "first_name": "Promo"},
                        "text": "hello everyone",
                    },
                })
            self.assertEqual(len(restricted), 1)
            self.assertEqual(restricted[0], (-1001, 333))
            # Bio API called only ONCE thanks to TTL cache
            self.assertEqual(api.get_chat.await_count, 1)
        finally:
            db.close()


if __name__ == "__main__":
    unittest.main()
