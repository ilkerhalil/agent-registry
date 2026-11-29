-- Bölge bazlı deployment + canary ağırlığı.
ALTER TABLE deployment ADD COLUMN IF NOT EXISTS canary_weight INT NOT NULL DEFAULT 0;
ALTER TABLE promotion ADD COLUMN IF NOT EXISTS region TEXT NOT NULL DEFAULT 'default';

ALTER TABLE deployment DROP CONSTRAINT IF EXISTS deployment_status_chk;
ALTER TABLE deployment ADD CONSTRAINT deployment_status_chk
    CHECK (status IN ('active', 'canary', 'stopped', 'failed'));

DROP INDEX IF EXISTS deployment_one_active;
CREATE UNIQUE INDEX IF NOT EXISTS deployment_one_active
    ON deployment (agent_id, env, region) WHERE status = 'active';

DROP INDEX IF EXISTS deployment_one_canary;
CREATE UNIQUE INDEX IF NOT EXISTS deployment_one_canary
    ON deployment (agent_id, env, region) WHERE status = 'canary';
