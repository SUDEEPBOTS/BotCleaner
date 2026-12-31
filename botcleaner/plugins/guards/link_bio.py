"""Guards plugin — Link, Bot Spam-Link & Bio protection controls."""

from __future__ import annotations

from botcleaner.core.plugin_loader import PluginRegistry

COMMANDS = ("guards", "link", "linkaction", "linkwl", "bio", "bioaction", "biowl", "biokw", "warnlimit")


def setup(registry: PluginRegistry) -> None:
    pass
