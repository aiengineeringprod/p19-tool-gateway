"""Structured audit events. Each event names the actor, action, resource, policy version and
outcome, and holds no argument values. Arguments are represented by their SHA-256 and key names.
"""

import uuid
from datetime import UTC, datetime
from typing import Any

from ..contracts import AuditEvent, Principal, ToolCallRecord
from .policy_redaction import redact_text


def build_event(
    *,
    event_type: str,
    record: ToolCallRecord,
    principal: Principal,
    policy_version: str,
) -> dict[str, Any]:
    purpose, _ = redact_text(record.purpose)
    event = AuditEvent(
        id=uuid.uuid4(),
        event_type=event_type,  # type: ignore[arg-type]
        created_at=datetime.now(UTC),
        request_id=record.request_id,
        correlation_id=record.correlation_id,
        tenant_id=principal.tenant_id,
        caller_id=principal.caller_id,
        role=principal.role,
        tool=record.tool,
        action_class=record.action_class,
        status=record.status,
        decision=record.decision.outcome if record.decision else None,
        code=(record.decision.code if record.decision else None) or (record.error.code if record.error else None),
        policy_version=policy_version,
        args_sha256=record.args_sha256,
        arg_keys=record.arg_keys,
        purpose=purpose,
        attempts=record.attempts,
        trace_id=record.trace_id,
    )
    return event.model_dump(mode="json")
