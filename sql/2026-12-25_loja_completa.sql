-- Loja: usar, vender, presentear, requisitos e categorias. Só adiciona: o código antigo continua funcionando.
alter table public.shop_items
  add column if not exists category text,
  add column if not exists listed boolean not null default true,
  add column if not exists sell_price bigint,
  add column if not exists usable boolean not null default false,
  add column if not exists use_message text,
  add column if not exists use_coins bigint,
  add column if not exists use_coins_max bigint,
  add column if not exists use_role_id text,
  add column if not exists use_xp integer,
  add column if not exists required_role_id text,
  add column if not exists required_item_id bigint references public.shop_items(id) on delete set null;

alter table public.user_inventory
  add column if not exists used_at timestamptz,   -- usado ou vendido (a linha fica para o limite por pessoa)
  add column if not exists bought_by text;        -- quem comprou, quando o item foi presenteado

create or replace function public.buy_shop_item_v2(p_user_id text, p_guild_id text, p_item_id bigint)
returns jsonb language plpgsql set search_path to 'public' as $$
declare
  v_item shop_items%rowtype;
  v_price bigint; v_balance bigint; v_level int; v_count int;
  v_base timestamptz; v_expires timestamptz; v_new bigint;
begin
  select * into v_item from shop_items where id = p_item_id and guild_id = p_guild_id for update;
  if not found or not v_item.listed then return jsonb_build_object('ok', false, 'error', 'not_found'); end if;
  if v_item.stock = 0 then return jsonb_build_object('ok', false, 'error', 'out_of_stock'); end if;

  if coalesce(v_item.min_level, 0) > 0 then
    select level into v_level from user_levels where guild_id = p_guild_id and user_id = p_user_id;
    if coalesce(v_level, 0) < v_item.min_level then
      return jsonb_build_object('ok', false, 'error', 'level_too_low',
                                'min_level', v_item.min_level, 'level', coalesce(v_level, 0));
    end if;
  end if;

  if v_item.required_item_id is not null and not exists (
    select 1 from user_inventory where user_id = p_user_id and guild_id = p_guild_id
       and item_id = v_item.required_item_id and used_at is null
       and (expires_at is null or expires_at > now())
  ) then
    return jsonb_build_object('ok', false, 'error', 'missing_item',
      'item', (select name from shop_items where id = v_item.required_item_id));
  end if;

  if coalesce(v_item.per_user_limit, 0) > 0 then
    select count(*) into v_count from user_inventory
     where item_id = p_item_id and guild_id = p_guild_id and coalesce(bought_by, user_id) = p_user_id;
    if v_count >= v_item.per_user_limit then
      return jsonb_build_object('ok', false, 'error', 'limit_reached', 'limit', v_item.per_user_limit);
    end if;
  end if;

  v_price := v_item.price;
  if v_item.sale_price is not null
     and (v_item.sale_starts_at is null or v_item.sale_starts_at <= now())
     and (v_item.sale_ends_at is null or v_item.sale_ends_at > now()) then
    v_price := v_item.sale_price;
  end if;

  select balance into v_balance from user_economy where user_id = p_user_id and guild_id = p_guild_id for update;
  if v_balance is null or v_balance < v_price then
    return jsonb_build_object('ok', false, 'error', 'insufficient_balance', 'price', v_price);
  end if;

  if v_item.role_id is not null and coalesce(v_item.duration_hours, 0) > 0 then
    select max(expires_at) into v_base from user_inventory
     where item_id = p_item_id and user_id = p_user_id and guild_id = p_guild_id
       and role_removed_at is null and expires_at > now();
    v_expires := greatest(coalesce(v_base, now()), now()) + make_interval(hours => v_item.duration_hours);
  end if;

  update user_economy set balance = balance - v_price, updated_at = now()
   where user_id = p_user_id and guild_id = p_guild_id returning balance into v_new;
  if v_item.stock > 0 then update shop_items set stock = stock - 1 where id = p_item_id; end if;

  insert into user_inventory (user_id, guild_id, item_id, item_name, expires_at, role_id, price_paid)
  values (p_user_id, p_guild_id, p_item_id, v_item.name, v_expires, v_item.role_id, v_price);
  insert into economy_transactions (user_id, guild_id, amount, type, meta)
  values (p_user_id, p_guild_id, -v_price, 'shop_buy',
          jsonb_build_object('item_id', p_item_id, 'item', v_item.name, 'expires_at', v_expires));

  return jsonb_build_object('ok', true, 'new_balance', v_new, 'price', v_price, 'role_id', v_item.role_id,
    'expires_at', v_expires, 'renewed', v_base is not null, 'notify_channel_id', v_item.notify_channel_id);
end $$;

create or replace function public.use_shop_item(p_user_id text, p_guild_id text, p_inv_id bigint)
returns jsonb language plpgsql set search_path to 'public' as $$
declare
  v_inv user_inventory%rowtype; v_item shop_items%rowtype;
  v_coins bigint := 0; v_base timestamptz; v_expires timestamptz;
