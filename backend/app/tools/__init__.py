"""Tool registry. Add one adapter file per tool and register it here."""

from .base import ToolAdapter
from .create_ticket import CreateTicket
from .lookup_order import LookupOrder
from .search_kb import SearchKnowledgeBase

REGISTRY: dict[str, ToolAdapter] = {
    adapter.name: adapter for adapter in (LookupOrder(), SearchKnowledgeBase(), CreateTicket())
}

__all__ = ["REGISTRY", "ToolAdapter"]
