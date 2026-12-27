-- Número de caso por servidor (não repete, nem depois de remover). Rodar uma vez.
alter table public.user_infractions add column if not exists numero integer;

create table if not exists public.infraction_counters (guild_id text primary key, ultimo integer not null);
alter table public.infraction_counters enable row level security;

with n as (
    select id, row_number() over (partition by guild_id order by id) as numero from public.user_infractions
)
update public.user_infractions i set numero = n.numero from n where n.id = i.id and i.numero is null;

insert into public.infraction_counters (guild_id, ultimo)
select guild_id::text, max(numero) from public.user_infractions group by guild_id
on conflict (guild_id) do update set ultimo = greatest(infraction_counters.ultimo, excluded.ultimo);

create or replace function public.numerar_infracao() returns trigger language plpgsql set search_path = '' as $$
begin
    insert into public.infraction_counters as c (guild_id, ultimo) values (new.guild_id::text, 1)
    on conflict (guild_id) do update set ultimo = c.ultimo + 1
    returning c.ultimo into new.numero;
    return new;
end $$;

create or replace trigger numerar_infracao before insert on public.user_infractions
for each row execute function public.numerar_infracao();
