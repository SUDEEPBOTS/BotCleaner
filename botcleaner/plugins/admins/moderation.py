"""Group admin moderation plugin — mute, unmute, ban, unban, kick, warns, resetwarns, del."""

from __future__ import annotations

from botcleaner.core.plugin_loader import PluginRegistry

COMMANDS = ("mute", "unmute", "ban", "unban", "kick", "warns", "resetwarns", "del")


def setup(registry: PluginRegistry) -> None:
    pass
