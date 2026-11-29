-- Webhook sırları düz metin yerine şifreli saklanır (Fernet, enc:v1: öneki).
ALTER TABLE webhook ADD COLUMN IF NOT EXISTS secret_enc TEXT;
