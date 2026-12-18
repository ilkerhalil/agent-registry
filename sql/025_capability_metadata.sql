-- Yetenek üst verisi: politika ihracı yedi kuralı koşabilmek için aracın ne yaptığını bilmek zorunda.
--
-- `kind`         — read | write | egress. Kural 2 (yazma onayı), kural 3 (kirlenmiş çalışmada
--                  yazma/dışa gönderim) bu etikete bakar. NULL = bilinmiyor; ihraç NULL'u
--                  "bilinmiyor" diye okur, yazma saymaz.
-- `data_class`   — public | internal | confidential | pii. Geçide veri sınıfı bağlamı taşır;
--                  politika koşulu değildir.
-- `production`   — aracın production bir sisteme dokunup dokunmadığı. Kural 5 (sandbox →
--                  production aracı) buna bakar. NULL = bilinmiyor ve sandbox'ta production
--                  sayılır ("bilinmeyen özgür değildir").
-- `version`      — aracın sözleşme sürümü (önce `schema_hash` vardı; insan okur adı).
ALTER TABLE tool_catalog ADD COLUMN IF NOT EXISTS kind TEXT
    CHECK (kind IS NULL OR kind IN ('read', 'write', 'egress'));
ALTER TABLE tool_catalog ADD COLUMN IF NOT EXISTS data_class TEXT
    CHECK (data_class IS NULL OR data_class IN ('public', 'internal', 'confidential', 'pii'));
ALTER TABLE tool_catalog ADD COLUMN IF NOT EXISTS production BOOLEAN;
ALTER TABLE tool_catalog ADD COLUMN IF NOT EXISTS version TEXT;

-- Model sürümü sabitleme: kayan ad yok. `rolling = true` olan bir girdi gate'ten düşer.
-- `released_at` sürümün tarihi; `model_policy` bu adı ve bu tarihi sabitler.
ALTER TABLE model_catalog ADD COLUMN IF NOT EXISTS version TEXT;
ALTER TABLE model_catalog ADD COLUMN IF NOT EXISTS released_at DATE;
ALTER TABLE model_catalog ADD COLUMN IF NOT EXISTS rolling BOOLEAN NOT NULL DEFAULT false;