begin
  select * into v_inv from user_inventory
   where id = p_inv_id and user_id = p_user_id and guild_id = p_guild_id and used_at is null for update;
  if not found then return jsonb_build_object('ok', false, 'error', 'not_found'); end if;
  select * into v_item from shop_items where id = v_inv.item_id and guild_id = p_guild_id;
  if not found or not v_item.usable or v_inv.role_id is not null then
    return jsonb_build_object('ok', false, 'error', 'not_usable');
  end if;

  if coalesce(v_item.use_coins, 0) > 0 then
    v_coins := v_item.use_coins
      + floor(random() * (greatest(coalesce(v_item.use_coins_max, 0), v_item.use_coins) - v_item.use_coins + 1))::bigint;
    insert into user_economy (user_id, guild_id, balance) values (p_user_id, p_guild_id, v_coins)
    on conflict (user_id, guild_id) do update set balance = user_economy.balance + v_coins, updated_at = now();
    insert into economy_transactions (user_id, guild_id, amount, type, meta)
    values (p_user_id, p_guild_id, v_coins, 'item_use', jsonb_build_object('item_id', v_item.id, 'item', v_item.name));
  end if;

  if v_item.use_role_id is not null and coalesce(v_item.duration_hours, 0) > 0 then
    select max(expires_at) into v_base from user_inventory
     where user_id = p_user_id and guild_id = p_guild_id and role_id = v_item.use_role_id
       and role_removed_at is null and expires_at > now();
    v_expires := greatest(coalesce(v_base, now()), now()) + make_interval(hours => v_item.duration_hours);
  end if;

  update user_inventory set used_at = now(), role_id = v_item.use_role_id, expires_at = v_expires,
         role_removed_at = null where id = p_inv_id;

  return jsonb_build_object('ok', true, 'coins', v_coins, 'xp', coalesce(v_item.use_xp, 0), 'role_id', v_item.use_role_id,
                            'expires_at', v_expires, 'renewed', v_base is not null, 'message', v_item.use_message);
end $$;

create or replace function public.sell_shop_item(p_user_id text, p_guild_id text, p_inv_id bigint)
returns jsonb language plpgsql set search_path to 'public' as $$
declare v_inv user_inventory%rowtype; v_item shop_items%rowtype; v_value bigint; v_new bigint;
begin
  select * into v_inv from user_inventory
   where id = p_inv_id and user_id = p_user_id and guild_id = p_guild_id and used_at is null for update;
  if not found then return jsonb_build_object('ok', false, 'error', 'not_found'); end if;
  select * into v_item from shop_items where id = v_inv.item_id and guild_id = p_guild_id;
  if not found or v_item.sell_price is null or v_inv.role_id is not null then
    return jsonb_build_object('ok', false, 'error', 'not_sellable');
  end if;
  -- nunca devolve mais do que foi pago (comprar na promoção e revender daria lucro)
  v_value := least(v_item.sell_price, coalesce(v_inv.price_paid, 0));
  update user_inventory set used_at = now() where id = p_inv_id;
  update shop_items set stock = stock + 1 where id = v_item.id and stock >= 0;
  insert into user_economy (user_id, guild_id, balance) values (p_user_id, p_guild_id, v_value)
  on conflict (user_id, guild_id) do update set balance = user_economy.balance + v_value, updated_at = now()
  returning balance into v_new;
  insert into economy_transactions (user_id, guild_id, amount, type, meta)
  values (p_user_id, p_guild_id, v_value, 'shop_sell', jsonb_build_object('item_id', v_item.id, 'item', v_item.name));
  return jsonb_build_object('ok', true, 'value', v_value, 'new_balance', v_new);
end $$;

create or replace function public.gift_shop_item(p_from text, p_to text, p_guild_id text, p_inv_id bigint)
returns boolean language plpgsql set search_path to 'public' as $$
begin
  update user_inventory set bought_by = coalesce(bought_by, user_id), user_id = p_to
   where id = p_inv_id and user_id = p_from and guild_id = p_guild_id and p_from <> p_to
     and used_at is null and role_id is null and item_id is not null;
  return found;
end $$;

revoke execute on function public.use_shop_item(text,text,bigint) from public, anon, authenticated;
revoke execute on function public.sell_shop_item(text,text,bigint) from public, anon, authenticated;
revoke execute on function public.gift_shop_item(text,text,text,bigint) from public, anon, authenticated;
grant execute on function public.use_shop_item(text,text,bigint) to service_role;
grant execute on function public.sell_shop_item(text,text,bigint) to service_role;
grant execute on function public.gift_shop_item(text,text,text,bigint) to service_role;

-- Venda entre membros: paga (com a mesma taxa do /pagar) e entrega o item numa transação só.
create or replace function public.trade_shop_item(
  p_seller text, p_buyer text, p_guild_id text, p_inv_id bigint, p_price bigint, p_received bigint
) returns jsonb language plpgsql set search_path to 'public' as $$
declare v_inv user_inventory%rowtype;
begin
  if p_seller = p_buyer or p_price <= 0 then return jsonb_build_object('ok', false, 'error', 'invalid'); end if;
  select * into v_inv from user_inventory
   where id = p_inv_id and user_id = p_seller and guild_id = p_guild_id
     and used_at is null and role_id is null and item_id is not null for update;
  if not found then return jsonb_build_object('ok', false, 'error', 'not_found'); end if;
  perform 1 from user_economy
   where user_id = p_buyer and guild_id = p_guild_id and balance >= p_price for update;
  if not found then return jsonb_build_object('ok', false, 'error', 'insufficient_balance'); end if;
  perform econ_transfer(p_buyer, p_seller, p_guild_id, p_price, p_received,
    jsonb_build_object('from', p_buyer, 'to', p_seller, 'fee', p_price - p_received,
                       'item', v_inv.item_name, 'item_id', v_inv.item_id));
  update user_inventory set bought_by = coalesce(bought_by, user_id), user_id = p_buyer where id = p_inv_id;
  return jsonb_build_object('ok', true);
end $$;

revoke execute on function public.trade_shop_item(text,text,text,bigint,bigint,bigint) from public, anon, authenticated;
grant execute on function public.trade_shop_item(text,text,text,bigint,bigint,bigint) to service_role;

-- /config vitrine: o admin só desfaz o que ele mesmo escondeu, não o que a equipe do Poin escondeu.
alter table public.featured_servers_ignore add column if not exists pelo_admin boolean not null default false;
