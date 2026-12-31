"""Cleaner lists plugin — bot whitelist/blacklist, command exemptions, log chat, night & raid."""

from __future__ import annotations

from botcleaner.core.plugin_loader import PluginRegistry

COMMANDS = ("wl", "bl", "cmdwl", "setlog", "clearlog", "night", "raid")


def setup(registry: PluginRegistry) -> None:
    pass
