-- Reputação e automações. Rodar uma vez no Supabase. Só adiciona.
alter table public.guild_settings add column if not exists automacoes jsonb not null default '[]';

create table if not exists public.reputacao (
    id bigint generated always as identity primary key,
    guild_id text not null,
    de text not null,
    para text not null,
    motivo text,
    criado_em timestamptz not null default now()
);
create index if not exists reputacao_para on public.reputacao (guild_id, para);
create index if not exists reputacao_de on public.reputacao (guild_id, de, criado_em desc);
alter table public.reputacao enable row level security;  -- só a service_role (bot e site) acessa

create or replace function public.reputacao_top(p_guild_id text)
returns table (user_id text, total bigint) language sql stable set search_path = '' as $$
    select para, count(*) from public.reputacao where guild_id = p_guild_id
    group by para order by count(*) desc, para limit 10
$$;
revoke execute on function public.reputacao_top(text) from public, anon, authenticated;

-- Travas das automações: espera e teto diário por membro, guardados no banco.
create table if not exists public.automacao_uso (
    guild_id text not null,
    user_id text not null,
    regra_id text not null,
    ultimo timestamptz not null default now(),
    dia date not null,
    xp integer not null default 0,
    moedas integer not null default 0,
    primary key (guild_id, user_id, regra_id)
);
alter table public.automacao_uso enable row level security;

create or replace function public.automacao_reservar(
    p_guild_id text, p_user_id text, p_regra text, p_espera integer,
    p_xp integer, p_moedas integer, p_teto integer
) returns text language plpgsql set search_path = '' as $$
declare
    v_dia date := (now() at time zone 'America/Sao_Paulo')::date;
    v_xp integer;
    v_moedas integer;
    v_resposta text := 'ok';
begin
    -- um membro por vez: duas regras juntas não furam o teto
    perform pg_advisory_xact_lock(hashtext(p_guild_id || ':' || p_user_id));
    if exists (select 1 from public.automacao_uso where guild_id = p_guild_id and user_id = p_user_id
               and regra_id = p_regra and ultimo > now() - make_interval(secs => p_espera)) then
        return 'espera';
    end if;
    select coalesce(sum(xp), 0), coalesce(sum(moedas), 0) into v_xp, v_moedas
    from public.automacao_uso where guild_id = p_guild_id and user_id = p_user_id and dia = v_dia;
    if v_xp + p_xp > p_teto or v_moedas + p_moedas > p_teto then
        v_resposta := 'sem_premio';
        p_xp := 0;
        p_moedas := 0;
    end if;
    insert into public.automacao_uso as u (guild_id, user_id, regra_id, dia, xp, moedas)
    values (p_guild_id, p_user_id, p_regra, v_dia, p_xp, p_moedas)
    on conflict (guild_id, user_id, regra_id) do update set
        ultimo = now(), dia = v_dia,
        xp = case when u.dia = v_dia then u.xp else 0 end + p_xp,
        moedas = case when u.dia = v_dia then u.moedas else 0 end + p_moedas;
    return v_resposta;
end $$;
revoke execute on function public.automacao_reservar(text, text, text, integer, integer, integer, integer)
    from public, anon, authenticated;
