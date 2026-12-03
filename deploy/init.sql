-- Schema for P19. The API also runs an idempotent create_all at start-up, so this file and the
-- ORM models in backend/app/db.py must stay equivalent.

CREATE TABLE IF NOT EXISTS tool_calls (
    id              VARCHAR(36) PRIMARY KEY,
    tenant_id       VARCHAR(80) NOT NULL,
    idempotency_key VARCHAR(128) NOT NULL,
    fingerprint     VARCHAR(64) NOT NULL,
    status          VARCHAR(24) NOT NULL,
    created_at      TIMESTAMPTZ DEFAULT now(),
    record          JSONB NOT NULL,
    CONSTRAINT uq_tool_call_idempotency UNIQUE (tenant_id, idempotency_key)
);
CREATE INDEX IF NOT EXISTS ix_tool_calls_tenant_id ON tool_calls (tenant_id);

-- Append-only audit log. Application code only inserts. Production should also revoke UPDATE and
-- DELETE from the service role; that grant is deferred to the platform team (see the runbook).
CREATE TABLE IF NOT EXISTS audit_events (
    id          VARCHAR(36) PRIMARY KEY,
    tenant_id   VARCHAR(80) NOT NULL,
    caller_id   VARCHAR(80) NOT NULL,
    created_at  TIMESTAMPTZ DEFAULT now(),
    event       JSONB NOT NULL
);
CREATE INDEX IF NOT EXISTS ix_audit_events_tenant_id ON audit_events (tenant_id);
CREATE INDEX IF NOT EXISTS ix_audit_events_caller_id ON audit_events (caller_id);

-- Tool-side effect ledger: one row per (tenant, tool, Idempotency-Key).
CREATE TABLE IF NOT EXISTS tool_side_effects (
    id              VARCHAR(36) PRIMARY KEY,
    tenant_id       VARCHAR(80) NOT NULL,
    tool            VARCHAR(64) NOT NULL,
    idempotency_key VARCHAR(128) NOT NULL,
    created_at      TIMESTAMPTZ DEFAULT now(),
    payload         JSONB NOT NULL,
    CONSTRAINT uq_side_effect UNIQUE (tenant_id, tool, idempotency_key)
);
CREATE INDEX IF NOT EXISTS ix_tool_side_effects_tenant_id ON tool_side_effects (tenant_id);
