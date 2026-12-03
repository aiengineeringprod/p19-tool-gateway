"""Versioned API and MCP-aligned contracts for the tool gateway.

Tool calls follow the MCP `tools/call` shape: a tool `name`, an `arguments` object, and a result
with `content`, optional `structuredContent` and `isError`. Tool execution failures are reported
in the result with `isError: true`, as the MCP specification describes. Gateway decisions and
request-level failures are returned in the record and in the error envelope.
"""

import hashlib
import json
from datetime import datetime
from typing import Any, Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field

CONTRACT_VERSION = "p19.tool-gateway/v1"

ActionClass = Literal["read", "write"]
Role = Literal["viewer", "operator"]
Simulation = Literal["none", "transient_once", "timeout", "unavailable"]
CallStatus = Literal[
    "in_progress",
    "succeeded",
    "denied",
    "rejected",
    "rate_limited",
    "failed",
    "timed_out",
    "unknown_outcome",
]
StageName = Literal["authenticate", "policy", "validate", "execute", "audit"]
StageOutcome = Literal["pass", "deny", "fail", "skip"]
ErrorCategory = Literal[
    "validation",
    "authentication",
    "authorization",
    "conflict",
    "rate_limit",
    "dependency_timeout",
    "dependency_unavailable",
    "unknown_remote_outcome",
    "internal",
]

# Fixed meaning for each category; messages never echo tool arguments.
ERROR_TAXONOMY: dict[str, tuple[bool, int, str]] = {
    "authentication": (False, 401, "Missing or unknown X-API-Key."),
    "authorization": (False, 403, "Identity mismatch, or simulation not permitted for this role."),
    "validation": (False, 422, "Request body or tool arguments failed validation."),
    "conflict": (False, 409, "Idempotency-Key was reused with a different payload."),
    "rate_limit": (True, 429, "Per-caller, per-tool rate limit reached. Retry after a pause."),
    "dependency_timeout": (True, 504, "The tool exceeded its deadline. Read tools may be retried."),
    "dependency_unavailable": (
        True,
        503,
        "The tool dependency was unavailable. Retry is safe for reads.",
    ),
    "unknown_remote_outcome": (
        False,
        202,
        "The side effect may or may not have happened. Reconcile before retrying.",
    ),
    "internal": (False, 500, "Unexpected gateway failure. Use the request_id to find the logs."),
}


class DomainError(Exception):
    def __init__(self, status: int, code: str, message: str):
        self.status = status
        self.code = code
        self.message = message
        super().__init__(f"{status}:{code}")


class ErrorBody(BaseModel):
    code: str
    message: str


class ErrorResponse(BaseModel):
    error: ErrorBody
    request_id: str


class Principal(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    tenant_id: str = Field(min_length=1, max_length=80)
    caller_id: str = Field(min_length=1, max_length=80)
    role: Role


class ToolCallRequest(BaseModel):
    """A request to call one tool through the gateway. Tenant and caller must match the credential."""

    model_config = ConfigDict(extra="forbid")

    tool: str = Field(pattern=r"^[a-z][a-z0-9_]{1,63}$", examples=["lookup_order"])
    arguments: dict[str, Any] = Field(default_factory=dict, examples=[{"order_id": "ORD-1001"}])
    tenant_id: str = Field(min_length=1, max_length=80, examples=["learning-lab"])
    caller_id: str = Field(min_length=1, max_length=80, examples=["local-engineer"])
    purpose: str = Field(min_length=5, max_length=200, examples=["Support agent checks an order"])
    correlation_id: str | None = Field(default=None, max_length=64, pattern=r"^[\w.:-]+$")
    deadline_seconds: float = Field(default=2.0, gt=0, le=10, examples=[2.0])
    max_retries: int = Field(default=1, ge=0, le=2, examples=[1])
    simulate: Simulation = Field(
        default="none",
        description="Operator-only fault injection for deterministic tests. Viewers get 403.",
    )

    def fingerprint(self) -> str:
        canonical = json.dumps(self.model_dump(mode="json"), sort_keys=True, separators=(",", ":"))
        return hashlib.sha256(canonical.encode()).hexdigest()


class Decision(BaseModel):
    outcome: Literal["allow", "deny"]
    code: str | None = None
    reason: str
    policy_version: str


class StageResult(BaseModel):
    name: StageName
    outcome: StageOutcome
    code: str | None = None
    detail: str = ""
    duration_ms: float = 0.0


class TextContent(BaseModel):
    type: Literal["text"] = "text"
    text: str


class McpToolResult(BaseModel):
    """MCP CallToolResult: content, optional structuredContent, and isError."""

    content: list[TextContent]
    structuredContent: dict[str, Any] | None = None
    isError: bool = False


class ErrorInfo(BaseModel):
    category: ErrorCategory
    code: str
    message: str
    retryable: bool


class ToolCallRecord(BaseModel):
    id: UUID
    request_id: str
    tenant_id: str
    caller_id: str
    role: Role
    tool: str
    tool_version: str | None = None
    action_class: ActionClass | None = None
    purpose: str
    correlation_id: str | None = None
    idempotency_key: str
    deadline_seconds: float
    max_retries: int
    simulate: Simulation
    status: CallStatus
    decision: Decision | None = None
    stages: list[StageResult] = Field(default_factory=list)
    attempts: int = 0
    result: McpToolResult | None = None
    error: ErrorInfo | None = None
    arg_keys: list[str] = Field(default_factory=list)
    args_sha256: str
    latency_ms: float | None = None
    trace_id: str
    created_at: datetime
    completed_at: datetime | None = None


class ToolDefinition(BaseModel):
    """MCP Tool: name, title, description, inputSchema and annotations."""

    name: str
    title: str
    description: str
    inputSchema: dict[str, Any]
    annotations: dict[str, bool]
    version: str


class ToolCatalogEntry(BaseModel):
    tool: ToolDefinition
    allowed_for_caller: bool
    reason: str


class AuditEvent(BaseModel):
    id: UUID
    event_type: Literal["tool_call.denied", "tool_call.intent", "tool_call.completed", "tool_call.rate_limited"]
    created_at: datetime
    request_id: str
    correlation_id: str | None = None
    tenant_id: str
    caller_id: str
    role: Role
    tool: str
    action_class: ActionClass | None = None
    status: CallStatus | None = None
    decision: Literal["allow", "deny"] | None = None
    code: str | None = None
    policy_version: str
    args_sha256: str
    arg_keys: list[str] = Field(default_factory=list)
    purpose: str
    attempts: int = 0
    trace_id: str


class TaxonomyEntry(BaseModel):
    category: str
    retryable: bool
    http_status: int
    meaning: str


class PolicySummary(BaseModel):
    policy_version: str
    max_arguments_bytes: int
    max_argument_depth: int
    max_deadline_seconds: float
    max_retries_cap: int
    rate_limit: dict[str, float]
    tenant_tools: dict[str, list[str]]
    role_action_classes: dict[str, list[str]]
