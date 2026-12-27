-- Banco, /roubar, mensagens de punição e canal armadilha. Rodar uma vez no Supabase. Só adiciona.
alter table public.guild_settings add column if not exists mensagens jsonb not null default '{}';
alter table public.guild_settings add column if not exists armadilha jsonb not null default '{}';
alter table public.guild_settings add column if not exists dev_off jsonb not null default '[]';  -- /dev desligar
alter table public.guild_config add column if not exists rob_enabled boolean not null default false;
alter table public.user_economy add column if not exists bank bigint not null default 0;
alter table public.user_economy add column if not exists last_rob timestamptz;
alter table public.user_economy add column if not exists robbed_at timestamptz;

-- p_amount > 0 deposita, < 0 saca.
create or replace function public.econ_bank_move(p_user_id text, p_guild_id text, p_amount bigint)
returns jsonb language plpgsql set search_path to 'public' as $$
declare v record;
begin
  update user_economy set balance = balance - p_amount, bank = bank + p_amount, updated_at = now()
   where user_id = p_user_id and guild_id = p_guild_id and p_amount <> 0
     and balance - p_amount >= 0 and bank + p_amount >= 0
   returning balance, bank into v;
  if not found then return jsonb_build_object('ok', false); end if;
  insert into economy_transactions (user_id, guild_id, amount, type, meta)
  values (p_user_id, p_guild_id, -p_amount, case when p_amount > 0 then 'bank_in' else 'bank_out' end, '{}');
  return jsonb_build_object('ok', true, 'balance', v.balance, 'bank', v.bank);
end $$;

-- Só a carteira pode ser roubada. Sorteio e travas ficam no banco: dois /roubar juntos não furam a espera.
create or replace function public.econ_rob(p_thief text, p_victim text, p_guild_id text)
returns jsonb language plpgsql set search_path to 'public' as $$
declare
  c_min constant bigint := 200;                 -- carteira mínima do alvo e do ladrão
  c_espera constant interval := '2 hours';      -- entre tentativas do ladrão
  c_protecao constant interval := '2 hours';    -- vítima em paz depois de roubada
  t record; v record; v_valor bigint;
begin
  if p_thief = p_victim then return jsonb_build_object('ok', false, 'error', 'invalido'); end if;
  -- trava as duas linhas sempre na mesma ordem (dois roubos cruzados não se travam)
  perform 1 from user_economy where guild_id = p_guild_id and user_id in (p_thief, p_victim)
   order by user_id for update;
  select balance, last_rob into t from user_economy where user_id = p_thief and guild_id = p_guild_id;
  if not found or t.balance < c_min then return jsonb_build_object('ok', false, 'error', 'ladrao_pobre', 'min', c_min); end if;
  if t.last_rob > now() - c_espera then
    return jsonb_build_object('ok', false, 'error', 'espera', 'segundos', extract(epoch from t.last_rob + c_espera - now())::int);
  end if;
  select balance, robbed_at into v from user_economy where user_id = p_victim and guild_id = p_guild_id;
  if not found or v.balance < c_min then return jsonb_build_object('ok', false, 'error', 'alvo_pobre', 'min', c_min); end if;
  if v.robbed_at > now() - c_protecao then return jsonb_build_object('ok', false, 'error', 'protegido'); end if;

  if random() < 0.45 then
    v_valor := greatest(1, floor(v.balance * (0.10 + random() * 0.20))::bigint);
    update user_economy set balance = balance - v_valor, robbed_at = now(), updated_at = now()
     where user_id = p_victim and guild_id = p_guild_id;
    update user_economy set balance = balance + v_valor, last_rob = now(), updated_at = now()
     where user_id = p_thief and guild_id = p_guild_id;
    insert into economy_transactions (user_id, guild_id, amount, type, meta) values
      (p_thief, p_guild_id, v_valor, 'rob_win', jsonb_build_object('from', p_victim)),
      (p_victim, p_guild_id, -v_valor, 'rob_loss', jsonb_build_object('to', p_thief));
    return jsonb_build_object('ok', true, 'sucesso', true, 'valor', v_valor);
  end if;

  -- falhou: multa de 10% da carteira do ladrão, paga à vítima
  v_valor := greatest(1, floor(t.balance * 0.10)::bigint);
  update user_economy set balance = balance - v_valor, last_rob = now(), updated_at = now()
   where user_id = p_thief and guild_id = p_guild_id;
  update user_economy set balance = balance + v_valor, updated_at = now()
   where user_id = p_victim and guild_id = p_guild_id;
  insert into economy_transactions (user_id, guild_id, amount, type, meta) values
    (p_thief, p_guild_id, -v_valor, 'rob_fine', jsonb_build_object('to', p_victim)),
    (p_victim, p_guild_id, v_valor, 'rob_comp', jsonb_build_object('from', p_thief));
  return jsonb_build_object('ok', true, 'sucesso', false, 'valor', v_valor);
end $$;

revoke execute on function public.econ_bank_move(text,text,bigint) from public, anon, authenticated;
revoke execute on function public.econ_rob(text,text,text) from public, anon, authenticated;
grant execute on function public.econ_bank_move(text,text,bigint) to service_role;
grant execute on function public.econ_rob(text,text,text) to service_role;
