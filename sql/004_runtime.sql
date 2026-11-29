-- Çalışma zamanı attestation'ı: runtime hangi sürümü/hash'i yüklediğini bildirir.
-- Kapsama metriği buradan hesaplanır; denetim izi ayrıca audit_event'e yazılır.
CREATE TABLE IF NOT EXISTS runtime_attestation (
    id            BIGSERIAL PRIMARY KEY,
    agent_id      BIGINT      NOT NULL REFERENCES agent(id) ON DELETE RESTRICT,
    version_id    BIGINT      NOT NULL REFERENCES agent_version(id) ON DELETE RESTRICT,
    tenant        TEXT        NOT NULL,
    env           TEXT        NOT NULL,
    region        TEXT        NOT NULL DEFAULT 'default',
    manifest_hash TEXT        NOT NULL,
    run_id        TEXT        NOT NULL,
    reported_by   TEXT        NOT NULL,
    reported_at   TIMESTAMPTZ NOT NULL DEFAULT now(),
    CONSTRAINT runtime_attestation_run_uniq UNIQUE (run_id)
);

CREATE INDEX IF NOT EXISTS runtime_attestation_lookup
    ON runtime_attestation (agent_id, env, reported_at);
