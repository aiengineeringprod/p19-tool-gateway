# Verification

## Current fixture container release (2026-12-06)

[Source-matched report](../../../quality/ci-checks/p19-browser-release/results.json):
**87 backend / 12 frontend / 7 browser tests passed, zero skipped**.
Compose configuration, runtime/test image builds, readiness, OpenAPI/Swagger,
browser scenarios and cleanup passed. Eleven fresh README-linked screenshots
are persisted in `docs/screenshots/`.

The browser exercises allow/deny decisions, write-timeout unknown outcomes without
blind retries, audit events, learning/source/API menus, seven-answer quiz grading
and mobile layout. `P19_API_KEY` is the canonical process credential;
`P19_E2E_KEY` remains an alias.

The [initial failed attempt](../../../quality/ci-checks/p19-browser-release/attempt-ci-p19-9c7e220e8882-results.json)
and its logs are retained: recursive JSON encoding preceded the nesting guard.
Depth is now checked before serialization; the existing 5,000-level regression
passes in Python 3.11. Targeted Ruff checks passed. Both temporary stacks and
their volumes were removed.

Repeat from this project:

```bash
python3 .github/scripts/compose_ci.py --project-id p19 --browser
```

This was an isolated working-tree fixture run, not hosted Actions, a clean-checkout
release, live Azure verification or independent acceptance. Existing databases
were untouched. Historical scenario/load measurements below were not rerun.

## Historical native verification

This document maps each PRD acceptance criterion and functional requirement to the test or evidence
that covers it, and states what was run. Results are from the build environment recorded below.

## Environment and what was run

| Check | Status | Notes |
|---|---|---|
| Docker Compose (`docker compose config`, `up --build -d`, `/health/ready`) | **Not run** | `timeout 15 docker info` did not respond ("Cannot connect to the Docker daemon"). The daemon was not restarted, per the brief. Compose files were written but not validated. |
| Backend pytest with PostgreSQL | **Passed**: 87 tests | Native PostgreSQL 17.11 on 127.0.0.1:55443, database `p19_test`. |
| Backend pytest without a database | **Passed**: 79, 8 skipped | The 8 skipped are the `db` marker tests, which need `TEST_DATABASE_URL`. |
| Backend `ruff check` | **Passed** | Line length 120. |
| Scenario regression (`python -m eval.run_eval --load 300`) | **15/15 scenarios passed** | Dataset `backend/eval/scenarios.json` version 1.0.0. |
| Frontend `tsc --noEmit` | **Passed** | Run in the project folder. |
| Frontend Vitest | **Passed**: 12 tests, 2 files | Run from a colon-free mirror copy of `frontend/` under the session scratchpad, because the workspace path contains `:` and breaks Vitest jsdom suites. |
| Frontend `npm run build` | **Passed** | Run in place. |
| Playwright end-to-end | **Passed**: 7 tests | Against the native API on 8219 and the Vite preview on 5219. Operator key read from `.env`. |
| Playwright screenshots | **11 captured** | `docs/screenshots/`, via `node scripts/screenshots.mjs`. |
| OpenAPI export | **Done** | `api/openapi.json`, 11 paths, from the running API. |
| Azure (Bicep build, deployment, live Azure OpenAI) | **Not run** | Not reachable from this environment. Fixture tools only. |
| Jaeger trace export via OTLP | **Not run** | Spans are asserted in-process (`test_gateway_emits_ingress_policy_validation_execution_and_audit_spans`). No collector ran. |

## Acceptance criteria (PRD section 12)

| Criterion | Evidence | Result |
|---|---|---|
| Setup and execution from a clean checkout using documented commands | README "Run with Docker Compose" and "Local run". Native run was executed from `backend/` and `frontend/`. | Native: verified. Compose: not run. |
| API contracts and configuration are versioned | `CONTRACT_VERSION` (`p19.tool-gateway/v1`), `policy_version` on every decision and audit event, per-tool `version`, `api/openapi.json`. Tests: `test_tool_definitions_are_valid_mcp_tools`, `test_results_are_valid_mcp_call_tool_results`, `test_every_operation_has_a_summary_and_tags`. | Verified |
| At least 10 positive, negative and boundary test cases | 40+ cases. Examples: `test_payload_size_boundary`, `test_retry_bounds_are_enforced`, `test_deadline_bounds_are_enforced`, `test_schema_rejects_invalid_arguments` (parametrised), `test_allowlist_is_deny_by_default` (parametrised), `test_unknown_request_fields_are_refused`. | Verified |
| Authorization and tenant isolation tests pass | `test_allowlist_is_deny_by_default`, `test_unknown_tenant_is_denied`, `test_partner_tenant_cannot_use_a_write_tool_or_see_other_tenants_orders`, `test_body_tenant_cannot_spoof_another_tenant`, `test_tenant_in_arguments_is_rejected_by_schema`, `test_viewer_cannot_request_fault_simulation`, `test_tenant_isolation_on_reads` (PostgreSQL), `test_audit_is_scoped_to_caller_for_viewers` (PostgreSQL), `test_viewer_cannot_read_other_callers_audit_events`. | Verified |
| Timeout, retry and unknown-outcome behaviour demonstrated | `test_transient_read_failure_is_retried_within_budget`, `test_transient_read_failure_without_retries_fails_safely`, `test_read_timeout_reports_timed_out_after_deadline`, `test_write_timeout_is_unknown_outcome_and_never_retried`, `test_unavailable_write_is_failed_not_retried_automatically`, `test_stale_in_progress_call_is_reconciled_to_unknown_outcome` (PostgreSQL). Scenarios `retry-transient-read`, `timeout-read`, `write-timeout-unknown`, `write-unavailable-not-retried`. | Verified |
| Traces and operational metrics are queryable | `test_gateway_emits_ingress_policy_validation_execution_and_audit_spans`; `/metrics` returned `p19_tool_calls_total`, `p19_policy_denials` and the latency histogram; operator-only (`test_metrics_are_operator_only`). Jaeger UI query not exercised. | Partly verified (Jaeger not run) |
| README includes architecture, local run, test, security and troubleshooting | README sections: Architecture, Local run, Tests, Security summary, Troubleshooting. Threat model in `docs/security-and-runbook.md`. | Verified by inspection |
| Known limitations and deferred production controls documented | README "Known limitations and deferred controls"; `docs/security-and-runbook.md` residual risks. | Verified by inspection |

