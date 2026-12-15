-- MCP şema gözlemleri: bir runtime, sunucudan okuduğu aracın şema hash'ini bildirir.
--
-- Onay `tool_catalog.schema_hash`'te durur; gözlem buraya yazılır ve karşılaştırılır.
-- Drift ancak bu satırlar sayesinde registry'de görünür — bugüne kadar yalnız runner
-- kilit yazarken fark ediliyordu.

CREATE TABLE IF NOT EXISTS tool_observation (
    id          BIGSERIAL PRIMARY KEY,
    tenant      TEXT        NOT NULL,
    tool        TEXT        NOT NULL,
    schema_hash TEXT        NOT NULL,
    -- MCP sunucusu: taşıma bağımsız kimlik (stdio komutu ya da http ucu) parmak izi.
    server      TEXT,
    fingerprint TEXT,
    observed_by TEXT,
    observed_at TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE INDEX IF NOT EXISTS tool_observation_latest
    ON tool_observation (tenant, tool, observed_at DESC);
