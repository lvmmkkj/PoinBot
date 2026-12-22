-- Histórico de quem mudou o quê no painel. Só o bot (service_role) lê e grava.
create table if not exists public.panel_audit (
  id bigint generated always as identity primary key,
  guild_id text not null,
  user_id text not null,
  pagina text not null,
  campos jsonb not null default '[]',
  criado_em timestamptz not null default now()
);
create index if not exists panel_audit_guild_idx on public.panel_audit (guild_id, criado_em desc);
alter table public.panel_audit enable row level security;

-- Total de moedas do servidor sem trazer as linhas (painel de estatísticas).
create or replace function public.econ_total(p_guild_id text)
returns bigint language sql stable set search_path to 'public' as $$
  select coalesce(sum(balance), 0)::bigint from user_economy where guild_id = p_guild_id and balance > 0
$$;
revoke execute on function public.econ_total(text) from public, anon, authenticated;
grant execute on function public.econ_total(text) to service_role;
