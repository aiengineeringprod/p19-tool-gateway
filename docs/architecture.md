# Architecture

## Context

A tool gateway sits between agents (or any client) and the tools they may use. The gateway is the
only path to a tool. It decides, records and returns one MCP-shaped result per call.

```
   client (agent, UI, tests)
        │  X-API-Key, Idempotency-Key, JSON body
        ▼
 ┌─────────────────────────────────────────────────────────────┐
 │ FastAPI (app/main.py)                                       │
 │   body size limit ─ authenticate ─ identity match ─ simulate │
 │        │                                                    │
 │        ▼                                                    │
 │ Gateway (app/gateway/gateway.py)                            │
 │   1 rate limit        policy_ratelimit.py   (before any record)
 │   2 idempotent begin  db.py                                  │
 │   3 authenticate      (already matched)                      │
 │   4 policy            policy_allowlist.py, policy_payload.py │
 │   5 validate          policy_schema.py                       │
 │   6 audit intent      audit.py  (fail closed)                │
 │   7 execute           policy_timeout.py + tools/*.py         │
 │   8 redact            policy_redaction.py                    │
 │   9 audit completion  audit.py                               │
 │  10 persist record    db.py                                  │
 └─────────────────────────────────────────────────────────────┘
        │                         │
        ▼                         ▼
  PostgreSQL 16              Tool adapters
  tool_calls                 lookup_order (read)
  audit_events (append)      search_kb (read, untrusted output)
  tool_side_effects          create_ticket (write, ledger)
```

## Stage order and why

The order is fixed and recorded in each record's `stages` array. It is a design decision (ADR 0001).

1. **Rate limit first**, before a record exists. A refused call leaves no idempotency entry, so the
   client can retry with the same key.
2. **Policy before schema.** A caller who is not allowed learns nothing about argument rules, and no
   parsing effort is spent on forbidden calls.
3. **Schema before execution**, with messages that name pointers and keywords only.
4. **Audit intent before any side effect** (fail closed). If the audit sink is down, the tool does not run.
5. **Execution under one deadline.** Reads may retry within the remaining budget. Writes never
   re-run; a timeout is `unknown_outcome`.
6. **Redaction on the way out**, so the result, the audit fields and the logs see masked values.
7. **Audit completion**, and the record is stored. A completion-write failure is visible on the
   `audit` stage. It is not hidden.

## Data model

| Table | Purpose | Notes |
|---|---|---|
| `tool_calls` | One record per accepted call, keyed by `(tenant, Idempotency-Key)` | Stores the record JSON with stages and result. Arguments are not stored. |
| `audit_events` | Structured events: `tool_call.denied`, `tool_call.intent`, `tool_call.completed`, `tool_call.rate_limited` | Holds argument digests and key names only. Append-only by application code. |
| `tool_side_effects` | Ledger for writes, keyed by `(tenant, tool, Idempotency-Key)` | Makes a repeated write return the original result. |

`deploy/init.sql` and the ORM models in `app/db.py` must stay equivalent.

## Contracts

- Request: `ToolCallRequest` (`extra=forbid`). Fields: `tool`, `arguments`, `tenant_id`, `caller_id`,
  `purpose`, `correlation_id`, `deadline_seconds`, `max_retries`, `simulate`.
- Result: `ToolCallRecord` with `status`, `decision`, `stages`, `attempts`, `result` (MCP
  `CallToolResult`: `content`, `structuredContent`, `isError`), `error` and evidence IDs (`request_id`,
  `trace_id`, `args_sha256`).
- Catalogue: MCP `Tool` definitions with `annotations` (`readOnlyHint` derived from the action class)
  and `allowed_for_caller`.
- Errors: `{"error":{"code","message"},"request_id"}`. Tool outcomes are records, returned with 201.

## Extending the gateway

- New tool: add `app/tools/<name>.py` implementing `ToolAdapter` (definition, `action_class`, JSON
  Schema, `execute`). Register it in `app/tools/__init__.py`, then add it to tenant allowlists in
  configuration and to `app/main.py` `SOURCE_MODULES` if it should appear in Code Explained.
- New policy: add `app/gateway/policy_<name>.py` returning a `Verdict`, then call it from the
  pipeline in `gateway.py` at the right stage. Add unit tests and a scenario.

## Runtime and deployment

- One API worker in Compose. Idempotency and audit live in PostgreSQL, so the API is replaceable.
  The rate limiter and the retry state are per process (deferred: shared limiter).
- The UI container (nginx) serves static files and proxies `/api`, `/health`, `/openapi.json`,
  `/docs`, `/metrics` to the API. The API port is not published.
- Telemetry: spans via OpenTelemetry (OTLP when `OTEL_EXPORTER_OTLP_ENDPOINT` is set), counters and
  histograms via `prometheus-client` at `/metrics` for operators.
