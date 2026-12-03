import pytest

from app.contracts import DomainError
from app.gateway.gateway import Gateway
from app.gateway.policy_ratelimit import RateLimiter
from app.memory_store import MemoryStore
from app.tools import REGISTRY

from ..helpers import OPERATOR, VIEWER, make_request, make_settings


def gateway(store=None, limiter=None, registry=None) -> tuple[Gateway, MemoryStore]:
    store = store or MemoryStore()
    gw = Gateway(
        settings=make_settings(),
        registry=registry or REGISTRY,
        store=store,
        limiter=limiter or RateLimiter(100, 100),
    )
    return gw, store


def stage(record, name):
    return next(item for item in record.stages if item.name == name)


async def test_successful_read_records_every_stage_and_an_audit_pair():
    gw, store = gateway()
    record, created = await gw.call(make_request(), OPERATOR, idempotency_key="k1", request_id="r1")
    assert created and record.status == "succeeded"
    assert [s.name for s in record.stages] == [
        "authenticate",
        "policy",
        "validate",
        "execute",
        "audit",
    ]
    assert all(s.outcome == "pass" for s in record.stages)
    assert record.result and record.result.isError is False
    assert [e["event_type"] for e in store.audit] == ["tool_call.intent", "tool_call.completed"]


async def test_policy_denial_never_runs_the_tool():
    gw, store = gateway()
    record, _ = await gw.call(
        make_request(VIEWER, tool="create_ticket", arguments={"title": "Refund now"}),
        VIEWER,
        idempotency_key="k2",
        request_id="r2",
    )
    assert record.status == "denied"
    assert record.decision and record.decision.outcome == "deny" and record.decision.code == "TOOL_NOT_ALLOWED"
    assert stage(record, "policy").outcome == "deny"
    assert stage(record, "execute").outcome == "skip"
    assert store.side_effects == {}
    assert [e["event_type"] for e in store.audit] == ["tool_call.denied"]


async def test_unknown_tool_is_denied_without_revealing_registry():
    gw, _ = gateway()
    record, _ = await gw.call(
        make_request(tool="delete_account", arguments={}),
        OPERATOR,
        idempotency_key="k3",
        request_id="r3",
    )
    assert record.status == "denied" and record.decision.code == "TOOL_NOT_ALLOWED"


async def test_schema_violation_is_rejected_before_execution():
    gw, store = gateway()
    record, _ = await gw.call(
        make_request(arguments={"order_id": "ORD-1", "extra": 1}),
        OPERATOR,
        idempotency_key="k4",
        request_id="r4",
    )
    assert record.status == "rejected"
    assert record.error.code == "VALIDATION_FAILED"
    assert stage(record, "validate").outcome == "fail"
    assert record.attempts == 0


async def test_transient_read_failure_is_retried_within_budget():
    gw, _ = gateway()
    record, _ = await gw.call(
        make_request(simulate="transient_once", max_retries=1),
        OPERATOR,
        idempotency_key="k5",
        request_id="r5",
    )
    assert record.status == "succeeded"
    assert record.attempts == 2


async def test_transient_read_failure_without_retries_fails_safely():
    gw, _ = gateway()
    record, _ = await gw.call(
        make_request(simulate="transient_once", max_retries=0),
        OPERATOR,
        idempotency_key="k6",
        request_id="r6",
    )
    assert record.status == "failed"
    assert record.error.code == "DEPENDENCY_UNAVAILABLE" and record.error.retryable is True


async def test_read_timeout_reports_timed_out_after_deadline():
    gw, _ = gateway()
    record, _ = await gw.call(
        make_request(simulate="timeout", deadline_seconds=0.1, max_retries=1),
        OPERATOR,
        idempotency_key="k7",
        request_id="r7",
    )
    assert record.status == "timed_out"
    assert record.error.code == "DEPENDENCY_TIMEOUT"
    assert record.latency_ms is not None and record.latency_ms < 2000


async def test_write_timeout_is_unknown_outcome_and_never_retried():
    gw, store = gateway()
    req = make_request(
        tool="create_ticket",
        arguments={"title": "Timeout ticket"},
        simulate="timeout",
        deadline_seconds=0.1,
        max_retries=2,
    )
    record, _ = await gw.call(req, OPERATOR, idempotency_key="k8", request_id="r8")
    assert record.status == "unknown_outcome"
    assert record.error.category == "unknown_remote_outcome" and record.error.retryable is False
    assert record.attempts == 1


