import pytest
from mcp.types import CallToolResult, Tool
from pydantic import ValidationError

from app.contracts import McpToolResult, TextContent, ToolCallRequest
from app.tools import REGISTRY

from ..helpers import make_request


def test_request_rejects_unknown_fields():
    with pytest.raises(ValidationError):
        ToolCallRequest(tool="lookup_order", tenant_id="a", caller_id="b", purpose="long enough", tenant="other")


@pytest.mark.parametrize("name", ["", "Lookup", "1tool", "drop table", "a" * 65])
def test_tool_name_pattern_rejects_bad_names(name):
    with pytest.raises(ValidationError):
        make_request(tool=name)


@pytest.mark.parametrize("retries", [-1, 3])
def test_retry_bounds_are_enforced(retries):
    with pytest.raises(ValidationError):
        make_request(max_retries=retries)


@pytest.mark.parametrize("deadline", [0, 11])
def test_deadline_bounds_are_enforced(deadline):
    with pytest.raises(ValidationError):
        make_request(deadline_seconds=deadline)


def test_fingerprint_is_stable_and_payload_sensitive():
    first = make_request()
    assert first.fingerprint() == make_request().fingerprint()
    assert first.fingerprint() != make_request(arguments={"order_id": "ORD-1002"}).fingerprint()


def test_tool_definitions_are_valid_mcp_tools():
    for adapter in REGISTRY.values():
        tool = Tool.model_validate(adapter.definition())
        assert tool.name == adapter.name
        assert tool.inputSchema["type"] == "object"


def test_results_are_valid_mcp_call_tool_results():
    result = McpToolResult(
        content=[TextContent(text="Order ORD-1001 is shipped.")],
        structuredContent={"found": True},
        isError=False,
    )
    parsed = CallToolResult.model_validate(result.model_dump())
    assert parsed.isError is False
    assert parsed.content[0].text.startswith("Order")
