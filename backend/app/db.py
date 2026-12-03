"""Durable state in PostgreSQL: idempotent tool-call records, an append-only audit log and
tool-side effect ledger.

Prompts and tool arguments are never stored; only their SHA-256 and key names are. A call that
stays `in_progress` past the stale window means the executor stopped before a terminal checkpoint,
so it is reconciled to `unknown_outcome` and never reported as success.
Application code only inserts into `audit_events`. Production should also revoke UPDATE and DELETE
on that table (see deploy/init.sql and docs/security-and-runbook.md).
"""
from __future__ import annotations  # defers annotations: a class in this module defines a method named list

from datetime import UTC, datetime
from typing import Any

from sqlalchemy import DateTime, String, UniqueConstraint, func, select, text
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncEngine, async_sessionmaker, create_async_engine
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column

from .contracts import DomainError, ErrorInfo, ToolCallRecord


class Base(DeclarativeBase):
    pass


class ToolCallRow(Base):
    __tablename__ = "tool_calls"
    __table_args__ = (UniqueConstraint("tenant_id", "idempotency_key", name="uq_tool_call_idempotency"),)

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    tenant_id: Mapped[str] = mapped_column(String(80), index=True)
    idempotency_key: Mapped[str] = mapped_column(String(128))
    fingerprint: Mapped[str] = mapped_column(String(64))
    status: Mapped[str] = mapped_column(String(24))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    record: Mapped[dict[str, Any]] = mapped_column(JSONB)


class AuditRow(Base):
    __tablename__ = "audit_events"

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    tenant_id: Mapped[str] = mapped_column(String(80), index=True)
    caller_id: Mapped[str] = mapped_column(String(80), index=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    event: Mapped[dict[str, Any]] = mapped_column(JSONB)


class SideEffectRow(Base):
    __tablename__ = "tool_side_effects"
    __table_args__ = (UniqueConstraint("tenant_id", "tool", "idempotency_key", name="uq_side_effect"),)

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    tenant_id: Mapped[str] = mapped_column(String(80), index=True)
    tool: Mapped[str] = mapped_column(String(64))
    idempotency_key: Mapped[str] = mapped_column(String(128))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    payload: Mapped[dict[str, Any]] = mapped_column(JSONB)


class Store:
    def __init__(self, url: str, stale_after_seconds: float = 120.0):
        self.engine: AsyncEngine = create_async_engine(url, pool_pre_ping=True)
        self.sessions = async_sessionmaker(self.engine, expire_on_commit=False)
        self.stale_after = stale_after_seconds

    async def initialize(self) -> None:
        async with self.engine.begin() as connection:
            await connection.run_sync(Base.metadata.create_all)

    async def ready(self) -> None:
        async with self.engine.connect() as connection:
            await connection.execute(text("SELECT 1"))

    async def close(self) -> None:
        await self.engine.dispose()

    async def begin(self, record: ToolCallRecord, fingerprint: str) -> tuple[ToolCallRecord, bool]:
        row = ToolCallRow(
            id=str(record.id),
            tenant_id=record.tenant_id,
            idempotency_key=record.idempotency_key,
            fingerprint=fingerprint,
            status=record.status,
            created_at=record.created_at,
            record=record.model_dump(mode="json"),
        )
        try:
            async with self.sessions() as session, session.begin():
                session.add(row)
            return record, True
        except IntegrityError:
            async with self.sessions() as session:
                existing = (
                    await session.execute(
                        select(ToolCallRow).where(
                            ToolCallRow.tenant_id == record.tenant_id,
                            ToolCallRow.idempotency_key == record.idempotency_key,
                        )
                    )
                ).scalar_one()
            if existing.fingerprint != fingerprint:
                raise DomainError(
                    409, "IDEMPOTENCY_CONFLICT", "Idempotency-Key was used with a different payload"
                ) from None
            return await self._reconcile(existing), False

    async def finish(self, record: ToolCallRecord) -> None:
        async with self.sessions() as session, session.begin():
            row = await session.get(ToolCallRow, str(record.id))
            if row is None:
                raise DomainError(500, "INTERNAL_FAILURE", "Tool call record disappeared")
            row.status = record.status
            row.record = record.model_dump(mode="json")

    async def get(self, call_id: str, tenant_id: str) -> ToolCallRecord:
        async with self.sessions() as session:
            row = await session.get(ToolCallRow, call_id)
        if row is None or row.tenant_id != tenant_id:
            raise DomainError(404, "TOOL_CALL_NOT_FOUND", "No tool call with that ID in this tenant")
        return await self._reconcile(row)

    async def list(self, tenant_id: str) -> list[ToolCallRecord]:
        async with self.sessions() as session:
            rows = (
                (
                    await session.execute(
                        select(ToolCallRow)
                        .where(ToolCallRow.tenant_id == tenant_id)
                        .order_by(ToolCallRow.created_at.desc())
                        .limit(50)
                    )
                )
                .scalars()
                .all()
            )
        return [ToolCallRecord.model_validate(row.record) for row in rows]

    async def append_audit(self, event: dict[str, Any]) -> None:
        async with self.sessions() as session, session.begin():
            session.add(
                AuditRow(
                    id=str(event["id"]),
                    tenant_id=event["tenant_id"],
                    caller_id=event["caller_id"],
                    created_at=datetime.fromisoformat(event["created_at"]),
                    event=event,
                )
            )

    async def list_audit(self, tenant_id: str, caller_id: str | None, limit: int = 100) -> list[dict]:
        query = select(AuditRow).where(AuditRow.tenant_id == tenant_id)
        if caller_id is not None:
            query = query.where(AuditRow.caller_id == caller_id)
        query = query.order_by(AuditRow.created_at.desc()).limit(limit)
        async with self.sessions() as session:
            rows = (await session.execute(query)).scalars().all()
        return [row.event for row in rows]

    async def record_side_effect(
        self, *, tenant_id: str, tool: str, idempotency_key: str, payload: dict[str, Any]
    ) -> tuple[dict[str, Any], bool]:
        """Record a write once per (tenant, tool, key). Returns the stored payload and whether it was new."""
        import uuid

        row = SideEffectRow(
            id=str(uuid.uuid4()),
            tenant_id=tenant_id,
            tool=tool,
            idempotency_key=idempotency_key,
            payload=payload,
        )
        try:
            async with self.sessions() as session, session.begin():
                session.add(row)
            return payload, True
        except IntegrityError:
            async with self.sessions() as session:
                existing = (
                    await session.execute(
                        select(SideEffectRow).where(
                            SideEffectRow.tenant_id == tenant_id,
                            SideEffectRow.tool == tool,
                            SideEffectRow.idempotency_key == idempotency_key,
                        )
                    )
                ).scalar_one()
            return existing.payload, False

    async def _reconcile(self, row: ToolCallRow) -> ToolCallRecord:
        record = ToolCallRecord.model_validate(row.record)
        age = (datetime.now(UTC) - record.created_at).total_seconds()
        if record.status != "in_progress" or age <= self.stale_after:
            return record
        record.status = "unknown_outcome"
        record.completed_at = datetime.now(UTC)
        record.error = ErrorInfo(
            category="unknown_remote_outcome",
            code="EXECUTOR_INTERRUPTED",
            message="Executor stopped before a terminal checkpoint; outcome is unknown",
            retryable=False,
        )
        async with self.sessions() as session, session.begin():
            stored = await session.get(ToolCallRow, row.id)
            if stored is not None and stored.status == "in_progress":
                stored.status = record.status
                stored.record = record.model_dump(mode="json")
        return record
