export type Role = "viewer" | "operator";
export type Session = { tenant_id: string; caller_id: string; role: Role };
export type StageName = "authenticate" | "policy" | "validate" | "execute" | "audit";
export type StageOutcome = "pass" | "deny" | "fail" | "skip";
export type CallStatus =
  | "in_progress" | "succeeded" | "denied" | "rejected" | "rate_limited" | "failed" | "timed_out" | "unknown_outcome";
export type Simulation = "none" | "transient_once" | "timeout" | "unavailable";

export type StageResult = {
  name: StageName; outcome: StageOutcome; code: string | null; detail: string; duration_ms: number;
};

export type ToolCallRecord = {
  id: string;
  request_id: string;
  tenant_id: string;
  caller_id: string;
  role: Role;
  tool: string;
  tool_version: string | null;
  action_class: "read" | "write" | null;
  purpose: string;
  correlation_id: string | null;
  idempotency_key: string;
  deadline_seconds: number;
  max_retries: number;
  simulate: Simulation;
  status: CallStatus;
  decision: { outcome: "allow" | "deny"; code: string | null; reason: string; policy_version: string } | null;
  stages: StageResult[];
  attempts: number;
  result: { content: { type: "text"; text: string }[]; structuredContent: Record<string, unknown> | null; isError: boolean } | null;
  error: { category: string; code: string; message: string; retryable: boolean } | null;
  arg_keys: string[];
  args_sha256: string;
  latency_ms: number | null;
  trace_id: string;
  created_at: string;
  completed_at: string | null;
};

export type ToolDefinition = {
  name: string; title: string; description: string;
  inputSchema: Record<string, unknown>; annotations: Record<string, boolean>; version: string;
};
export type ToolCatalogEntry = { tool: ToolDefinition; allowed_for_caller: boolean; reason: string };

export type AuditEvent = {
  id: string; event_type: string; created_at: string; request_id: string; correlation_id: string | null;
  tenant_id: string; caller_id: string; role: Role; tool: string; action_class: string | null;
  status: CallStatus | null; decision: "allow" | "deny" | null; code: string | null; policy_version: string;
  args_sha256: string; arg_keys: string[]; purpose: string; attempts: number; trace_id: string;
};

export type TaxonomyEntry = { category: string; retryable: boolean; http_status: number; meaning: string };
export type ApiOperation = { path: string; method: string; summary: string };
export type PolicySummary = {
  policy_version: string; max_arguments_bytes: number; max_argument_depth: number; max_deadline_seconds: number;
  max_retries_cap: number; rate_limit: { capacity: number; refill_per_second: number };
  tenant_tools: Record<string, string[]>; role_action_classes: Record<string, string[]>;
};
