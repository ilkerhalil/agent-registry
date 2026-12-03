-- Drain: bir bölgedeki deployment trafikten çıkarılır ama silinmez.
-- 'draining' durumu resolve tarafından seçilmez (yalnız 'active' seçilir).
ALTER TABLE deployment DROP CONSTRAINT IF EXISTS deployment_status_chk;
ALTER TABLE deployment ADD CONSTRAINT deployment_status_chk
    CHECK (status IN ('active', 'canary', 'draining', 'stopped', 'failed'));