## Functional requirements (PRD section 5)

| Requirement | Evidence |
|---|---|
| 1. Validated request with tenant, caller, purpose and correlation metadata | `test_request_rejects_unknown_fields`, `test_tool_name_pattern_rejects_bad_names`, `test_personal_data_in_purpose_is_masked_in_the_audit_log`, `test_bad_idempotency_key_is_refused` |
| 2. Execute through explicit, versioned contracts | Tool definitions carry MCP `name`, `title`, `description`, `inputSchema`, `annotations` and `version`. `test_tool_definitions_are_valid_mcp_tools` validates them against `mcp.types.Tool`. |
| 3. Validate all externally supplied proposals | `test_schema_rejects_invalid_arguments`, `test_schema_errors_do_not_echo_values`, `test_schema_violation_is_rejected_before_execution`, `test_oversized_arguments_are_refused_before_the_tool_runs`, `test_deeply_nested_arguments_are_refused` |
| 4. Deadlines, budgets, retry limits and cancellation | `test_deadline_is_clamped`, `test_retry_policy_only_retries_reads_within_budget`, `test_read_timeout_reports_timed_out_after_deadline` (cancellation via `asyncio.wait_for`), argument size budget `test_payload_size_boundary` |
| 5. Persist state for idempotency, recovery and audit | `test_gateway_round_trip_persists_record_and_audit`, `test_idempotency_replay_and_conflict`, `test_side_effect_ledger_runs_once_per_key`, `test_stale_in_progress_call_is_reconciled_to_unknown_outcome`, `test_http_flow_over_postgres` |
| 6. Structured result with status, evidence and actionable codes | Record `status`, `stages`, `decision`, `result` (MCP shape), `error` with category and code. `test_successful_read_records_every_stage_and_an_audit_pair`, `test_policy_denial_never_runs_the_tool`. |
| 7. Health, readiness and metrics | `/health/live`, `/health/ready` (`test_database_is_ready`, `test_http_flow_over_postgres`), `/metrics` (`test_metrics_are_operator_only`) |
| 8. Deterministic fixtures and replayable scenarios | `backend/fixtures/*.json`, `backend/eval/scenarios.json`, `test_versioned_regression_scenarios_all_pass`, `python -m eval.run_eval` writes `eval/results.json` |

## Security and adversarial coverage (PRD section 9 and 11)

Prompt injection in retrieved content, oversized and deep input, unauthorised tools, tenant
spoofing, simulation by a viewer, secret leakage in results, error-message echoing, personal data in
audit, bad credentials, unknown fields, malformed idempotency keys, and a pathological JSON body are
all tested in `backend/tests/adversarial/test_adversarial.py`. Each runs against the real FastAPI
app with the in-memory store, so no database is needed.

Notable results:
- A 9 KB argument returns `PAYLOAD_TOO_LARGE` and the tool never runs (attempts 0).
- A 3000-deep JSON array in the request body returns 400 or 422, never 500.
- A knowledge-base document telling the model to create a ticket cannot cause a viewer to create one.
- An API key placed in a search query is masked in the result and absent from the audit log.

## Latency and load (declared workload)

`python -m eval.run_eval --load 300` ran 300 read calls at concurrency 8 against the
in-process gateway with the in-memory store (fixture tool, no network, Python 3.14 on macOS).
The figures are in `backend/eval/results.json`. They measure gateway overhead only. They are not
a database or network benchmark, and no HTTP load test was run.

## Known gaps in this evidence

- No Compose run, no container image build, no `docker compose` health check.
- No Jaeger or OTLP collector run.
- No live Azure OpenAI or Azure deployment. Tools are fixture-backed by design.
- No HTTP-level load test. Concurrency was exercised in-process only.
- The MCP transport was not exercised. Results are checked against `mcp.types` models only.
