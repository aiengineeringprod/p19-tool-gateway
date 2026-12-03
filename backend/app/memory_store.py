"""In-memory store with the same interface as db.Store.

Used by unit tests and the offline evaluation runner. It is not durable and is not used in Compose.
"""
from __future__ import annotations  # defers annotations: a class in this module defines a method named list

from datetime import UTC, datetime
from typing import Any

from .contracts import DomainError, ToolCallRecord


class MemoryStore:
    def __init__(self) -> None:
        self.calls: dict[tuple[str, str], tuple[str, ToolCallRecord]] = {}
        self.by_id: dict[str, ToolCallRecord] = {}
        self.audit: list[dict[str, Any]] = []
        self.side_effects: dict[tuple[str, str, str], dict[str, Any]] = {}
        self.fail_audit = False

    async def initialize(self) -> None:
        return None

    async def ready(self) -> None:
        return None

    async def close(self) -> None:
        return None

    async def begin(self, record: ToolCallRecord, fingerprint: str) -> tuple[ToolCallRecord, bool]:
        key = (record.tenant_id, record.idempotency_key)
        if key in self.calls:
            stored_fp, stored = self.calls[key]
            if stored_fp != fingerprint:
                raise DomainError(409, "IDEMPOTENCY_CONFLICT", "Idempotency-Key was used with a different payload")
            return stored, False
        self.calls[key] = (fingerprint, record)
        self.by_id[str(record.id)] = record
        return record, True

    async def finish(self, record: ToolCallRecord) -> None:
        self.by_id[str(record.id)] = record
        fingerprint, _ = self.calls[(record.tenant_id, record.idempotency_key)]
        self.calls[(record.tenant_id, record.idempotency_key)] = (fingerprint, record)

    async def get(self, call_id: str, tenant_id: str) -> ToolCallRecord:
        record = self.by_id.get(call_id)
        if record is None or record.tenant_id != tenant_id:
            raise DomainError(404, "TOOL_CALL_NOT_FOUND", "No tool call with that ID in this tenant")
        return record

    async def list(self, tenant_id: str) -> list[ToolCallRecord]:
        rows = [r for r in self.by_id.values() if r.tenant_id == tenant_id]
        return sorted(rows, key=lambda r: r.created_at, reverse=True)[:50]

    async def append_audit(self, event: dict[str, Any]) -> None:
        if self.fail_audit:
            raise RuntimeError("audit sink unavailable")
        self.audit.append(event)

    async def list_audit(self, tenant_id: str, caller_id: str | None, limit: int = 100) -> list[dict]:
        rows = [e for e in self.audit if e["tenant_id"] == tenant_id]
        if caller_id is not None:
            rows = [e for e in rows if e["caller_id"] == caller_id]
        return list(reversed(rows))[:limit]

    async def record_side_effect(
        self, *, tenant_id: str, tool: str, idempotency_key: str, payload: dict[str, Any]
    ) -> tuple[dict[str, Any], bool]:
        key = (tenant_id, tool, idempotency_key)
        if key in self.side_effects:
            return self.side_effects[key], False
        self.side_effects[key] = payload
        return payload, True


def utc_now() -> datetime:
    return datetime.now(UTC)
