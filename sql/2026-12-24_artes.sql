-- Artes dos Artistas do Poin (envio, avaliação e packs). Rodar uma vez no Supabase.
create table if not exists public.artes (
  id bigint generated always as identity primary key,
  artista_id text not null,
  artista_nome text not null,
  titulo text not null,
  categoria text not null,
  pack text,
  url text not null,
  caminho text not null,
  status text not null default 'pendente'
    check (status in ('pendente','aprovada','publicada','recusada','retirada')),
  revisor_id text,
  motivo text,
  criado_em timestamptz not null default now()
);
create index if not exists artes_status_idx on public.artes (status, categoria);
-- só o bot (service_role) acessa
alter table public.artes enable row level security;

insert into storage.buckets (id, name, public) values ('artes', 'artes', true)
on conflict (id) do nothing;

-- Bloqueio de perfil por abuso
create table if not exists public.perfil_bloqueios (
  user_id text primary key,
  motivo text not null,
  por text not null,
  criado_em timestamptz not null default now()
);
alter table public.perfil_bloqueios enable row level security;

create or replace function public.perfil_limpar_bloqueado() returns trigger
language plpgsql set search_path to 'public' as $$
begin
  if exists (select 1 from perfil_bloqueios b where b.user_id = new.user_id) then
    new.background_url := null;
    new.bio := '';
    new.profile_cursor := 'default';
    new.social_links := '{}'::jsonb;
    new.custom_slug := null;
  end if;
  return new;
end $$;

drop trigger if exists perfil_bloqueado on public.user_profiles;
create trigger perfil_bloqueado before insert or update on public.user_profiles
  for each row execute function public.perfil_limpar_bloqueado();
