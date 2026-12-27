-- Denúncias por reação e anti-nuke. Rodar uma vez no Supabase. Só adiciona.
alter table public.guild_settings add column if not exists protecao jsonb not null default '{}';
