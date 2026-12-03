"""The tool gateway: one ordered pipeline in front of every tool.

Order: rate limit (before any record exists) -> idempotent begin -> authenticate (identity already
matched by the API) -> policy (allowlist, payload bounds) -> validate (JSON Schema) -> audit intent
(fail closed) -> execute (deadline, bounded read retries, unknown outcome for writes) -> redact ->
audit completion. Every stage result is kept in the record, so denials and outcomes can be inspected.
"""

import asyncio
import hashlib
import json
import logging
import time
import uuid
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any

from ..config import Settings
from ..contracts import (
    Decision,
    DomainError,
    ErrorInfo,
    McpToolResult,
    Principal,
    StageResult,
    TextContent,
    ToolCallRecord,
    ToolCallRequest,
    ToolCatalogEntry,
    ToolDefinition,
)
from ..telemetry import attempts, denials, duration, rate_limited, tool_calls, tracer
from ..tools.base import ToolAdapter, ToolContext, ToolFailure, TransientToolError
from .audit import build_event
from .policy_allowlist import ROLE_ACTION_CLASSES, AllowPolicy
from .policy_payload import check_payload
from .policy_ratelimit import RateLimiter
from .policy_redaction import redact_text, redact_value
from .policy_schema import validate_arguments
from .policy_timeout import RetryPolicy, clamp_deadline

logger = logging.getLogger("p19.gateway")
STAGE_ORDER = ["authenticate", "policy", "validate", "execute", "audit"]


@dataclass
class _Trail:
    stages: dict[str, StageResult]

    def set(
        self,
        name: str,
        outcome: str,
        code: str | None = None,
        detail: str = "",
        started: float = 0.0,
    ) -> None:
        elapsed = round((time.perf_counter() - started) * 1000, 3) if started else 0.0
        self.stages[name] = StageResult(name=name, outcome=outcome, code=code, detail=detail, duration_ms=elapsed)  # type: ignore[arg-type]

    def ordered(self) -> list[StageResult]:
        return [self.stages.get(name, StageResult(name=name, outcome="skip")) for name in STAGE_ORDER]  # type: ignore[arg-type]


def args_digest(arguments: Mapping[str, Any]) -> str:
    canonical = json.dumps(arguments, sort_keys=True, separators=(",", ":"), default=str)
    return hashlib.sha256(canonical.encode()).hexdigest()


