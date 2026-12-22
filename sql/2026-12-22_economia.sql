-- Transferência entre membros numa transação só.
create or replace function public.econ_transfer(
  p_from text, p_to text, p_guild_id text, p_amount bigint, p_received bigint, p_meta jsonb default '{}'
) returns bigint language plpgsql set search_path to 'public' as $$
declare v_new bigint;
begin
  if p_from = p_to or p_amount <= 0 or p_received < 0 or p_received > p_amount then
    raise exception 'transferencia invalida';
  end if;
  update user_economy set balance = balance - p_amount, updated_at = now()
   where user_id = p_from and guild_id = p_guild_id and balance >= p_amount
   returning balance into v_new;
  if v_new is null then raise exception 'Saldo insuficiente'; end if;
  insert into user_economy (user_id, guild_id, balance) values (p_to, p_guild_id, p_received)
  on conflict (user_id, guild_id)
  do update set balance = user_economy.balance + p_received, updated_at = now();
  insert into economy_transactions (user_id, guild_id, amount, type, meta)
  values (p_from, p_guild_id, -p_amount, 'pay_out', p_meta),
         (p_to, p_guild_id, p_received, 'pay_in', p_meta);
  return v_new;
end $$;

-- Desfaz a compra recém-feita quando o cargo não pôde ser entregue.
create or replace function public.undo_shop_purchase(p_user_id text, p_guild_id text, p_item_id bigint)
returns bigint language plpgsql set search_path to 'public' as $$
declare v_id bigint; v_price bigint; v_new bigint;
begin
  select id, price_paid into v_id, v_price from user_inventory
   where user_id = p_user_id and guild_id = p_guild_id and item_id = p_item_id
     and bought_at > now() - interval '2 minutes'
   order by bought_at desc limit 1 for update;
  if v_id is null then return null; end if;
  delete from user_inventory where id = v_id;
  update shop_items set stock = stock + 1 where id = p_item_id and stock >= 0;
  update user_economy set balance = balance + coalesce(v_price, 0), updated_at = now()
   where user_id = p_user_id and guild_id = p_guild_id returning balance into v_new;
  insert into economy_transactions (user_id, guild_id, amount, type, meta)
  values (p_user_id, p_guild_id, coalesce(v_price, 0), 'shop_refund', jsonb_build_object('item_id', p_item_id));
  return v_new;
end $$;

revoke execute on function public.econ_transfer(text,text,text,bigint,bigint,jsonb) from public, anon, authenticated;
revoke execute on function public.undo_shop_purchase(text,text,bigint) from public, anon, authenticated;
grant execute on function public.econ_transfer(text,text,text,bigint,bigint,jsonb) to service_role;
grant execute on function public.undo_shop_purchase(text,text,bigint) to service_role;
