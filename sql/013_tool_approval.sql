-- Araç onayı: şema hash'i ve kapsamlar artık registry'de.
-- Boş (NULL) alan "onay yok" demektir; onay DELETE ile geri alınır.
-- Kapsam listesi NULL ise önceki onay korunur (owner/description güncellemesi
-- onayı sessizce silmesin).
ALTER TABLE tool_catalog ADD COLUMN IF NOT EXISTS schema_hash TEXT;
ALTER TABLE tool_catalog ADD COLUMN IF NOT EXISTS required_scopes JSONB;
