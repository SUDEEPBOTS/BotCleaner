"""Web server exports (GET/HEAD /health & /metrics)."""

from .health import HealthServer

__all__ = ["HealthServer"]
