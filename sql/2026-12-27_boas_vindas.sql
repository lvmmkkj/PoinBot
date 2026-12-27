-- Boas-vindas e saída. Rodar uma vez no Supabase. Só adiciona.
alter table public.guild_settings add column if not exists boas_vindas jsonb not null default '{}';
