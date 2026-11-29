-- Pending terfi talepleri süre dolunca onaylanamaz; CLI reddeder.
ALTER TABLE promotion ADD COLUMN IF NOT EXISTS expires_at TIMESTAMPTZ;
