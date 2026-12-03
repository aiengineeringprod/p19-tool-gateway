from app.config import DEFAULT_TENANT_TOOLS, Settings
from app.contracts import Principal, ToolCallRequest

OPERATOR_KEY = "test-operator-key-0123456789abcdefghij"
VIEWER_KEY = "test-viewer-key-0123456789abcdefghijk"
PARTNER_KEY = "test-partner-key-0123456789abcdefghijk"
OPERATOR = Principal(tenant_id="learning-lab", caller_id="local-engineer", role="operator")
VIEWER = Principal(tenant_id="learning-lab", caller_id="support-viewer", role="viewer")
PARTNER = Principal(tenant_id="partner-tenant", caller_id="partner-agent", role="viewer")
AUTH_KEYS = {OPERATOR_KEY: OPERATOR, VIEWER_KEY: VIEWER, PARTNER_KEY: PARTNER}


def make_settings(**changes) -> Settings:
    values = {
        "database_url": "postgresql+asyncpg://unused",
        "auth_keys": AUTH_KEYS,
        "tenant_tools": {k: frozenset(v) for k, v in DEFAULT_TENANT_TOOLS.items()},
        "backoff_base_seconds": 0.01,
        "backoff_cap_seconds": 0.02,
    }
    values.update(changes)
    return Settings(**values)


def make_request(principal: Principal = OPERATOR, **changes) -> ToolCallRequest:
    values = {
        "tool": "lookup_order",
        "arguments": {"order_id": "ORD-1001"},
        "tenant_id": principal.tenant_id,
        "caller_id": principal.caller_id,
        "purpose": "Support agent checks an order",
        "deadline_seconds": 1.0,
        "max_retries": 1,
    }
    values.update(changes)
    return ToolCallRequest(**values)
