"""Durable customer and staff chat storage."""

from .errors import ChatError
from .store import ChatStore

__all__ = ["ChatError", "ChatStore"]
