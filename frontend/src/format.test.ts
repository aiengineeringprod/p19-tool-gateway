import { describe, expect, test } from "vitest";
import { STAGES, formatLatency, outcomeSentence, pathStates, presets, statusLabel, verdictOf } from "./format";
import type { StageResult, ToolCallRecord } from "./types";

function stage(name: StageResult["name"], outcome: StageResult["outcome"]): StageResult {
  return { name, outcome, code: null, detail: "", duration_ms: 0 };
}

function record(overrides: Partial<ToolCallRecord>): ToolCallRecord {
  return {
    id: "11111111-1111-1111-1111-111111111111", request_id: "r", tenant_id: "learning-lab", caller_id: "eng",
    role: "operator", tool: "lookup_order", tool_version: "1.0.0", action_class: "read", purpose: "test purpose",
    correlation_id: null, idempotency_key: "k", deadline_seconds: 2, max_retries: 1, simulate: "none",
    status: "succeeded", decision: null, stages: [], attempts: 1, result: null, error: null, arg_keys: [],
    args_sha256: "a", latency_ms: 3, trace_id: "t", created_at: "2026-12-03T10:00:00Z", completed_at: null,
    ...overrides,
  };
}

describe("request path states", () => {
  test("an empty record leaves every node idle", () => {
    const states = pathStates(null);
    expect(Object.keys(states)).toEqual(STAGES);
    expect(Object.values(states).every((state) => state === "idle")).toBe(true);
  });

  test("a denial lights the policy node as deny and leaves execute skipped", () => {
    const states = pathStates(record({
      status: "denied",
      stages: [stage("authenticate", "pass"), stage("policy", "deny"), stage("validate", "skip"), stage("execute", "skip"), stage("audit", "pass")],
    }));
    expect(states.policy).toBe("deny");
    expect(states.execute).toBe("skip");
    expect(verdictOf(record({ status: "denied" }))).toBe("deny");
  });

  test("a successful call passes every stage and resolves to allow", () => {
    const states = pathStates(record({ stages: STAGES.map((name) => stage(name, "pass")) }));
    expect(Object.values(states).every((state) => state === "pass")).toBe(true);
    expect(verdictOf(record({ status: "succeeded" }))).toBe("allow");
  });

  test("unknown outcome is a failure verdict, never an allow", () => {
    expect(verdictOf(record({ status: "unknown_outcome" }))).toBe("fail");
    expect(verdictOf(record({ status: "in_progress" }))).toBe("pending");
    expect(verdictOf(null)).toBe("pending");
  });
});

describe("labels and sentences", () => {
  test("every status has a readable label", () => {
    expect(statusLabel("unknown_outcome")).toBe("Unknown outcome");
    expect(statusLabel("rate_limited")).toBe("Rate limited");
    expect(statusLabel("mystery")).toBe("mystery");
  });

  test("denial sentence names the policy code", () => {
    const sentence = outcomeSentence(record({ status: "denied", decision: { outcome: "deny", code: "TOOL_NOT_ALLOWED", reason: "not in allowlist", policy_version: "v" } }));
    expect(sentence).toContain("TOOL_NOT_ALLOWED");
  });

  test("unknown outcome warns against blind retry", () => {
    expect(outcomeSentence(record({ status: "unknown_outcome" }))).toContain("do not blindly retry");
  });

  test("latency formats milliseconds and seconds", () => {
    expect(formatLatency(12.345)).toBe("12.3 ms");
    expect(formatLatency(2500)).toBe("2.50 s");
    expect(formatLatency(null)).toBe("-");
  });
});

describe("demo presets", () => {
  test("presets cover allow and deny expectations", () => {
    expect(presets.some((preset) => preset.expects === "allow")).toBe(true);
    expect(presets.filter((preset) => preset.expects === "deny").length).toBeGreaterThanOrEqual(3);
    expect(new Set(presets.map((preset) => preset.id)).size).toBe(presets.length);
  });
});