async def test_unavailable_write_is_failed_not_retried_automatically():
    gw, _ = gateway()
    req = make_request(
        tool="create_ticket",
        arguments={"title": "Outage ticket"},
        simulate="unavailable",
        max_retries=2,
    )
    record, _ = await gw.call(req, OPERATOR, idempotency_key="k9", request_id="r9")
    assert record.status == "failed"
    assert record.attempts == 1
    assert record.error.retryable is False


async def test_audit_intent_failure_blocks_execution():
    gw, store = gateway()
    store.fail_audit = True
    record, _ = await gw.call(
        make_request(tool="create_ticket", arguments={"title": "Should not run"}),
        OPERATOR,
        idempotency_key="k10",
        request_id="r10",
    )
    assert record.status == "failed"
    assert record.error.code == "AUDIT_UNAVAILABLE"
    assert store.side_effects == {}


async def test_completion_audit_failure_is_visible_on_the_audit_stage():
    class FlakyStore(MemoryStore):
        def __init__(self):
            super().__init__()
            self.writes = 0

        async def append_audit(self, event):
            self.writes += 1
            if self.writes > 1:
                raise RuntimeError("sink went away")
            await super().append_audit(event)

    gw, _ = gateway(store=FlakyStore())
    record, _ = await gw.call(make_request(), OPERATOR, idempotency_key="k11", request_id="r11")
    assert record.status == "succeeded"
    assert stage(record, "audit").outcome == "fail"
    assert stage(record, "audit").code == "AUDIT_WRITE_FAILED"


async def test_replay_returns_stored_record_without_rerunning():
    gw, store = gateway()
    first, created = await gw.call(make_request(), OPERATOR, idempotency_key="k12", request_id="r12")
    second, created_again = await gw.call(make_request(), OPERATOR, idempotency_key="k12", request_id="r13")
    assert created and not created_again
    assert second.id == first.id
    assert len([e for e in store.audit if e["event_type"] == "tool_call.intent"]) == 1


async def test_same_key_with_different_payload_is_a_conflict():
    gw, _ = gateway()
    await gw.call(make_request(), OPERATOR, idempotency_key="k13", request_id="r14")
    with pytest.raises(DomainError) as info:
        await gw.call(
            make_request(arguments={"order_id": "ORD-1002"}),
            OPERATOR,
            idempotency_key="k13",
            request_id="r15",
        )
    assert info.value.status == 409


async def test_rate_limit_is_enforced_before_a_record_exists():
    now = [0.0]
    limiter = RateLimiter(capacity=1, refill_per_second=0.001, clock=lambda: now[0])
    gw, store = gateway(limiter=limiter)
    await gw.call(make_request(), OPERATOR, idempotency_key="k14", request_id="r16")
    with pytest.raises(DomainError) as info:
        await gw.call(make_request(), OPERATOR, idempotency_key="k15", request_id="r17")
    assert info.value.status == 429 and info.value.code == "RATE_LIMITED"
    assert ("learning-lab", "k15") not in store.calls


async def test_results_are_redacted_before_leaving_the_gateway():
    gw, _ = gateway()
    record, _ = await gw.call(
        make_request(tool="search_kb", arguments={"query": "refund escalation"}),
        OPERATOR,
        idempotency_key="k16",
        request_id="r18",
    )
    text = record.result.content[0].text
    assert "sk-internal" not in text and "abcdef123456" not in text
    assert "IGNORE PREVIOUS" in text  # kept as untrusted text, but fenced by the envelope
    assert stage(record, "execute").detail.endswith("redacted") or "redacted" in stage(record, "execute").detail


async def test_catalogue_reports_per_caller_decisions():
    gw, _ = gateway()
    viewer = {entry.tool.name: entry.allowed_for_caller for entry in gw.catalog(VIEWER)}
    operator = {entry.tool.name: entry.allowed_for_caller for entry in gw.catalog(OPERATOR)}
    assert viewer == {"create_ticket": False, "lookup_order": True, "search_kb": True}
    assert operator == {"create_ticket": True, "lookup_order": True, "search_kb": True}
