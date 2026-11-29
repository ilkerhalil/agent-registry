-- Policy-as-code: kiracı/global aktif kurallar kapıya ek kontrol olarak katılır.
CREATE TABLE IF NOT EXISTS policy (
    id          BIGSERIAL PRIMARY KEY,
    tenant      TEXT        NOT NULL DEFAULT '*',
    name        TEXT        NOT NULL,
    version     INT         NOT NULL,
    rules       JSONB       NOT NULL,
    hash        TEXT        NOT NULL,
    active      BOOLEAN     NOT NULL DEFAULT TRUE,
    created_at  TIMESTAMPTZ NOT NULL DEFAULT now(),
    created_by  TEXT        NOT NULL,
    CONSTRAINT policy_tenant_name_version_uniq UNIQUE (tenant, name, version)
);

CREATE UNIQUE INDEX IF NOT EXISTS policy_one_active
    ON policy (tenant, name) WHERE active;
