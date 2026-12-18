-- Onay izi: onaylayanın taşıdığı roller kayıt anında yazılır. Rol etiketli onay
-- (`required_approver_roles`) bu sütuna bakar; eklenmeden önceki onaylar boş küme taşır.
ALTER TABLE promotion_approval ADD COLUMN IF NOT EXISTS approver_roles TEXT[] NOT NULL DEFAULT '{}';

-- Çözme talebi: acil durdurmayı sahip ekip (publisher) başlatır, güvenlik (security) onaylar.
-- Tek aktörün çözmesi kapalıdır: `:unfreeze` bir `request_id` ister, onaylayan talep sahibi
-- olamaz. Talepler append-only değil (durum ilerler), her adım `audit_event`e yazılır.
CREATE TABLE IF NOT EXISTS unfreeze_request (
    id           BIGSERIAL PRIMARY KEY,
    tenant       TEXT        NOT NULL,
    agent        TEXT        NOT NULL,
    requested_by TEXT        NOT NULL,
    reason       TEXT,
    status       TEXT        NOT NULL DEFAULT 'pending'
                 CHECK (status IN ('pending', 'approved', 'expired', 'cancelled')),
    created_at   TIMESTAMPTZ NOT NULL DEFAULT now(),
    expires_at   TIMESTAMPTZ NOT NULL,
    approved_by  TEXT,
    approved_at  TIMESTAMPTZ
);

CREATE INDEX IF NOT EXISTS unfreeze_request_open
    ON unfreeze_request (tenant, agent, status);
