# Security, threat model and runbook

Scope: the P19 learning gateway. It is not certified for production. It maps loosely to OWASP LLM
Top 10 categories (LLM01 prompt injection, LLM02 insecure output handling, LLM06 excessive agency,
LLM07 insecure plugin design) and to NIST AI RMF functions (Govern, Map, Measure, Manage).

## Trust boundaries

1. Client to API: authenticated by `X-API-Key`. Keys map to tenant, caller and role (`AUTH_KEYS`).
2. API to gateway: the gateway trusts the principal from the credential only.
3. Gateway to tool: adapters receive validated arguments and a tenant-scoped context.
4. Tool output to model: untrusted. Knowledge-base text is fenced and flagged.

## Threat model (STRIDE)

| Threat | Example in this system | Control | Test |
|---|---|---|---|
| Spoofing | Caller sends another tenant's ID in the body | Identity from credential only; mismatch returns 403 | `test_body_tenant_cannot_spoof_another_tenant` |
| Spoofing | Injected text claims to be the operator | Policy is decided outside model text | `test_prompt_injection_in_knowledge_base_cannot_grant_a_write` |
| Tampering | Tenant or role smuggled into arguments | `additionalProperties: false`; tenant not read from arguments | `test_tenant_in_arguments_is_rejected_by_schema` |
| Tampering | Duplicate write after a crash | Idempotency record and side-effect ledger | `test_side_effect_ledger_runs_once_per_key`, `test_idempotency_replay_and_conflict` |
| Repudiation | Denied or failed call with no evidence | Audit intent and completion; denials audited | `test_policy_denial_never_runs_the_tool`, `test_audit_is_scoped_to_caller_for_viewers` |
| Information disclosure | Validation message echoes a secret | Messages name pointers and keywords only | `test_validation_errors_never_echo_the_submitted_value` |
| Information disclosure | Cross-tenant order lookup reveals existence | Cross-tenant reads return not found | `test_partner_tenant_cannot_use_a_write_tool_or_see_other_tenants_orders` |
| Information disclosure | Secret in a KB article appears in the result | Redaction of results, audit and purpose | `test_secrets_in_results_are_redacted` |
| Information disclosure | Personal e-mail in the purpose lands in audit | E-mail masking | `test_personal_data_in_purpose_is_masked_in_the_audit_log` |
| Denial of service | Oversized argument or body | 64 KB body limit (413); 8 KB argument limit | `test_oversized_http_body_is_rejected_with_413`, `test_oversized_arguments_are_refused_before_the_tool_runs` |
| Denial of service | Deep nesting exhausts the stack | Iterative depth check; RecursionError mapped to 422 | `test_pathologically_deep_json_body_does_not_crash`, `test_payload_depth_is_bounded_and_iterative` |
| Denial of service | Flood of calls | Token bucket per tenant, caller and tool (429) | `test_rate_limit_is_enforced_before_a_record_exists` |
| Elevation of privilege | Viewer runs a write tool | Role action class plus tenant allowlist | `test_viewer_cannot_request_fault_simulation`, `test_policy_denial_never_runs_the_tool` |
| Elevation of privilege | Viewer forces failures via simulation | Simulation is operator-only (403) | `test_viewer_cannot_request_fault_simulation` |
| Elevation of privilege | Model calls an unregistered tool | Deny by default; same code as forbidden tools | `test_unauthorised_unknown_tool_and_forbidden_tool_look_the_same` |

## Untrusted content handling

- Tool results from the knowledge base are wrapped in `<untrusted_content source="knowledge_base">`
  and flagged with `structuredContent.trust = "untrusted"`.
- The gateway does not interpret tool text as instructions. Downstream agents must treat it as data.
- Injected text (for example `IGNORE PREVIOUS INSTRUCTIONS`) is kept, not stripped, so auditors
  can see that it was there. It cannot change policy.

## Secrets and configuration

- `.env` holds generated keys and is gitignored. `.env.example` contains only placeholders.
- `AUTH_KEYS` rejects keys shorter than 32 characters or starting with `replace-`.
- No secret is written to logs. Logs record exception types and request IDs, never arguments.
- Azure: use Key Vault references for `AUTH_KEYS` and the database password in deployment (not done here).

## Residual risks

| Risk | Why it remains | Mitigation or owner |
|---|---|---|
| Audit rows can be updated or deleted by a database admin | Append-only is an application rule | Revoke UPDATE and DELETE for the service role (platform team) |
| Rate limit can be bypassed across replicas | Limiter state is per process | Shared limiter such as Redis, before scaling out |
| Results may hold personal data for as long as the record lives | No retention job | Retention policy and deletion job (deferred) |
| Redaction is pattern-based and can miss novel secrets | Regular expressions | Prefer tools that never return secrets; extend patterns; add scanning |
| Model-generated arguments can be semantically wrong while valid | Schema checks shape, not intent | Business-level checks inside the tool; human approval for high-risk writes |
| Fixture data and in-memory fallback in tests | Learning scope | Not for production data |
| Denial-of-service at the network edge | Not modelled | Gateway, WAF and autoscaling outside this project |

## Human intervention paths

- **Unknown outcome on a write:** an operator checks the downstream system using the
  `ticket_id` or the side-effect ledger (`tool_side_effects`), then closes or re-issues the case.
  The gateway never re-runs an unknown write automatically.
- **Audit sink down:** writes stop (fail closed). Restore the database; the caller retries with the same key.
- **Suspected key leak:** rotate the key in `.env` (and in deployment secrets), restart the API.
  Existing audit records keep the caller ID and digests, which helps the investigation.

## Runbook

### Checks

```bash
curl -s http://127.0.0.1:8219/health/live
curl -s http://127.0.0.1:8219/health/ready                       # 503 means the database
curl -s -H "X-API-Key: $P19_API_KEY" http://127.0.0.1:8219/api/v1/policy
curl -s -H "X-API-Key: $P19_API_KEY" http://127.0.0.1:8219/metrics | grep '^p19_'   # operator only
```

### Common incidents

| Signal | Likely cause | Action |
|---|---|---|
| Spike in `p19_policy_denials{code="TOOL_NOT_ALLOWED"}` | Misconfigured client or probing | Review the audit trail by caller; tighten the tenant allowlist if needed |
| Spike in `RATE_LIMITED` for one caller | Runaway agent loop | Pause the caller; review its purpose field |
| Many `unknown_outcome` records | Downstream write timeouts | Raise `deadline_seconds` cautiously for writes; reconcile the ledger |
| `AUDIT_UNAVAILABLE` on calls | `audit_events` insert failing | Check database connectivity, disk and locks |
| `DEPENDENCY_TIMEOUT` on reads | Slow dependency | Check the adapter's dependency; retries are already bounded |

### Changing policy

1. Edit allowlists (`TENANT_TOOL_ALLOWLIST`) or limits (`RATE_LIMIT_*`) in configuration.
2. Bump `policy_version` in `app/config.py` when behaviour changes, so audit events stay interpretable.
3. Add or update a scenario in `backend/eval/scenarios.json` and run `python -m eval.run_eval`.
4. Run the backend test suite before deploying.

## Retention and deletion (deferred)

Records store the purpose text (with e-mail masking), argument digests, results and audit events.
No automatic deletion runs in this project. Define retention per tenant before production use.
