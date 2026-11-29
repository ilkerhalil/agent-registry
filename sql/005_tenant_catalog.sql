-- Kataloglar kiracı kapsamlı: tenant='*' global, diğerleri kiracıya özel.
-- Kiracıya özel kayıt aynı adlı global kaydı gölgeler.
ALTER TABLE tool_catalog ADD COLUMN IF NOT EXISTS tenant TEXT NOT NULL DEFAULT '*';
ALTER TABLE model_catalog ADD COLUMN IF NOT EXISTS tenant TEXT NOT NULL DEFAULT '*';
ALTER TABLE team_catalog ADD COLUMN IF NOT EXISTS tenant TEXT NOT NULL DEFAULT '*';

ALTER TABLE tool_catalog DROP CONSTRAINT IF EXISTS tool_catalog_pkey;
ALTER TABLE tool_catalog ADD PRIMARY KEY (tenant, name);

ALTER TABLE model_catalog DROP CONSTRAINT IF EXISTS model_catalog_pkey;
ALTER TABLE model_catalog ADD PRIMARY KEY (tenant, name);

ALTER TABLE team_catalog DROP CONSTRAINT IF EXISTS team_catalog_pkey;
ALTER TABLE team_catalog ADD PRIMARY KEY (tenant, name);
