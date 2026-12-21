-- Çalışma zamanı insan onayı: gateway/platform onayı yerine registry'nin kendi tek kullanımlık kaydı.
CREATE TABLE IF NOT EXISTS runtime_approval (
    id           BIGSERIAL PRIMARY KEY,
    tenant       TEXT        NOT NULL,
    trace_id     TEXT        NOT NULL,
    tool         TEXT        NOT NULL,
    args_digest  TEXT        NOT NULL,
    state        TEXT        NOT NULL DEFAULT 'pending',
    requested_by TEXT        NOT NULL,
    requested_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    expires_at   TIMESTAMPTZ NOT NULL,
    decided_by   TEXT,
    decided_at   TIMESTAMPTZ,
    decision_reason TEXT,
    consumed_at  TIMESTAMPTZ,
    CONSTRAINT runtime_approval_state_chk
        CHECK (state IN ('pending', 'approved', 'denied', 'consumed'))
);
CREATE INDEX IF NOT EXISTS runtime_approval_trace_idx ON runtime_approval (tenant, trace_id);