class Gateway:
    def __init__(
        self,
        *,
        settings: Settings,
        registry: Mapping[str, ToolAdapter],
        store: Any,
        limiter: RateLimiter,
    ):
        self.settings = settings
        self.registry = registry
        self.store = store
        self.limiter = limiter
        self.policy = AllowPolicy(version=settings.policy_version, tenant_tools=settings.tenant_tools)

    # ---- catalogue (MCP tools/list with a per-caller decision) -------------------------------
    def catalog(self, principal: Principal) -> list[ToolCatalogEntry]:
        entries = []
        for name, adapter in sorted(self.registry.items()):
            verdict = self.policy.decide(principal, name, adapter.action_class)
            entries.append(
                ToolCatalogEntry(
                    tool=ToolDefinition.model_validate(adapter.definition()),
                    allowed_for_caller=verdict.allowed,
                    reason=verdict.reason,
                )
            )
        return entries

    def policy_summary(self) -> dict[str, Any]:
        s = self.settings
        return {
            "policy_version": s.policy_version,
            "max_arguments_bytes": s.max_arguments_bytes,
            "max_argument_depth": s.max_argument_depth,
            "max_deadline_seconds": s.max_deadline_seconds,
            "max_retries_cap": s.max_retries_cap,
            "rate_limit": {
                "capacity": s.rate_limit_capacity,
                "refill_per_second": s.rate_limit_refill_per_second,
            },
            "tenant_tools": {t: sorted(v) for t, v in s.tenant_tools.items()},
            "role_action_classes": {r: sorted(v) for r, v in ROLE_ACTION_CLASSES.items()},
        }

    # ---- the pipeline -------------------------------------------------------------------------
    async def call(
        self,
        request: ToolCallRequest,
        principal: Principal,
        *,
        idempotency_key: str,
        request_id: str,
    ) -> tuple[ToolCallRecord, bool]:
        """Return (record, created). Raises DomainError for rate limits and idempotency conflicts."""
        adapter = self.registry.get(request.tool)
        started = time.perf_counter()
        with tracer.start_as_current_span("gateway.ingress") as span:
            span.set_attribute("gateway.tool", request.tool)
            span.set_attribute("gateway.tenant_id", principal.tenant_id)
            trace_id = f"{span.get_span_context().trace_id:032x}"
            record = self._skeleton(request, principal, idempotency_key, request_id, trace_id, adapter)

            with tracer.start_as_current_span("policy.rate_limit") as limit_span:
                allowed = self.limiter.allow(f"{principal.tenant_id}:{principal.caller_id}:{request.tool}")
                limit_span.set_attribute("policy.rate_limit.allowed", allowed)
            if not allowed:
                rate_limited.labels(tool=request.tool).inc()
                trail = _Trail({"authenticate": StageResult(name="authenticate", outcome="pass")})
                trail.set(
                    "policy",
                    "deny",
                    "RATE_LIMITED",
                    "token bucket empty for tenant, caller and tool",
                )
                record.status = "rate_limited"
                record.error = ErrorInfo(
                    category="rate_limit",
                    code="RATE_LIMITED",
                    message="Rate limit reached; retry after a pause.",
                    retryable=True,
                )
                record.stages = trail.ordered()
                record.completed_at = datetime.now(UTC)
                record.latency_ms = round((time.perf_counter() - started) * 1000, 3)
                await self._audit(record, principal, "tool_call.rate_limited", trail)
                raise DomainError(429, "RATE_LIMITED", "Rate limit reached; retry after a pause.")

            stored, created = await self.store.begin(record, request.fingerprint())
            if not created:
                return stored, False

            record = await self._execute(record, request, principal, adapter, started)
            return record, True

    def _skeleton(self, request, principal, idempotency_key, request_id, trace_id, adapter) -> ToolCallRecord:
        arg_keys = []
        for key in sorted(request.arguments)[:20]:
            redacted_key, _ = redact_text(str(key)[:64])
            arg_keys.append(redacted_key)
        purpose, _ = redact_text(request.purpose)
        return ToolCallRecord(
            id=uuid.uuid4(),
            request_id=request_id,
            tenant_id=principal.tenant_id,
            caller_id=principal.caller_id,
            role=principal.role,
            tool=request.tool,
            tool_version=adapter.version if adapter else None,
            action_class=adapter.action_class if adapter else None,
            purpose=purpose,
            correlation_id=request.correlation_id,
            idempotency_key=idempotency_key,
            deadline_seconds=request.deadline_seconds,
            max_retries=request.max_retries,
            simulate=request.simulate,
            status="in_progress",
            arg_keys=arg_keys,
            args_sha256=args_digest(request.arguments),
            trace_id=trace_id,
            created_at=datetime.now(UTC),
        )

    async def _execute(self, record, request, principal, adapter, started) -> ToolCallRecord:
        trail = _Trail(
            {
                "authenticate": StageResult(
                    name="authenticate",
                    outcome="pass",
                    detail="credential matched tenant and caller",
                )
            }
        )

        # policy: allowlist first, then payload bounds
        policy_started = time.perf_counter()
        with tracer.start_as_current_span("policy.check"):
            verdict = self.policy.decide(principal, request.tool, adapter.action_class if adapter else None)
            if verdict.allowed:
                verdict = check_payload(
                    request.arguments,
                    max_bytes=self.settings.max_arguments_bytes,
                    max_depth=self.settings.max_argument_depth,
                )
        record.decision = Decision(
            outcome="allow" if verdict.allowed else "deny",
            code=verdict.code,
            reason=verdict.reason,
            policy_version=self.settings.policy_version,
        )
        if not verdict.allowed:
            denials.labels(code=verdict.code or "UNKNOWN").inc()
            trail.set("policy", "deny", verdict.code, verdict.reason, policy_started)
            category = "validation" if verdict.code and verdict.code.startswith("PAYLOAD") else "authorization"
            record.status = "denied"
            record.error = ErrorInfo(
                category=category,
                code=verdict.code or "TOOL_NOT_ALLOWED",
                message=verdict.reason,
                retryable=False,
            )
            return await self._finish(record, principal, trail, started, audit_type="tool_call.denied")
        trail.set("policy", "pass", None, verdict.reason, policy_started)

        # validate: JSON Schema. Messages carry pointers and keywords, never values.
        validate_started = time.perf_counter()
        with tracer.start_as_current_span("validate.schema"):
            problems = validate_arguments(adapter.input_schema, request.arguments)
        if problems:
            trail.set(
                "validate",
                "fail",
                "VALIDATION_FAILED",
                "; ".join(problems[:5])[:300],
                validate_started,
            )
            record.status = "rejected"
            record.error = ErrorInfo(
                category="validation",
                code="VALIDATION_FAILED",
                message="Arguments failed schema validation: " + "; ".join(problems[:5])[:300],
                retryable=False,
            )
            return await self._finish(record, principal, trail, started, audit_type="tool_call.completed")
        trail.set("validate", "pass", None, "arguments match the tool's input schema", validate_started)

        # audit intent, fail closed: no side effect without a durable record of the attempt
        try:
            with tracer.start_as_current_span("audit.intent"):
                await self.store.append_audit(
                    build_event(
                        event_type="tool_call.intent",
                        record=record,
                        principal=principal,
                        policy_version=self.settings.policy_version,
                    )
                )
        except Exception as exc:  # noqa: BLE001 - any sink failure must block execution
            logger.error("audit_intent_failed type=%s request_id=%s", type(exc).__name__, record.request_id)
            trail.set(
                "audit",
                "fail",
                "AUDIT_UNAVAILABLE",
                "intent event could not be persisted; tool not executed",
            )
            record.status = "failed"
            record.error = ErrorInfo(
                category="internal",
                code="AUDIT_UNAVAILABLE",
                message="Audit sink unavailable; the tool was not executed.",
                retryable=True,
            )
            return await self._finish(record, principal, trail, started, audit_type=None)

        # execute: deadline, bounded retries for reads, unknown outcome for writes
        result_status, output, error = await self._run_tool(adapter, request, record, principal, trail)
        record.status = result_status
        record.error = error

        if output is not None:
            redacted, count = redact_value({"text": output.text, "structured": output.structured})
            record.result = McpToolResult(
                content=[TextContent(text=redacted["text"])],
                structuredContent=redacted["structured"],
                isError=False,
            )
            trail.set("execute", "pass", None, f"{record.attempts} attempt(s); {count} value(s) redacted")
        elif error is not None:
            record.result = McpToolResult(content=[TextContent(text=error.message)], isError=True)
            trail.set("execute", "fail", error.code, f"{record.attempts} attempt(s)")
        return await self._finish(record, principal, trail, started, audit_type="tool_call.completed")

    async def _run_tool(self, adapter, request, record, principal, trail):
        deadline = clamp_deadline(request.deadline_seconds, self.settings.max_deadline_seconds)
        retry = RetryPolicy(
            max_retries=min(request.max_retries, self.settings.max_retries_cap),
            backoff_base=self.settings.backoff_base_seconds,
            backoff_cap=self.settings.backoff_cap_seconds,
        )
        started = time.monotonic()
        attempt = 0
        while True:
            attempt += 1
            record.attempts = attempt
            remaining = deadline - (time.monotonic() - started)
            if remaining <= 0:
                attempts.labels(tool=request.tool, outcome="timeout").inc()
                return (
                    "timed_out",
                    None,
                    ErrorInfo(
                        category="dependency_timeout",
                        code="DEPENDENCY_TIMEOUT",
                        message="The tool exceeded its deadline.",
                        retryable=True,
                    ),
                )
            ctx = ToolContext(
                tenant_id=principal.tenant_id,
                caller_id=principal.caller_id,
                idempotency_key=record.idempotency_key,
                attempt=attempt,
                simulate=request.simulate,
                store=self.store,
            )
            try:
                with tracer.start_as_current_span("tool.execute") as span:
                    span.set_attribute("tool.name", request.tool)
                    span.set_attribute("tool.attempt", attempt)
                    output = await asyncio.wait_for(adapter.run(request.arguments, ctx), timeout=remaining)
                attempts.labels(tool=request.tool, outcome="ok").inc()
                return "succeeded", output, None
            except TimeoutError:
                attempts.labels(tool=request.tool, outcome="timeout").inc()
                if adapter.action_class == "write":
                    return (
                        "unknown_outcome",
                        None,
                        ErrorInfo(
                            category="unknown_remote_outcome",
                            code="UNKNOWN_REMOTE_OUTCOME",
                            message="The write did not confirm before the deadline; the side effect may have happened.",
                            retryable=False,
                        ),
                    )
                remaining = deadline - (time.monotonic() - started)
                if retry.may_retry(attempt=attempt, action_class="read", retryable=True, remaining=remaining):
                    await asyncio.sleep(retry.backoff(attempt))
                    continue
                return (
                    "timed_out",
                    None,
                    ErrorInfo(
                        category="dependency_timeout",
                        code="DEPENDENCY_TIMEOUT",
                        message="The tool exceeded its deadline.",
                        retryable=True,
                    ),
                )
            except TransientToolError:
                attempts.labels(tool=request.tool, outcome="transient").inc()
                remaining = deadline - (time.monotonic() - started)
                if retry.may_retry(
                    attempt=attempt,
                    action_class=adapter.action_class,
                    retryable=True,
                    remaining=remaining,
                ):
                    await asyncio.sleep(retry.backoff(attempt))
                    continue
                return (
                    "failed",
                    None,
                    ErrorInfo(
                        category="dependency_unavailable",
                        code="DEPENDENCY_UNAVAILABLE",
                        message="The tool dependency was unavailable.",
                        retryable=adapter.action_class == "read",
                    ),
                )
            except ToolFailure as exc:
                attempts.labels(tool=request.tool, outcome="tool_error").inc()
                return (
                    "failed",
                    None,
                    ErrorInfo(
                        category="dependency_unavailable",
                        code=exc.code,
                        message=exc.message,
                        retryable=False,
                    ),
                )
            except Exception as exc:  # noqa: BLE001 - never leak internals; log the type only
                attempts.labels(tool=request.tool, outcome="internal").inc()
                logger.error("tool_failed type=%s tool=%s", type(exc).__name__, request.tool)
                return (
                    "failed",
                    None,
                    ErrorInfo(
                        category="internal",
                        code="INTERNAL_FAILURE",
                        message="Unexpected gateway failure.",
                        retryable=False,
                    ),
                )

    async def _finish(self, record, principal, trail, started, *, audit_type):
        record.completed_at = datetime.now(UTC)
        record.latency_ms = round((time.perf_counter() - started) * 1000, 3)
        if audit_type is not None:
            await self._audit(record, principal, audit_type, trail)
        record.stages = trail.ordered()
        await self.store.finish(record)
        tool_calls.labels(tool=record.tool, status=record.status).inc()
        duration.labels(tool=record.tool).observe(record.latency_ms / 1000)
        return record

    async def _audit(self, record, principal, event_type, trail) -> None:
        """Completion and denial events. A failure here is recorded on the audit stage, not hidden."""
        try:
            with tracer.start_as_current_span("audit.persist"):
                await self.store.append_audit(
                    build_event(
                        event_type=event_type,
                        record=record,
                        principal=principal,
                        policy_version=self.settings.policy_version,
                    )
                )
            trail.set("audit", "pass", None, "decision and outcome persisted to the audit log")
        except Exception as exc:  # noqa: BLE001
            logger.error("audit_write_failed type=%s request_id=%s", type(exc).__name__, record.request_id)
            trail.set("audit", "fail", "AUDIT_WRITE_FAILED", "audit event could not be persisted")
        record.stages = trail.ordered()
