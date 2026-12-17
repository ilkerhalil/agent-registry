-- Agent Manifest v0.2 ihracı: onaylanmış sürümün dışarıdan doğrulanabilir imzalı kaydı.
--
-- Kayıt tutulmasının sebebi: dosya kimsenin elinde kalmasa da "ne imzalandı" sorusu cevaplanabilsin.
-- `manifest_hash`, imzalanan JCS yükünün özeti; `payload` çözülmüş belge; `cose` imzalı zarf.
-- Sürüm sonradan yürürlükten çıksa bile bu satır silinmez: imza o günün kararını temsil eder.

CREATE TABLE IF NOT EXISTS agent_manifest_export (
    id BIGSERIAL PRIMARY KEY,
    tenant TEXT NOT NULL,
    agent TEXT NOT NULL,
    version TEXT NOT NULL,
    manifest_id UUID NOT NULL,
    manifest_hash TEXT NOT NULL,
    key_id TEXT NOT NULL,
    payload JSONB NOT NULL,
    cose BYTEA NOT NULL,
    actor TEXT NOT NULL,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE INDEX IF NOT EXISTS agent_manifest_export_version_idx
    ON agent_manifest_export (tenant, agent, version, created_at DESC);

CREATE INDEX IF NOT EXISTS agent_manifest_export_manifest_id_idx
    ON agent_manifest_export (manifest_id);
