-- Retrospectiva anual: foto dos totais de cada membro na virada do ano. Rodar uma vez no Supabase. Só adiciona.
create table if not exists public.retrospectivas (
  ano integer not null,
  guild_id text not null,
  user_id text not null,
  exp bigint not null default 0,
  level integer not null default 0,
  prestige integer not null default 0,
  message_count bigint not null default 0,
  voice_seconds bigint not null default 0,
  streak integer not null default 0,
  wins integer not null default 0,
  primary key (ano, guild_id, user_id)
);
alter table public.retrospectivas enable row level security;  -- só o bot (service_role) acessa
revoke all on public.retrospectivas from anon, authenticated;
grant all on public.retrospectivas to service_role;

-- Tira a foto do ano uma vez só; chamar de novo não muda nada.
create or replace function public.retro_congelar(p_ano integer)
returns integer language plpgsql set search_path to 'public' as $$
declare v_n integer;
begin
  perform pg_advisory_xact_lock(hashtext('retro_congelar'));
  if exists (select 1 from retrospectivas where ano = p_ano) then return 0; end if;
  insert into retrospectivas
  select p_ano, l.guild_id, l.user_id, coalesce(l.exp, 0), coalesce(l.level, 0), coalesce(l.prestige, 0),
         coalesce(l.message_count, 0), coalesce(l.voice_seconds, 0), coalesce(l.streak, 0), coalesce(m.wins, 0)
    from user_levels l
    left join minigame_stats m on m.guild_id = l.guild_id and m.user_id = l.user_id
  on conflict do nothing;
  get diagnostics v_n = row_count;
  return v_n;
end $$;
revoke execute on function public.retro_congelar(integer) from public, anon, authenticated;
grant execute on function public.retro_congelar(integer) to service_role;
