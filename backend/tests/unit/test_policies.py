import pytest

from app.config import DEFAULT_TENANT_TOOLS
from app.gateway.policy_allowlist import AllowPolicy
from app.gateway.policy_payload import check_payload, nesting_depth
from app.gateway.policy_ratelimit import RateLimiter
from app.gateway.policy_redaction import redact_text, redact_value
from app.gateway.policy_schema import validate_arguments
from app.gateway.policy_timeout import RetryPolicy, clamp_deadline
from app.tools import REGISTRY

from ..helpers import OPERATOR, PARTNER, VIEWER

POLICY = AllowPolicy("test", {k: frozenset(v) for k, v in DEFAULT_TENANT_TOOLS.items()})


@pytest.mark.parametrize(
    ("principal", "tool", "action", "allowed", "code"),
    [
        (OPERATOR, "create_ticket", "write", True, None),
        (OPERATOR, "lookup_order", "read", True, None),
        (VIEWER, "create_ticket", "write", False, "TOOL_NOT_ALLOWED"),
        (VIEWER, "lookup_order", "read", True, None),
        (PARTNER, "create_ticket", "write", False, "TOOL_NOT_ALLOWED"),
        (PARTNER, "search_kb", "read", True, None),
        (OPERATOR, "delete_account", None, False, "TOOL_NOT_ALLOWED"),
    ],
)
def test_allowlist_is_deny_by_default(principal, tool, action, allowed, code):
    verdict = POLICY.decide(principal, tool, action)
    assert verdict.allowed is allowed
    assert verdict.code == code


def test_unknown_tenant_is_denied():
    stranger = OPERATOR.model_copy(update={"tenant_id": "unknown-tenant"})
    assert POLICY.decide(stranger, "lookup_order", "read").allowed is False


def test_schema_accepts_valid_arguments():
    assert validate_arguments(REGISTRY["lookup_order"].input_schema, {"order_id": "ORD-1001"}) == []


@pytest.mark.parametrize(
    "arguments",
    [
        {},
        {"order_id": "ORD-1"},
        {"order_id": "ORD-1001", "tenant_id": "other"},
        {"order_id": 1001},
    ],
)
def test_schema_rejects_invalid_arguments(arguments):
    assert validate_arguments(REGISTRY["lookup_order"].input_schema, arguments)


def test_schema_errors_do_not_echo_values():
    problems = validate_arguments(REGISTRY["lookup_order"].input_schema, {"order_id": "ORD-1001'; DROP TABLE x"})
    assert problems
    assert all("DROP" not in problem for problem in problems)


def test_payload_size_boundary():
    small = {"query": "x" * 100}
    assert check_payload(small, max_bytes=8192, max_depth=6).allowed
    big = {"query": "x" * 9000}
    verdict = check_payload(big, max_bytes=8192, max_depth=6)
    assert not verdict.allowed and verdict.code == "PAYLOAD_TOO_LARGE"


def test_payload_depth_is_bounded_and_iterative():
    nested: dict = {}
    cursor = nested
    for _ in range(5000):
        cursor["a"] = {}
        cursor = cursor["a"]
    assert nesting_depth(nested) > 5000
    verdict = check_payload(nested, max_bytes=10**9, max_depth=6)
    assert verdict.code == "PAYLOAD_TOO_DEEP"


def test_rate_limiter_uses_token_bucket_with_refill():
    now = [0.0]
    limiter = RateLimiter(capacity=2, refill_per_second=1, clock=lambda: now[0])
    assert limiter.allow("k") and limiter.allow("k")
    assert not limiter.allow("k")
    now[0] = 1.0
    assert limiter.allow("k")
    assert limiter.allow("other")


def test_rate_limiter_rejects_nonpositive_configuration():
    with pytest.raises(ValueError):
        RateLimiter(capacity=0, refill_per_second=1)


def test_deadline_is_clamped():
    assert clamp_deadline(50, 10) == 10
    assert clamp_deadline(0, 10) == 0.01


def test_retry_policy_only_retries_reads_within_budget():
    policy = RetryPolicy(max_retries=2, backoff_base=0.1, backoff_cap=0.3)
    assert policy.backoff(1) == pytest.approx(0.1)
    assert policy.backoff(3) == pytest.approx(0.3)
    assert policy.may_retry(attempt=1, action_class="read", retryable=True, remaining=5)
    assert not policy.may_retry(attempt=1, action_class="write", retryable=True, remaining=5)
    assert not policy.may_retry(attempt=3, action_class="read", retryable=True, remaining=5)
    assert not policy.may_retry(attempt=1, action_class="read", retryable=True, remaining=0.05)
    assert not policy.may_retry(attempt=1, action_class="read", retryable=False, remaining=5)


def test_redaction_removes_common_secret_shapes():
    text, count = redact_text("key sk-internal-demo-0000000000 and AKIAABCDEFGHIJKLMNOP")
    assert "sk-internal" not in text and "AKIA" not in text
    assert count == 2
    text, _ = redact_text("api_key=abc123xyz token: qwertyuiop")
    assert "abc123xyz" not in text and "qwertyuiop" not in text
    text, _ = redact_text("Authorization: Bearer abcdefghijklmnop")
    assert "abcdefghijklmnop" not in text


def test_redaction_masks_email_addresses():
    text, count = redact_text("Contact jane.doe@example.com today")
    assert "jane.doe" not in text and "@example.com" in text and count == 1


def test_redaction_walks_nested_values_and_keeps_non_strings():
    value, count = redact_value({"a": ["sk-abcdefghijklmnop"], "n": 3, "b": True})
    assert value == {"a": ["[REDACTED:api-key]"], "n": 3, "b": True}
    assert count == 1
