-- "Kimin adına": denetim kaydı ve attestation satırı, çağıran anahtarın aktöründen ayrı
-- olarak son kullanıcıyı taşır (customer/employee/system + takma adlı kimlik). Token'ın
-- kendisi hiçbir yere yazılmaz. İkisi birlikte ya da hiçbiri; tek başına anlamsız.
ALTER TABLE runtime_attestation
    ADD COLUMN IF NOT EXISTS subject_type TEXT,
    ADD COLUMN IF NOT EXISTS subject TEXT;

DO $$
BEGIN
    IF NOT EXISTS (
        SELECT 1 FROM pg_constraint WHERE conname = 'runtime_attestation_subject_chk'
    ) THEN
        ALTER TABLE runtime_attestation
            ADD CONSTRAINT runtime_attestation_subject_chk
            CHECK (
                (subject IS NULL) = (subject_type IS NULL)
                AND (
                    subject_type IS NULL
                    OR subject_type IN ('customer', 'employee', 'system')
                )
            );
    END IF;
END $$;
