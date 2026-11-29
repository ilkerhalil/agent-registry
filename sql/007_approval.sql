-- Dört göz onayı: terfi talebi pending açılır, farklı aktörler onaylar.
ALTER TABLE promotion ADD COLUMN IF NOT EXISTS env TEXT NOT NULL DEFAULT 'prod';
ALTER TABLE promotion ADD COLUMN IF NOT EXISTS requested_by TEXT;

ALTER TABLE promotion DROP CONSTRAINT IF EXISTS promotion_decision_chk;
ALTER TABLE promotion ADD CONSTRAINT promotion_decision_chk
    CHECK (decision IN ('pending', 'approved', 'rejected'));

CREATE TABLE IF NOT EXISTS promotion_approval (
    id           BIGSERIAL PRIMARY KEY,
    promotion_id BIGINT      NOT NULL REFERENCES promotion(id) ON DELETE CASCADE,
    actor        TEXT        NOT NULL,
    decision     TEXT        NOT NULL DEFAULT 'approved',
    created_at   TIMESTAMPTZ NOT NULL DEFAULT now(),
    CONSTRAINT promotion_approval_uniq UNIQUE (promotion_id, actor),
    CONSTRAINT promotion_approval_decision_chk CHECK (decision IN ('approved', 'rejected'))
);
