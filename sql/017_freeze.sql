-- Acil durdurma: ajan/kiracı dondurma olayları (append-only) ve türetilmiş durum görünümü.
-- Freeze/unfreeze iki ayrı INSERT'tir; hiçbir satır güncellenmez.

CREATE TABLE IF NOT EXISTS revocation_event (
  id     bigserial PRIMARY KEY,
  tenant text NOT NULL,
  name   text NOT NULL,
  frozen boolean NOT NULL,
  reason text,
  actor  text NOT NULL,
  ts     timestamptz NOT NULL DEFAULT now()
);

CREATE INDEX IF NOT EXISTS revocation_event_tenant_name_idx
  ON revocation_event (tenant, name, id DESC);

-- "Şu anda dondurulmuş mu?" sorusunun tek kaynağı: her (tenant, name) için son olay.
CREATE OR REPLACE VIEW agent_freeze_state AS
SELECT DISTINCT ON (tenant, name)
       tenant, name, frozen, reason, actor, ts
  FROM revocation_event
 ORDER BY tenant, name, id DESC;
