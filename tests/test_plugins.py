"""Tests for auto-discovering plugin loader & custom drop-in plugins."""

import pathlib
import tempfile
import unittest
from unittest.mock import AsyncMock

from botcleaner.config import Config
from botcleaner.core.cleaner import CleanerScheduler
from botcleaner.core.db import Database
from botcleaner.core.plugin_loader import PluginRegistry
from botcleaner.core.router import BotRouter


class PluginLoaderTest(unittest.IsolatedAsyncioTestCase):
    async def test_loads_builtin_package_plugins(self):
        reg = PluginRegistry()
        loaded = reg.load_package_plugins("botcleaner.plugins")
        self.assertGreaterEqual(len(loaded), 6)
        self.assertEqual(len(reg.failed_plugins), 0)
        self.assertIn("plugins", reg.commands)

    async def test_custom_dropin_plugin_and_broken_plugin_isolation(self):
        with tempfile.TemporaryDirectory() as td:
            p_good = pathlib.Path(td) / "hello_custom.py"
            p_good.write_text(
                "def setup(registry):\n"
                "    @registry.command('greet', description='Custom greet')\n"
                "    async def greet_cmd(ctx):\n"
                "        await ctx.reply('custom_ok:' + ' '.join(ctx.args))\n"
                "    @registry.callback('cust:')\n"
                "    async def greet_cb(ctx):\n"
                "        await ctx.answer('cb_ok')\n",
                encoding="utf-8",
            )
            p_bad = pathlib.Path(td) / "broken_plugin.py"
            p_bad.write_text("raise RuntimeError('boom')\n", encoding="utf-8")

            reg = PluginRegistry()
            reg.load_directory(td)
            self.assertIn("hello_custom.py", reg.loaded_plugins)
            self.assertEqual(len(reg.failed_plugins), 1)

            db = Database(":memory:")
            api = AsyncMock()
            api.metrics = type("M", (), {"requests": 0, "errors": 0, "rate_limits": 0, "last_rtt_ms": 1.0})()
            sent = []
            answers = []

            async def _send(chat_id, text, **kw):
                sent.append((chat_id, text))
                return {"message_id": 1}

            async def _ans(cb_id, text=None, **kw):
                answers.append(text)
                return True

            api.send_message.side_effect = _send
            api.answer_callback_query.side_effect = _ans
            sched = CleanerScheduler(api, db, interval=1.0)
            router = BotRouter(
                api, db, Config(bot_token="1:X", owner_ids=frozenset({9})), sched,
                bot_id=100, bot_username="clean_bot", plugins=reg,
            )
            try:
                await router.handle_update({
                    "update_id": 1,
                    "message": {
                        "message_id": 1,
                        "chat": {"id": 9, "type": "private"},
                        "from": {"id": 9, "is_bot": False},
                        "text": "/greet world",
                    },
                })
                self.assertEqual(sent[-1][1], "custom_ok:world")

                await router.handle_update({
                    "update_id": 2,
                    "callback_query": {
                        "id": "cb9",
                        "from": {"id": 9, "is_bot": False},
                        "data": "cust:ping",
                        "message": {"message_id": 1, "chat": {"id": 9, "type": "private"}},
                    },
                })
                self.assertEqual(answers[-1], "cb_ok")
            finally:
                db.close()


if __name__ == "__main__":
    unittest.main()
