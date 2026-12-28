-- Conquistas em destaque no perfil público (até 3 ids separados por vírgula)
ALTER TABLE public.user_profiles ADD COLUMN IF NOT EXISTS destaques text;
