import asyncio
from collections.abc import Awaitable

from app.memory_store import MemoryStore
from app.tools import REGISTRY
from app.tools.base import ToolContext, ToolOutput


def ctx(tenant="learning-lab", key="key-1", store=None) -> ToolContext:
    return ToolContext(
        tenant_id=tenant,
        caller_id="eng",
        idempotency_key=key,
        attempt=1,
        simulate="none",
        store=store or MemoryStore(),
    )


def run(coro: Awaitable[ToolOutput]) -> ToolOutput:
    return asyncio.run(coro)


def test_definitions_declare_read_and_write_annotations():
    assert REGISTRY["lookup_order"].definition()["annotations"]["readOnlyHint"] is True
    assert REGISTRY["create_ticket"].definition()["annotations"]["readOnlyHint"] is False


def test_lookup_returns_minimised_fields_only():
    output = run(REGISTRY["lookup_order"].execute({"order_id": "ORD-1001"}, ctx()))
    assert output.structured["found"] is True
    assert set(output.structured) == {
        "found",
        "order_id",
        "status",
        "total",
        "currency",
        "item_count",
    }
    assert "@" not in output.text and "street" not in str(output.structured)


def test_lookup_is_tenant_scoped():
    output = run(REGISTRY["lookup_order"].execute({"order_id": "ORD-2001"}, ctx(tenant="learning-lab")))
    assert output.structured["found"] is False


def test_search_marks_results_as_untrusted():
    output = run(REGISTRY["search_kb"].execute({"query": "refund"}, ctx()))
    assert output.structured["trust"] == "untrusted"
    assert output.text.startswith('<untrusted_content source="knowledge_base">')


def test_search_without_matches_says_so():
    output = run(REGISTRY["search_kb"].execute({"query": "zzzqqq"}, ctx()))
    assert "No articles matched" in output.text


def test_create_ticket_is_idempotent_per_key():
    store = MemoryStore()
    first = run(REGISTRY["create_ticket"].execute({"title": "Printer on fire"}, ctx(key="k1", store=store)))
    second = run(REGISTRY["create_ticket"].execute({"title": "Printer on fire"}, ctx(key="k1", store=store)))
    assert first.structured["created"] is True
    assert second.structured["created"] is False
    assert first.structured["ticket_id"] == second.structured["ticket_id"]
    assert len(store.side_effects) == 1
