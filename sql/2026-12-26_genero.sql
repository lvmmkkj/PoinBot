-- Gênero escolhido pela pessoa, usado só para combinar os GIFs do /interagir
create table if not exists public.user_genero (
    user_id text primary key,
    genero text not null check (genero in ('h', 'm')),
    updated_at timestamptz not null default now()
);
alter table public.user_genero enable row level security;  -- só o bot (service role) lê e grava
