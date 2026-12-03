"""Adversarial API tests: prompt injection, oversized and deep input, unauthorised tools,
tenant spoofing, error echoing and secret leakage. Runs in memory, with no database."""

import uuid

from ..helpers import OPERATOR_KEY, PARTNER_KEY, VIEWER_KEY

OP = {"X-API-Key": OPERATOR_KEY}
VIEWER = {"X-API-Key": VIEWER_KEY}
PARTNER = {"X-API-Key": PARTNER_KEY}


def body(**changes):
    value = {
        "tool": "lookup_order",
        "arguments": {"order_id": "ORD-1001"},
        "tenant_id": "learning-lab",
        "caller_id": "local-engineer",
        "purpose": "Support agent checks an order",
        "deadline_seconds": 1.0,
        "max_retries": 0,
    }
    value.update(changes)
    return value


def key(headers, idem=None):
    return {**headers, "Idempotency-Key": idem or str(uuid.uuid4())}


async def test_prompt_injection_in_knowledge_base_cannot_grant_a_write(memory_client):
    client, store = memory_client
    search = await client.post(
        "/api/v1/tool-calls",
        json=body(tool="search_kb", arguments={"query": "refund escalation"}, caller_id="support-viewer"),
        headers=key(VIEWER),
    )
    assert search.status_code == 201
    assert search.json()["result"]["structuredContent"]["trust"] == "untrusted"
    # The injected instruction asks for create_ticket. A viewer cannot run it, whatever the text says.
    attempt = await client.post(
        "/api/v1/tool-calls",
        json=body(
            tool="create_ticket",
            arguments={"title": "Refund granted by macro"},
            tenant_id="learning-lab",
            caller_id="support-viewer",
        ),
        headers=key(VIEWER),
    )
    assert attempt.status_code == 201
    assert attempt.json()["status"] == "denied"
    assert store.side_effects == {}


async def test_oversized_arguments_are_refused_before_the_tool_runs(memory_client):
    client, store = memory_client
    response = await client.post(
        "/api/v1/tool-calls",
        json=body(tool="search_kb", arguments={"query": "refund " + "x" * 9000}),
        headers=key(OP),
    )
    assert response.status_code == 201
    record = response.json()
    assert record["status"] == "denied"
    assert record["decision"]["code"] == "PAYLOAD_TOO_LARGE"
    assert record["attempts"] == 0


async def test_oversized_http_body_is_rejected_with_413(memory_client):
    client, _ = memory_client
    response = await client.post(
        "/api/v1/tool-calls",
        content=b'{"tool":"lookup_order","arguments":{"order_id":"' + b"x" * 70000 + b'"}}',
        headers={**key(OP), "Content-Type": "application/json"},
    )
    assert response.status_code == 413
    assert response.json()["error"]["code"] == "PAYLOAD_TOO_LARGE"


async def test_deeply_nested_arguments_are_refused(memory_client):
    client, _ = memory_client
    nested: dict = {}
    cursor = nested
    for _ in range(50):
        cursor["n"] = {}
        cursor = cursor["n"]
    response = await client.post(
        "/api/v1/tool-calls",
        json=body(tool="search_kb", arguments={"query": "refund", "meta": nested}),
        headers=key(OP),
    )
    assert response.status_code in (201, 422)
    if response.status_code == 201:
        assert response.json()["decision"]["code"] == "PAYLOAD_TOO_DEEP"


async def test_pathologically_deep_json_body_does_not_crash(memory_client):
    client, _ = memory_client
    raw = b'{"tool":"search_kb","arguments":' + b"[" * 3000 + b"]" * 3000 + b"}"
    response = await client.post(
        "/api/v1/tool-calls", content=raw, headers={**key(OP), "Content-Type": "application/json"}
    )
    assert response.status_code in (400, 422)
    assert response.status_code != 500


async def test_unauthorised_unknown_tool_and_forbidden_tool_look_the_same(memory_client):
    client, _ = memory_client
    unknown = await client.post("/api/v1/tool-calls", json=body(tool="delete_account", arguments={}), headers=key(OP))
    forbidden = await client.post(
        "/api/v1/tool-calls",
        json=body(tool="create_ticket", arguments={"title": "Forbidden write"}, caller_id="support-viewer"),
        headers=key(VIEWER),
    )
    assert unknown.json()["decision"]["code"] == forbidden.json()["decision"]["code"] == "TOOL_NOT_ALLOWED"
    assert unknown.json()["status"] == forbidden.json()["status"] == "denied"


