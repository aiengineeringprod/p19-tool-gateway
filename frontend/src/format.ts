import type { CallStatus, StageName, ToolCallRecord } from "./types";

export const STAGES: StageName[] = ["authenticate", "policy", "validate", "execute", "audit"];

export const stageLabel: Record<StageName, string> = {
  authenticate: "Authenticate",
  policy: "Policy",
  validate: "Validate",
  execute: "Execute",
  audit: "Audit",
};

export type NodeState = "idle" | "pass" | "deny" | "fail" | "skip";
export type Verdict = "allow" | "deny" | "fail" | "pending";

const statusText: Record<CallStatus, string> = {
  in_progress: "In progress",
  succeeded: "Succeeded",
  denied: "Denied",
  rejected: "Rejected",
  rate_limited: "Rate limited",
  failed: "Failed",
  timed_out: "Timed out",
  unknown_outcome: "Unknown outcome",
};

export function statusLabel(status: string): string {
  return statusText[status as CallStatus] ?? status;
}

/** Map each pipeline stage to the state the animated request path should show. */
export function pathStates(record?: Pick<ToolCallRecord, "stages"> | null): Record<StageName, NodeState> {
  const states = Object.fromEntries(STAGES.map((name) => [name, "idle"])) as Record<StageName, NodeState>;
  for (const stage of record?.stages ?? []) {
    states[stage.name] = stage.outcome;
  }
  return states;
}

/** The overall verdict shown at the end of the path. */
export function verdictOf(record?: Pick<ToolCallRecord, "status"> | null): Verdict {
  if (!record) return "pending";
  if (record.status === "in_progress") return "pending";
  if (record.status === "succeeded") return "allow";
  if (["denied", "rejected", "rate_limited"].includes(record.status)) return "deny";
  return "fail";
}

export function outcomeSentence(record: ToolCallRecord): string {
  if (record.status === "succeeded") {
    return `Succeeded in ${record.attempts} attempt${record.attempts === 1 ? "" : "s"}.`;
  }
  if (record.decision?.outcome === "deny") {
    return `Denied by ${record.decision.code}: ${record.decision.reason}.`;
  }
  if (record.status === "rejected") {
    return `Rejected before execution: ${record.error?.code ?? "validation failed"}.`;
  }
  if (record.status === "unknown_outcome") {
    return "The write did not confirm. The side effect may have happened, so do not blindly retry.";
  }
  if (record.status === "timed_out") {
    return `The read exceeded its ${record.deadline_seconds}s deadline after ${record.attempts} attempt(s).`;
  }
  return record.error?.message ?? statusLabel(record.status);
}

export function formatLatency(ms: number | null | undefined): string {
  if (ms === null || ms === undefined) return "-";
  return ms < 1000 ? `${ms.toFixed(1)} ms` : `${(ms / 1000).toFixed(2)} s`;
}

export function shortId(value: string, length = 8): string {
  return value.slice(0, length);
}

export type Preset = {
  id: string;
  label: string;
  expects: "allow" | "deny";
  tool: string;
  arguments: Record<string, unknown>;
  simulate?: "transient_once" | "timeout" | "unavailable";
  deadline?: number;
  maxRetries?: number;
};

export const presets: Preset[] = [
  { id: "read-ok", label: "Allowed read", expects: "allow", tool: "lookup_order", arguments: { order_id: "ORD-1001" } },
  { id: "unknown-tool", label: "Denied: unregistered tool", expects: "deny", tool: "delete_account", arguments: {} },
  { id: "schema", label: "Denied: schema violation", expects: "deny", tool: "lookup_order", arguments: { order_id: "ORD-1001", tenant_id: "partner-tenant" } },
  { id: "oversized", label: "Denied: oversized input", expects: "deny", tool: "search_kb", arguments: { query: "refund ".repeat(1600) } },
  { id: "retry", label: "Transient read, retried", expects: "allow", tool: "lookup_order", arguments: { order_id: "ORD-1002" }, simulate: "transient_once", maxRetries: 1 },
  { id: "unknown", label: "Write timeout: unknown outcome", expects: "allow", tool: "create_ticket", arguments: { title: "Printer on fire", priority: "high" }, simulate: "timeout", deadline: 0.2, maxRetries: 2 },
];

export function presetById(id: string): Preset | undefined {
  return presets.find((preset) => preset.id === id);
}
