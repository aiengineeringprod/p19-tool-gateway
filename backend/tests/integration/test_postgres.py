"""Integration tests against a real PostgreSQL database. Skipped unless TEST_DATABASE_URL names a p19_test* database."""

import uuid
from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import text

from app.contracts import DomainError
from app.db import Base, Store
from app.gateway.gateway import Gateway
from app.gateway.policy_ratelimit import RateLimiter
from app.tools import REGISTRY

from ..conftest import running_app
from ..helpers import OPERATOR, OPERATOR_KEY, VIEWER, make_request, make_settings

pytestmark = pytest.mark.db


@pytest.fixture
async def store(test_database_url):
    db = Store(test_database_url)
    async with db.engine.begin() as connection:
        await connection.run_sync(Base.metadata.drop_all)
    await db.initialize()
    yield db
    await db.close()


async def test_database_is_ready(store):
    await store.ready()


async def test_gateway_round_trip_persists_record_and_audit(store):
    gateway = Gateway(settings=make_settings(), registry=REGISTRY, store=store, limiter=RateLimiter(100, 100))
    record, created = await gateway.call(
        make_request(), OPERATOR, idempotency_key=f"pg-{uuid.uuid4()}", request_id="pg-1"
    )
    assert created and record.status == "succeeded"
    fetched = await store.get(str(record.id), OPERATOR.tenant_id)
    assert fetched.result.structuredContent["order_id"] == "ORD-1001"
    events = await store.list_audit(OPERATOR.tenant_id, None)
    assert {event["event_type"] for event in events} == {"tool_call.intent", "tool_call.completed"}
    assert all("arguments" not in event for event in events)


async def test_idempotency_replay_and_conflict(store):
    gateway = Gateway(settings=make_settings(), registry=REGISTRY, store=store, limiter=RateLimiter(100, 100))
    key = f"pg-{uuid.uuid4()}"
    first, _ = await gateway.call(make_request(), OPERATOR, idempotency_key=key, request_id="a")
    replay, created = await gateway.call(make_request(), OPERATOR, idempotency_key=key, request_id="b")
    assert not created and replay.id == first.id
    with pytest.raises(DomainError) as info:
        await gateway.call(
            make_request(arguments={"order_id": "ORD-1002"}),
            OPERATOR,
            idempotency_key=key,
            request_id="c",
        )
    assert info.value.status == 409


async def test_tenant_isolation_on_reads(store):
    gateway = Gateway(settings=make_settings(), registry=REGISTRY, store=store, limiter=RateLimiter(100, 100))
    record, _ = await gateway.call(make_request(), OPERATOR, idempotency_key=f"pg-{uuid.uuid4()}", request_id="iso")
    with pytest.raises(DomainError) as info:
        await store.get(str(record.id), "partner-tenant")
    assert info.value.status == 404
    assert all(item.tenant_id == OPERATOR.tenant_id for item in await store.list(OPERATOR.tenant_id))
    assert await store.list("partner-tenant") == []


async def test_audit_is_scoped_to_caller_for_viewers(store):
    gateway = Gateway(settings=make_settings(), registry=REGISTRY, store=store, limiter=RateLimiter(100, 100))
    await gateway.call(make_request(), OPERATOR, idempotency_key=f"pg-{uuid.uuid4()}", request_id="op")
    await gateway.call(make_request(VIEWER), VIEWER, idempotency_key=f"pg-{uuid.uuid4()}", request_id="vw")
    viewer_events = await store.list_audit(VIEWER.tenant_id, VIEWER.caller_id)
    assert viewer_events and all(event["caller_id"] == VIEWER.caller_id for event in viewer_events)
    everyone = await store.list_audit(VIEWER.tenant_id, None)
    assert {event["caller_id"] for event in everyone} >= {OPERATOR.caller_id, VIEWER.caller_id}


async def test_side_effect_ledger_runs_once_per_key(store):
    first, created = await store.record_side_effect(
        tenant_id="learning-lab",
        tool="create_ticket",
        idempotency_key="led-1",
        payload={"ticket_id": "TCK-1"},
    )
    second, created_again = await store.record_side_effect(
        tenant_id="learning-lab",
        tool="create_ticket",
        idempotency_key="led-1",
        payload={"ticket_id": "TCK-2"},
    )
    assert created and not created_again
    assert second == first == {"ticket_id": "TCK-1"}


async def test_stale_in_progress_call_is_reconciled_to_unknown_outcome(store):
    gateway = Gateway(settings=make_settings(), registry=REGISTRY, store=store, limiter=RateLimiter(100, 100))
    stale_key = f"stale-{uuid.uuid4()}"
    record, _ = await gateway.call(make_request(), OPERATOR, idempotency_key=stale_key, request_id="stale")
    old = (datetime.now(UTC) - timedelta(hours=1)).isoformat()
    async with store.engine.begin() as connection:
        await connection.execute(
            text(
                "UPDATE tool_calls SET status = 'in_progress', created_at = :old_ts, "
                "record = jsonb_set(jsonb_set(record, '{status}', '\"in_progress\"'), '{created_at}', to_jsonb(CAST(:old_text AS text))) "  # noqa: E501
                "WHERE id = :id"
            ),
            {"old_ts": datetime.fromisoformat(old), "old_text": old, "id": str(record.id)},
        )
    reconciled = await store.get(str(record.id), OPERATOR.tenant_id)
    assert reconciled.status == "unknown_outcome"
    assert reconciled.error.code == "EXECUTOR_INTERRUPTED"


async def test_http_flow_over_postgres(test_database_url):
    store = Store(test_database_url)
    async with store.engine.begin() as connection:
        await connection.run_sync(Base.metadata.drop_all)
    async with running_app(make_settings(), store) as client:
        headers = {"X-API-Key": OPERATOR_KEY, "Idempotency-Key": f"http-{uuid.uuid4()}"}
        body = {
            "tool": "lookup_order",
            "arguments": {"order_id": "ORD-1003"},
            "tenant_id": "learning-lab",
            "caller_id": "local-engineer",
            "purpose": "HTTP flow over PostgreSQL",
        }
        created = await client.post("/api/v1/tool-calls", json=body, headers=headers)
        assert created.status_code == 201
        replay = await client.post("/api/v1/tool-calls", json=body, headers=headers)
        assert replay.status_code == 200 and replay.json()["id"] == created.json()["id"]
        fetched = await client.get(f"/api/v1/tool-calls/{created.json()['id']}", headers={"X-API-Key": OPERATOR_KEY})
        assert fetched.status_code == 200 and fetched.json()["status"] == "succeeded"
        assert (await client.get("/health/ready")).status_code == 200
        audit = await client.get("/api/v1/audit", headers={"X-API-Key": OPERATOR_KEY})
        assert any(event["request_id"] == created.headers["X-Request-ID"] for event in audit.json())
    await store.close()
