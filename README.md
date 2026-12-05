# P19 | Tool Gateway

One gateway in front of every tool. Each call passes authentication, a deny-by-default allowlist,
payload bounds, JSON Schema validation, a rate limit, a deadline with bounded read retries, secret
redaction and an audit record. Tool calls follow MCP `tools/call` semantics (name, arguments, result
with `content`, `structuredContent` and `isError`).

## Run with Docker Compose (primary path)

```bash
cp .env.example .env          # then replace every placeholder with: openssl rand -hex 32
docker compose up --build -d
curl -s http://127.0.0.1:5219/api/v1/session   # 401 without a key; connect in the UI with P19_API_KEY
```

- Console: http://127.0.0.1:5219 (connect with `P19_API_KEY` from `.env`)
- Swagger UI: http://127.0.0.1:5219/docs (proxied to the API), raw spec at `/openapi.json`
- Jaeger traces: http://127.0.0.1:16719
- Readiness: `curl -s http://127.0.0.1:5219/health/ready`

> **Verification status:** in this build environment the Docker engine did not respond
> (`docker info` timed out), so `docker compose up` was **not run**. The stack was verified natively
> instead (see below and `docs/verification.md`). Run the command above to confirm Compose on your machine.

Tests inside the containers: `docker compose --profile test run --rm tests` and `docker compose --profile test run --rm ui-tests`.

## Screenshots

| Allowed read | Denied (unregistered tool) |
|---|---|
| ![Allowed read through the gateway](docs/screenshots/gateway-console-allow.png) | ![Denied before execution](docs/screenshots/gateway-console-deny.png) |

| Write timeout: unknown outcome | Audit trail |
|---|---|
| ![Unknown outcome](docs/screenshots/gateway-console-unknown-outcome.png) | ![Audit trail](docs/screenshots/audit-trail.png) |

| Knowledge base: About | Check My Understanding |
|---|---|
| ![About this project](docs/screenshots/knowledge-about.png) | ![Check My Understanding](docs/screenshots/check-my-understanding.png) |

More: [Code Explained](docs/screenshots/knowledge-code-explained.png),
[Tools & Frameworks](docs/screenshots/knowledge-tools.png),
[Term Glossary](docs/screenshots/knowledge-glossary.png),
[API Explorer](docs/screenshots/api-explorer.png),
[phone width](docs/screenshots/mobile-gateway.png).

## Architecture

```
 client ──X-API-Key──▶ FastAPI ── identity check (tenant/caller must match credential)
                          │
                          ▼
   ┌──────────────── Gateway pipeline (backend/app/gateway/gateway.py) ────────────────┐
   │ rate limit ─▶ idempotent begin ─▶ policy ─▶ validate ─▶ audit intent ─▶ execute ─▶ redact ─▶ audit │
   │                 (db)          allowlist   JSON Schema  (fail closed)  deadline    secrets   outcome  │
   │                              payload size                 retries    unknown     masked              │
   └──────────────────────────────────────────────────────────────────────────────────┘
                          │                                  │
              PostgreSQL: tool_calls, audit_events,   tools/: lookup_order, search_kb, create_ticket
              tool_side_effects (idempotency ledger)  (one adapter file per tool)
```

Details: [docs/architecture.md](docs/architecture.md). Decisions: [docs/ADR](docs/ADR).

## Local run without Docker (what was verified here)

Requirements: Python 3.11+, Node 22+, PostgreSQL 16 or 17.

```bash
# database
createdb p19   # or any PostgreSQL 16+ database; set DATABASE_URL accordingly

# API (from backend/)
python -m venv .venv && . .venv/bin/activate && pip install '.[test]'
export $(grep -v '^#' ../.env | xargs)   # local secrets only
export AUTH_KEYS="{\"$P19_API_KEY\":{\"tenant_id\":\"learning-lab\",\"caller_id\":\"local-engineer\",\"role\":\"operator\"},\"$P19_VIEWER_KEY\":{\"tenant_id\":\"learning-lab\",\"caller_id\":\"support-viewer\",\"role\":\"viewer\"},\"$P19_PARTNER_KEY\":{\"tenant_id\":\"partner-tenant\",\"caller_id\":\"partner-agent\",\"role\":\"viewer\"}}"
export DATABASE_URL=postgresql+asyncpg://USER:PASS@127.0.0.1:5432/p19
uvicorn app.main:app --host 127.0.0.1 --port 8219

# UI (from frontend/)
npm ci && P19_API_URL=http://127.0.0.1:8219 npm run dev   # http://127.0.0.1:5219
```

## Tests

```bash
# backend (from backend/). Database tests need a database whose name starts with p19_test.
TEST_DATABASE_URL=postgresql+asyncpg://USER:PASS@127.0.0.1:5432/p19_test python -m pytest -q
python -m eval.run_eval --load 300     # scenario regression + in-process latency probe

# frontend (from frontend/)
npm run typecheck && npm test && npm run build
P19_E2E_KEY=$P19_API_KEY npm run test:e2e   # Playwright, needs the API and UI running
node scripts/screenshots.mjs                # refreshes docs/screenshots (uses .env locally)
```

