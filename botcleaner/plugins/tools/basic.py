from __future__ import annotations

from botcleaner.core.plugin_loader import CommandContext, PluginRegistry
from botcleaner.utils.emoji import pe

COMMANDS = ("start", "help", "ping", "stats", "diag", "id", "chatid")


def setup(registry: PluginRegistry) -> None:
    @registry.command("id", "chatid", description="Show current chat ID and user ID")
    async def id_cmd(ctx: CommandContext) -> None:
        caller_id = ctx.sender_chat_id if ctx.sender_chat_id else ctx.user_id
        lines = [
            f"{pe('INFO')} <b>ID Info</b>",
            f"• Chat ID: <code>{ctx.chat_id}</code>",
            f"• Your ID: <code>{caller_id}</code>",
        ]
        rep = ctx.message.get("reply_to_message")
        if isinstance(rep, dict) and not (rep.get("forum_topic_created") or rep.get("forum_topic_edited")):
            r_sc = (rep.get("sender_chat") or {}).get("id")
            r_u = (rep.get("from") or {}).get("id")
            rid = r_sc or r_u
            if rid:
                lines.append(f"• Replied ID: <code>{rid}</code>")
        await ctx.reply("\n".join(lines), ttl=(30 if ctx.is_group else 0))

    @registry.command("plugins", description="List auto-loaded plugins & custom commands", staff_only=True)
    async def plugins_cmd(ctx: CommandContext) -> None:
        loaded = ctx.router.plugins.loaded_plugins
        failed = ctx.router.plugins.failed_plugins
        lines = [f"<b>Loaded Plugins ({len(loaded)})</b>"]
        for name in loaded:
            lines.append(f"▸ <code>{name}</code>")
        if failed:
            lines.append(f"\n<b>Failed ({len(failed)})</b>")
            for name, err in failed:
                lines.append(f"▸ <code>{name}</code> — {err[:80]}")
        await ctx.reply("\n".join(lines), ttl=(45 if ctx.is_group else 0))
