-- Insígnias criadas por /dev insignia; só o bot (service_role) acessa
create table if not exists public.badges_extras (
  nome text primary key,
  descricao text not null default '',
  url text not null,
  criado_em timestamptz not null default now()
);
alter table public.badges_extras enable row level security;
