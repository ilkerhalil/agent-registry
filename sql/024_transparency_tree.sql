-- Şeffaflık ağacının düğümleri.
--
-- Önceden kök ve kanıt her istekte tüm audit_event'i okuyup ağacı baştan kuruyordu (O(n) satır,
-- O(n) hash her istekte). Artık ağaç kalıcı: seviye 0 yaprak düğümleri (audit_id ile), üst
-- seviyeler yalnız *tam* alt ağaçlar. Eksik sağ kenar okuma anında birleştirilir; bu, dizi
-- tabanlı `_levels` ağacıyla birebir aynı şekli verir (RFC 6962).
--
-- Düğümler yalnız eklenir: UPDATE/DELETE tetikleyiciyle reddedilir; TRUNCATE bakım modu ister.
-- Ağacı bozmak isteyen bir süper yönetici tetikleyiciyi de düşürebilir — o yüzden yaprağın
-- kendisi (`leaf_hash(audit_event satırı)`) her kanıtla birlikte verilir; doğrulayıcı yaprak
-- ile kanıtı yeniden hesaplar, satır sonradan değiştirildiyse eşleşmez.

CREATE TABLE IF NOT EXISTS transparency_node (
    level INTEGER NOT NULL,
    idx BIGINT NOT NULL,
    audit_id BIGINT,
    hash TEXT NOT NULL,
    PRIMARY KEY (level, idx)
);

CREATE UNIQUE INDEX IF NOT EXISTS transparency_node_leaf_audit_idx
    ON transparency_node (audit_id) WHERE level = 0;

CREATE OR REPLACE FUNCTION transparency_node_append_only() RETURNS trigger AS $$
BEGIN
    IF current_setting('registry.maintenance', true) IS DISTINCT FROM 'on' THEN
        RAISE EXCEPTION 'transparency_node is append-only';
    END IF;
    RETURN NULL;
END;
$$ LANGUAGE plpgsql;

DROP TRIGGER IF EXISTS transparency_node_append_only ON transparency_node;
CREATE TRIGGER transparency_node_append_only
    BEFORE UPDATE OR DELETE ON transparency_node
    FOR EACH ROW EXECUTE FUNCTION transparency_node_append_only();

DROP TRIGGER IF EXISTS transparency_node_no_truncate ON transparency_node;
CREATE TRIGGER transparency_node_no_truncate
    BEFORE TRUNCATE ON transparency_node
    FOR EACH STATEMENT EXECUTE FUNCTION transparency_node_append_only();
