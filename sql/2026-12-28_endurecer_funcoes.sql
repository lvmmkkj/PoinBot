-- Fixa o search_path das funções e fecha rls_auto_enable para visitantes (avisos do Supabase).
do $$ declare f record; begin
  for f in select p.oid::regprocedure as nome from pg_proc p
    where p.pronamespace = 'public'::regnamespace and p.proconfig is null and p.proname in (
      'increment_global_xp','econ_add_balance','econ_transfer','buy_shop_item','track_user_message',
      'increment_voice_seconds','track_guild_activity','increment_user_xp','econ_claim','increment_profile_views',
      'bulk_increment_voice_xp','set_updated_at','reset_weekly_xp','get_guild_rank','bulk_increment_voice_xp_v2')
  loop execute format('alter function %s set search_path = public, extensions', f.nome); end loop;
end $$;
revoke execute on function public.rls_auto_enable() from public, anon, authenticated;
