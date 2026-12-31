"""Staff & owner plugin — staff console, maintenance, notice, broadcast, bans, audit."""

from __future__ import annotations

from botcleaner.core.plugin_loader import PluginRegistry

COMMANDS = (
    "staff", "gstats", "maintenance", "notice", "broadcast", "announce",
    "gban", "gunban", "staffadd", "staffrm", "stafflist", "chatinfo", "audit",
)


def setup(registry: PluginRegistry) -> None:
    pass
