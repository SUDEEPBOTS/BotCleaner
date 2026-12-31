"""MockTransport tests for TelegramAPI: 429 retry, emoji fallback, 100-ID deleteMessages chunking."""

import json
import unittest

import httpx

from botcleaner.core.api import TelegramAPI, TelegramAPIError
from botcleaner.utils.emoji import button_styles_active, configure_emoji_mode, custom_emojis_active


class APITest(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        configure_emoji_mode("auto")

    async def test_delete_messages_chunks_by_100(self):
        calls = []

        def handler(request: httpx.Request) -> httpx.Response:
            body = json.loads(request.content.decode())
            calls.append((request.url.path, body))
            return httpx.Response(200, json={"ok": True, "result": True})

        client = httpx.AsyncClient(transport=httpx.MockTransport(handler))
        api = TelegramAPI("123:ABC", client=client)
        try:
            deleted = await api.delete_messages(-1001, list(range(1, 251)))
            self.assertEqual(deleted, 250)
            self.assertEqual(len(calls), 3)
            self.assertEqual(len(calls[0][1]["message_ids"]), 100)
            self.assertEqual(len(calls[1][1]["message_ids"]), 100)
            self.assertEqual(len(calls[2][1]["message_ids"]), 50)
        finally:
            await client.aclose()

    async def test_custom_emoji_fallback_retries_stripped(self):
        attempts = []

        def handler(request: httpx.Request) -> httpx.Response:
            body = json.loads(request.content.decode())
            attempts.append(body)
            if len(attempts) == 1:
                return httpx.Response(
                    400,
                    json={"ok": False, "error_code": 400, "description": "Bad Request: BUTTON_CUSTOM_EMOJI_INVALID"},
                )
            return httpx.Response(200, json={"ok": True, "result": {"message_id": 9}})

        client = httpx.AsyncClient(transport=httpx.MockTransport(handler))
        api = TelegramAPI("123:ABC", client=client)
        try:
            res = await api.send_message(
                1,
                '<tg-emoji emoji-id="6066465456754009142">🤖</tg-emoji> Hello',
                reply_markup={"inline_keyboard": [[{"text": "OK", "callback_data": "x", "icon_custom_emoji_id": "123", "style": "primary"}]]},
            )
            self.assertEqual(res["message_id"], 9)
            self.assertEqual(len(attempts), 2)
            self.assertNotIn("<tg-emoji", attempts[1]["text"])
            self.assertNotIn("icon_custom_emoji_id", attempts[1]["reply_markup"]["inline_keyboard"][0][0])
            self.assertNotIn("style", attempts[1]["reply_markup"]["inline_keyboard"][0][0])
            self.assertFalse(custom_emojis_active())
        finally:
            await client.aclose()

    async def test_rate_limit_retries_and_tracks_metric(self):
        count = 0

        def handler(request: httpx.Request) -> httpx.Response:
            nonlocal count
            count += 1
            if count == 1:
                return httpx.Response(
                    429,
                    json={"ok": False, "error_code": 429, "description": "Too Many Requests", "parameters": {"retry_after": 1}},
                )
            return httpx.Response(200, json={"ok": True, "result": {"id": 100, "username": "clean_bot"}})

        client = httpx.AsyncClient(transport=httpx.MockTransport(handler))
        api = TelegramAPI("123:ABC", client=client)
        try:
            me = await api.get_me()
            self.assertEqual(me["id"], 100)
            self.assertEqual(api.metrics.rate_limits, 1)
        finally:
            await client.aclose()

    async def test_token_redacted_in_error(self):
        def handler(request: httpx.Request) -> httpx.Response:
            return httpx.Response(
                401,
                json={"ok": False, "error_code": 401, "description": "bad token 123:SUPERSECRET"},
            )

        client = httpx.AsyncClient(transport=httpx.MockTransport(handler))
        api = TelegramAPI("123:SUPERSECRET", client=client)
        try:
            with self.assertRaises(Exception) as ctx:
                await api.get_me()
            self.assertNotIn("SUPERSECRET", str(ctx.exception))
        finally:
            await client.aclose()

    async def test_missing_rights_not_permanent_chat_error(self):
        err = TelegramAPIError("deleteMessages", 400, "Bad Request: not enough rights to delete messages")
        self.assertFalse(err.is_permanent_chat_error)
        self.assertTrue(err.is_missing_rights_error)

    async def test_button_style_error_does_not_disable_custom_emojis(self):
        attempts = []

        def handler(request: httpx.Request) -> httpx.Response:
            attempts.append(json.loads(request.content.decode()))
            if len(attempts) == 1:
                return httpx.Response(400, json={"ok": False, "error_code": 400, "description": "Bad Request: BUTTON_STYLE_INVALID"})
            return httpx.Response(200, json={"ok": True, "result": {"message_id": 11}})

        client = httpx.AsyncClient(transport=httpx.MockTransport(handler))
        api = TelegramAPI("123:ABC", client=client)
        try:
            res = await api.send_message(
                1,
                "Hi",
                reply_markup={"inline_keyboard": [[{"text": "OK", "callback_data": "x", "style": "primary"}]]},
            )
            self.assertEqual(res["message_id"], 11)
            self.assertTrue(custom_emojis_active())
            self.assertFalse(button_styles_active())
        finally:
            await client.aclose()


if __name__ == "__main__":
    unittest.main()
