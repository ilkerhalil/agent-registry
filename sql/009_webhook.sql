-- Lifecycle webhook'ları: audit olayı outbox'a düşer, CLI imzalı teslim eder.
CREATE TABLE IF NOT EXISTS webhook (
    id         BIGSERIAL PRIMARY KEY,
    tenant     TEXT        NOT NULL DEFAULT '*',
    name       TEXT        NOT NULL,
    url        TEXT        NOT NULL,
    secret     TEXT        NOT NULL,
    events     JSONB       NOT NULL DEFAULT '[]'::jsonb,
    active     BOOLEAN     NOT NULL DEFAULT TRUE,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    CONSTRAINT webhook_tenant_name_uniq UNIQUE (tenant, name)
);

CREATE TABLE IF NOT EXISTS webhook_delivery (
    id              BIGSERIAL PRIMARY KEY,
    webhook_id      BIGINT      NOT NULL REFERENCES webhook(id) ON DELETE CASCADE,
    event_id        BIGINT      NOT NULL REFERENCES audit_event(id) ON DELETE RESTRICT,
    status          TEXT        NOT NULL DEFAULT 'pending',
    attempts        INT         NOT NULL DEFAULT 0,
    last_error      TEXT,
    next_attempt_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    created_at      TIMESTAMPTZ NOT NULL DEFAULT now(),
    delivered_at    TIMESTAMPTZ,
    CONSTRAINT webhook_delivery_uniq UNIQUE (webhook_id, event_id),
    CONSTRAINT webhook_delivery_status_chk CHECK (status IN ('pending', 'delivered', 'failed'))
);

CREATE INDEX IF NOT EXISTS webhook_delivery_due
    ON webhook_delivery (status, next_attempt_at);

-- Her audit olayı, eşleşen aktif webhook'lar için bir teslim satırı açar.
CREATE OR REPLACE FUNCTION audit_event_enqueue_webhooks() RETURNS trigger AS $$
BEGIN
    INSERT INTO webhook_delivery (webhook_id, event_id)
    SELECT w.id, NEW.id
      FROM webhook w
     WHERE w.active
       AND (w.events = '[]'::jsonb OR w.events ? NEW.action)
       AND (
           w.tenant = '*'
           OR w.tenant = COALESCE(NEW.detail->>'tenant', split_part(NEW.object_id, '/', 1))
       )
    ON CONFLICT (webhook_id, event_id) DO NOTHING;
    RETURN NEW;
END;
$$ LANGUAGE plpgsql;

DROP TRIGGER IF EXISTS audit_event_webhook ON audit_event;
CREATE TRIGGER audit_event_webhook
    AFTER INSERT ON audit_event
    FOR EACH ROW EXECUTE FUNCTION audit_event_enqueue_webhooks();
