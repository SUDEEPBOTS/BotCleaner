"""Tools plugin — documents & exposes auto-loaded utility commands (/start, /help, /ping, /stats, /diag)."""

from __future__ import annotations

from botcleaner.core.plugin_loader import CommandContext, PluginRegistry

COMMANDS = ("start", "help", "ping", "stats", "diag")


def setup(registry: PluginRegistry) -> None:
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