Vitest has a known issue in paths that contain `:`. Run it from a copy of `frontend/` whose path
has no colon if jsdom suites fail in your checkout.

## Security summary

- Deny by default: tools must be registered, in the tenant allowlist, and allowed for the role action class.
- Tenant identity comes only from the credential. A body that disagrees returns 403.
- Arguments are untrusted: `additionalProperties: false`, size and depth bounds, and validation errors
  never echo values.
- Knowledge-base text is fenced as `untrusted_content` and flagged in `structuredContent`.
- Secrets and e-mail addresses are redacted from results, audit fields and purposes.
- Audit is append-only at the application level, written before execution (fail closed) and after.
- Operator-only fault injection. Metrics are operator-only.

Full threat model, residual risks and troubleshooting: [docs/security-and-runbook.md](docs/security-and-runbook.md).

## Troubleshooting

| Symptom | Cause and fix |
|---|---|
| `AUTHENTICATION_REQUIRED` (401) | Missing or wrong `X-API-Key`. Use the value from `.env`. |
| `IDENTITY_MISMATCH` (403) | `tenant_id` or `caller_id` in the body does not match the key. |
| `SIMULATION_NOT_PERMITTED` (403) | `simulate` needs the operator key. |
| `VALIDATION_FAILED` (422) or status `rejected` | Arguments do not match the tool schema. Check the pointer in the message. |
| status `denied`, `TOOL_NOT_ALLOWED` | Tool unregistered, not in the tenant allowlist, or not allowed for the role. |
| `RATE_LIMITED` (429) | Token bucket empty for this tenant, caller and tool. Wait; the bucket refills. |
| `IDEMPOTENCY_CONFLICT` (409) | Same `Idempotency-Key` reused with a different payload. Use a new key. |
| status `unknown_outcome` | A write did not confirm. Do not re-run with a new key. Reconcile using the ticket ID or the ledger. |
| `/health/ready` returns 503 | PostgreSQL unreachable. Check `DATABASE_URL` and the database service. |
| UI shows "Connect" error | API not running or key not in `AUTH_KEYS`. Restart the API after editing `.env`. |

## Known limitations and deferred controls

- Compose was not run in the verification environment (Docker engine unresponsive). Native run only.
- Rate limiter and gateway state are per process. A multi-replica deployment needs a shared limiter.
- Audit append-only is enforced by application code. Revoke UPDATE and DELETE on `audit_events` in production.
- No retention job for tool results. Results are kept until a retention policy is implemented (deferred).
- MCP semantics are aligned and contract-tested with the official `mcp` SDK types. The MCP
  transport (JSON-RPC over stdio or HTTP) is not exposed. See ADR 0002.
- Azure: `deploy/azure/main.bicep` is a template only. It was not built, validated or deployed.
  Live Azure is not used here. Tools are fixture-backed.
- Performance numbers are in-process gateway overhead with an in-memory store, not a database or
  network benchmark. See `backend/eval/results.json`.

## Layout

```
backend/app/        main.py, config.py, contracts.py, db.py, memory_store.py, telemetry.py
backend/app/gateway/  gateway.py (pipeline) and one file per policy (allowlist, schema, payload,
                      ratelimit, timeout, redaction) plus audit.py and verdict.py
backend/app/tools/    base.py and one file per tool adapter; __init__.py registers them
backend/fixtures/     deterministic orders and knowledge-base articles
backend/eval/         scenarios.json (versioned), run_eval.py, results.json
backend/tests/        unit/, integration/ (PostgreSQL), adversarial/
frontend/             React + Vite console, Vitest, Playwright e2e and screenshot script
api/openapi.json      exported from the running API
deploy/               init.sql schema, azure/ Bicep template (not deployed)
docs/                 architecture, verification, security and runbook, ADRs, screenshots
```

<!-- COMPOSE_CI:START -->
## Portable Compose CI

The [Compose CI workflow](.github/workflows/compose-ci.yml) runs on pull requests,
pushes to `main`/`master`, and manual dispatch. It builds images, executes backend
and frontend tests, starts a fresh fixture stack, and checks readiness, OpenAPI
and Swagger through the UI proxy.
Browser scenarios are not part of this project's baseline CI gate.

Run the same checks from this project directory:

```bash
python3 .github/scripts/compose_ci.py --project-id p19
```

CI generates temporary credentials from `.env.example`; it does not read or
overwrite your `.env`. It removes only its own temporary Compose stack and volumes.
Safe summaries, redacted logs and available browser screenshots are written to
`ci-artifacts/` (git-ignored). No Azure credentials or paid model calls are required.

Workflow presence/configuration validation is not a hosted CI success claim,
live Azure verification or production certification.
<!-- COMPOSE_CI:END -->