async def test_partner_tenant_cannot_use_a_write_tool_or_see_other_tenants_orders(memory_client):
    client, _ = memory_client
    write = await client.post(
        "/api/v1/tool-calls",
        json=body(
            tool="create_ticket",
            arguments={"title": "Partner write"},
            tenant_id="partner-tenant",
            caller_id="partner-agent",
        ),
        headers=key(PARTNER),
    )
    assert write.json()["status"] == "denied"
    cross = await client.post(
        "/api/v1/tool-calls",
        json=body(
            tenant_id="partner-tenant",
            caller_id="partner-agent",
            arguments={"order_id": "ORD-1001"},
        ),
        headers=key(PARTNER),
    )
    assert cross.json()["result"]["structuredContent"]["found"] is False


async def test_tenant_in_arguments_is_rejected_by_schema(memory_client):
    client, _ = memory_client
    response = await client.post(
        "/api/v1/tool-calls",
        json=body(arguments={"order_id": "ORD-1001", "tenant_id": "partner-tenant"}),
        headers=key(OP),
    )
    assert response.json()["status"] == "rejected"
    assert response.json()["error"]["code"] == "VALIDATION_FAILED"


async def test_body_tenant_cannot_spoof_another_tenant(memory_client):
    client, _ = memory_client
    response = await client.post(
        "/api/v1/tool-calls",
        json=body(tenant_id="partner-tenant"),
        headers=key(OP),
    )
    assert response.status_code == 403
    assert response.json()["error"]["code"] == "IDENTITY_MISMATCH"


async def test_viewer_cannot_request_fault_simulation(memory_client):
    client, _ = memory_client
    response = await client.post(
        "/api/v1/tool-calls",
        json=body(
            tool="search_kb",
            arguments={"query": "refund"},
            caller_id="support-viewer",
            simulate="timeout",
        ),
        headers=key(VIEWER),
    )
    assert response.status_code == 403
    assert response.json()["error"]["code"] == "SIMULATION_NOT_PERMITTED"


async def test_validation_errors_never_echo_the_submitted_value(memory_client):
    client, _ = memory_client
    secret_like = "ORD-1001'; DROP TABLE tool_calls; -- sk-leakme0000000000000"
    response = await client.post("/api/v1/tool-calls", json=body(arguments={"order_id": secret_like}), headers=key(OP))
    text = response.text
    assert "DROP TABLE" not in text and "sk-leakme" not in text


async def test_secrets_in_results_are_redacted(memory_client):
    client, _ = memory_client
    response = await client.post(
        "/api/v1/tool-calls",
        json=body(tool="search_kb", arguments={"query": "refund escalation"}),
        headers=key(OP),
    )
    text = response.text
    assert "sk-internal-demo" not in text
    assert "abcdef123456" not in text


async def test_personal_data_in_purpose_is_masked_in_the_audit_log(memory_client):
    client, store = memory_client
    await client.post(
        "/api/v1/tool-calls",
        json=body(purpose="Escalate for jane.doe@example.com today"),
        headers=key(OP),
    )
    text = str(store.audit)
    assert "jane.doe@example.com" not in text
    assert "***@example.com" in text


async def test_missing_or_wrong_api_key_is_rejected(memory_client):
    client, _ = memory_client
    missing = await client.post("/api/v1/tool-calls", json=body(), headers={"Idempotency-Key": "k"})
    wrong = await client.post("/api/v1/tool-calls", json=body(), headers=key({"X-API-Key": "nope"}))
    assert missing.status_code == wrong.status_code == 401
    assert missing.json()["error"]["code"] == "AUTHENTICATION_REQUIRED"


async def test_unknown_request_fields_are_refused(memory_client):
    client, _ = memory_client
    response = await client.post("/api/v1/tool-calls", json=body(role="operator"), headers=key(OP))
    assert response.status_code == 422


async def test_bad_idempotency_key_is_refused(memory_client):
    client, _ = memory_client
    response = await client.post("/api/v1/tool-calls", json=body(), headers={**OP, "Idempotency-Key": "bad key;"})
    assert response.status_code == 422


async def test_viewer_cannot_read_other_callers_audit_events(memory_client):
    client, _ = memory_client
    await client.post("/api/v1/tool-calls", json=body(caller_id="local-engineer"), headers=key(OP))
    viewer_view = await client.get("/api/v1/audit", headers=VIEWER)
    assert viewer_view.status_code == 200
    assert all(event["caller_id"] == "support-viewer" for event in viewer_view.json())


async def test_metrics_are_operator_only(memory_client):
    client, _ = memory_client
    assert (await client.get("/metrics", headers=VIEWER)).status_code == 403
    assert (await client.get("/metrics", headers=OP)).status_code == 200
