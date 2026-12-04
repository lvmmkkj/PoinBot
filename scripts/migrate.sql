-- ============================================================
-- PoinBot — Migration para publicação
-- Rode inteiro no SQL Editor do Supabase (idempotente).
-- ============================================================

-- 1) Unicidade do payment_id (impede ativação dupla de premium)
DO $$
BEGIN
  IF NOT EXISTS (
    SELECT 1 FROM pg_constraint WHERE conname = 'bot_premium_payment_id_unique'
  ) THEN
    ALTER TABLE bot_premium
      ADD CONSTRAINT bot_premium_payment_id_unique UNIQUE (payment_id);
  END IF;
END $$;

-- 2) Índices de performance
CREATE INDEX IF NOT EXISTS idx_user_levels_guild_exp
  ON user_levels (guild_id, exp DESC);

CREATE INDEX IF NOT EXISTS idx_user_levels_guild_weekly
  ON user_levels (guild_id, weekly_exp DESC);

CREATE INDEX IF NOT EXISTS idx_user_levels_guild_voice
  ON user_levels (guild_id, voice_exp DESC);

CREATE INDEX IF NOT EXISTS idx_infractions_guild_user
  ON user_infractions (guild_id, user_id);

CREATE INDEX IF NOT EXISTS idx_infractions_guild_mod
  ON user_infractions (guild_id, moderator_id);

CREATE INDEX IF NOT EXISTS idx_premium_expires
  ON bot_premium (status, expires_at);

-- 3) Estado interno do bot (reset semanal persistente)
CREATE TABLE IF NOT EXISTS bot_state (
  key   TEXT PRIMARY KEY,
  value TEXT NOT NULL
);

-- 4) Histórico de pagamentos aprovados (impede reuso entre renovações)
--    Sem essa tabela, um pagamento consumido numa renovação pode ser
--    reaproveitado em outro servidor porque o UNIQUE de bot_premium
--    é sobrescrito a cada renovação.
CREATE TABLE IF NOT EXISTS premium_payments (
  payment_id         TEXT PRIMARY KEY,
  guild_id           TEXT NOT NULL,
  user_id            TEXT,
  amount             NUMERIC,
  external_reference TEXT,
  created_at         TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE INDEX IF NOT EXISTS idx_premium_payments_guild
  ON premium_payments (guild_id);

CREATE INDEX IF NOT EXISTS idx_premium_payments_extref
  ON premium_payments (external_reference);

-- ============================================================
-- Constraints UNIQUE para upserts atômicos (FIX race conditions)
-- ============================================================
DO $$
BEGIN
  -- user_levels (guild_id, user_id)
  IF NOT EXISTS (
    SELECT 1 FROM pg_constraint WHERE conname = 'user_levels_guild_user_unique'
  ) THEN
    ALTER TABLE user_levels
      ADD CONSTRAINT user_levels_guild_user_unique UNIQUE (guild_id, user_id);
  END IF;

  -- user_profiles (guild_id, user_id)
  IF NOT EXISTS (
    SELECT 1 FROM pg_constraint WHERE conname = 'user_profiles_guild_user_unique'
  ) THEN
    ALTER TABLE user_profiles
      ADD CONSTRAINT user_profiles_guild_user_unique UNIQUE (guild_id, user_id);
  END IF;

  -- user_afk (user_id, guild_id)
  IF NOT EXISTS (
    SELECT 1 FROM pg_constraint WHERE conname = 'user_afk_user_guild_unique'
  ) THEN
    ALTER TABLE user_afk
      ADD CONSTRAINT user_afk_user_guild_unique UNIQUE (user_id, guild_id);
  END IF;

  -- level_rewards (guild_id, level_required)
  IF NOT EXISTS (
    SELECT 1 FROM pg_constraint WHERE conname = 'level_rewards_guild_level_unique'
  ) THEN
    ALTER TABLE level_rewards
      ADD CONSTRAINT level_rewards_guild_level_unique UNIQUE (guild_id, level_required);
  END IF;
END $$;