"""Cleaner plugin — settings, modes, timers, purge & cache reload."""

from __future__ import annotations

from botcleaner.core.plugin_loader import PluginRegistry

COMMANDS = ("settings", "panel", "modes", "mode", "timer", "cmdtimer", "cleanbots", "purge", "reload")


def setup(registry: PluginRegistry) -> None:
    # Core cleaner commands are wired in BotRouter; drop custom cleaner commands here.
    pass
