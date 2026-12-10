-- Terfi kararını hangi politika kümesinin verdiği kayıtta görünsün:
-- politika güncellenirse eski kararlar kendi hash'leriyle okunur.

ALTER TABLE promotion ADD COLUMN IF NOT EXISTS policy_hash TEXT;
