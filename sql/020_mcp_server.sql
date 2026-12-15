-- MCP sunucuları birinci sınıf nesne: araç listesi sunucusuz, sunucu kimliksiz kalmasın.
--
-- Bugüne kadar sunucu kimliği (taşıma, uç, parmak izi) yalnız runner'ın `mcp.lock.json`
-- dosyasında, Git'te duruyordu; registry "bu aracı hangi sunucu sunuyor" sorusunu bilmiyordu.

CREATE TABLE IF NOT EXISTS mcp_server (
    id          BIGSERIAL PRIMARY KEY,
    tenant      TEXT        NOT NULL DEFAULT '*',
    name        TEXT        NOT NULL,
    transport   TEXT        NOT NULL,
    endpoint    TEXT        NOT NULL,
    fingerprint TEXT,
    status      TEXT        NOT NULL DEFAULT 'approved',
    approved_by TEXT,
    approved_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    CONSTRAINT mcp_server_tenant_name_uniq UNIQUE (tenant, name),
    CONSTRAINT mcp_server_transport_chk CHECK (transport IN ('stdio', 'http')),
    CONSTRAINT mcp_server_status_chk CHECK (status IN ('approved', 'revoked'))
);

-- Aracın hangi sunucudan geldiği kayıtta görünsün (gevşek bağ: sunucu sonradan kaydedilebilir).
ALTER TABLE tool_catalog ADD COLUMN IF NOT EXISTS server TEXT;
