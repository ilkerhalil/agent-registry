-- Katalog federasyonu: sunucu kaydı artık dışarıdan gelebilir, ama kendi kendine onaylanamaz.
--
-- `docket import-mcp` resmî MCP Registry API'sinden ya da bir `server.json` dosyasından sunucu
-- çeker. İçe alınan satır `pending` doğar: kayıt bir iddiadır, onay bir karardır. Kapının
-- `tool_server` kontrolü yalnız `approved` kabul ettiği için, içe alınan ama onaylanmayan bir
-- sunucunun araçlarını kullanan manifest terfi edemez.
--
-- `source`/`source_url`/`imported_at` üçlüsü, "bu satır nereden geldi ve ne zaman" sorusunu
-- cevaplar; parmak izi değiştiğinde onayın hâlâ aynı sunucuyu kapsayıp kapsamadığı buna bakılarak
-- sorgulanır.

ALTER TABLE mcp_server DROP CONSTRAINT IF EXISTS mcp_server_status_chk;
ALTER TABLE mcp_server
    ADD CONSTRAINT mcp_server_status_chk CHECK (status IN ('approved', 'revoked', 'pending'));

ALTER TABLE mcp_server ADD COLUMN IF NOT EXISTS source TEXT;
ALTER TABLE mcp_server ADD COLUMN IF NOT EXISTS source_url TEXT;
ALTER TABLE mcp_server ADD COLUMN IF NOT EXISTS imported_at TIMESTAMPTZ;
