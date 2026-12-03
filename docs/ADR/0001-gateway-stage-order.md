# ADR 0001: Fixed gateway stage order with audit before side effects

## Status
Accepted for the P19 learning project.

## Context
A tool gateway must decide, validate, execute and record every call. The order of these steps
changes what leaks, what runs and what can be proven afterwards.

## Decision
The pipeline runs in this order: rate limit, idempotent begin, policy (allowlist, payload bounds),
schema validation, audit intent (fail closed), execution under one deadline, redaction, audit
completion, then persistence. Each stage's outcome is recorded in the record.

## Consequences
- Callers learn nothing about argument rules if they are not allowed to call the tool.
- A denied or refused call never reaches the tool, and it is still audited.
- If the audit store is unavailable, no side effect happens.
- Rate-limited calls leave no idempotency record, so a retry with the same key works.
- A replay of a completed call still counts against the rate limit. This is accepted and documented.

## Alternatives considered
- Schema before policy: rejected. It reveals argument rules to unauthorised callers and spends work on forbidden calls.
- Audit after execution only: rejected. A crash after a side effect would leave no evidence.
