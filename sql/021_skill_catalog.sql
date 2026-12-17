-- Beceri kataloğu: ajanın kullandığı paketlenmiş yetenekler, araçlar gibi bir nesne.
--
-- Araç "neyi çağırabilir", beceri "hangi işi hangi kapsamla yapar" sorusunu cevaplar: bir istem,
-- bir araç zinciri ve bir kapsam kümesi. Katalogda olmayan beceriyi ilan eden manifest kapıda
-- düşer; becerinin istediği kapsam manifestin ilan ettiği kapsamlarda yoksa da düşer.
--
-- `owner` zorunlu: sahipsiz bir yetenek, kimsenin güncellemediği bir istem demektir.

CREATE TABLE IF NOT EXISTS skill_catalog (
    id              BIGSERIAL PRIMARY KEY,
    tenant          TEXT        NOT NULL DEFAULT '*',
    name            TEXT        NOT NULL,
    owner           TEXT        NOT NULL,
    description     TEXT        NOT NULL DEFAULT '',
    required_scopes TEXT[]      NOT NULL DEFAULT '{}',
    approved_by     TEXT,
    approved_at     TIMESTAMPTZ NOT NULL DEFAULT now(),
    CONSTRAINT skill_catalog_tenant_name_uniq UNIQUE (tenant, name)
);
