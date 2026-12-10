-- Karar kayıtları: her reddin okunabilir bir izi (decision_id ile geri okunur).
-- Tanılama verisidir; audit defterinin parçası değildir, saklama süresi ayrıdır.

CREATE TABLE IF NOT EXISTS decision (
  id         text PRIMARY KEY,
  ts         timestamptz NOT NULL DEFAULT now(),
  actor      text NOT NULL,
  tenant     text,
  method     text NOT NULL,
  path       text NOT NULL,
  status     integer NOT NULL,
  code       text NOT NULL,
  message    text NOT NULL,
  detail     jsonb,
  request_id text,
  source_ip  text
);

CREATE INDEX IF NOT EXISTS decision_ts_idx ON decision (ts DESC);
CREATE INDEX IF NOT EXISTS decision_tenant_ts_idx ON decision (tenant, ts DESC);
