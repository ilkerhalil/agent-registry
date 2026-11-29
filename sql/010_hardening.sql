-- Denetim izi ve sürüm satırı için kalan boşluklar.

-- audit_event yalnız UPDATE/DELETE değil, TRUNCATE ile de silinemez.
-- Bakım için oturumda `SET LOCAL registry.maintenance = 'on'` gerekir.
CREATE OR REPLACE FUNCTION audit_event_no_truncate() RETURNS trigger AS $$
BEGIN
    IF current_setting('registry.maintenance', true) IS DISTINCT FROM 'on' THEN
        RAISE EXCEPTION 'audit_event is append-only (TRUNCATE reddedildi)';
    END IF;
    RETURN NULL;
END;
$$ LANGUAGE plpgsql;

DROP TRIGGER IF EXISTS audit_event_no_truncate ON audit_event;
CREATE TRIGGER audit_event_no_truncate
    BEFORE TRUNCATE ON audit_event
    FOR EACH STATEMENT EXECUTE FUNCTION audit_event_no_truncate();

-- Sürüm satırının kimlik kolonları da değişmez; yalnız state/eval alanları ilerler.
CREATE OR REPLACE FUNCTION agent_version_manifest_immutable() RETURNS trigger AS $$
BEGIN
    IF NEW.manifest_json <> OLD.manifest_json OR NEW.manifest_hash <> OLD.manifest_hash THEN
        RAISE EXCEPTION 'agent_version manifest değiştirilemez (yeni sürüm açın)';
    END IF;
    IF NEW.agent_id <> OLD.agent_id
       OR NEW.semver <> OLD.semver
       OR NEW.git_commit IS DISTINCT FROM OLD.git_commit
       OR NEW.created_by <> OLD.created_by
       OR NEW.created_at <> OLD.created_at THEN
        RAISE EXCEPTION 'agent_version identity columns are immutable';
    END IF;
    IF OLD.state = 'retired' AND NEW.state <> OLD.state THEN
        RAISE EXCEPTION 'retired durumundan geri dönüş yok';
    END IF;
    IF OLD.state = 'deprecated' AND NEW.state NOT IN ('deprecated','retired') THEN
        RAISE EXCEPTION 'deprecated yalnız retired''a ilerleyebilir';
    END IF;
    NEW.state_changed_at := now();
    RETURN NEW;
END;
$$ LANGUAGE plpgsql;

DROP TRIGGER IF EXISTS agent_version_immutable ON agent_version;
CREATE TRIGGER agent_version_immutable
    BEFORE UPDATE ON agent_version
    FOR EACH ROW EXECUTE FUNCTION agent_version_manifest_immutable();
