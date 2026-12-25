"""Ranking global só com quem tem XP num servidor onde o Poin ainda está."""

# shortcut: olha só os 90 primeiros (cabe no teto de 1000 linhas do Supabase); paginar se sobrar menos de 10
CANDIDATOS = 90


def lideres_ativos(supabase, bot, limite: int = 20) -> list[tuple[dict, object]]:
    """[(linha do global_ranking, servidor ativo de mais XP)], do maior XP total ao menor."""
    linhas = supabase.table("global_ranking").select("user_id, total_xp") \
        .order("total_xp", desc=True).limit(CANDIDATOS).execute().data or []
    ativos = [str(g.id) for g in bot.guilds]
    if not linhas or not ativos:
        return []
    niveis = supabase.table("user_levels").select("user_id, guild_id") \
        .in_("user_id", [str(r["user_id"]) for r in linhas]).in_("guild_id", ativos) \
        .order("exp", desc=True).execute().data or []
    principal = {}
    for n in niveis:
        principal.setdefault(str(n["user_id"]), n["guild_id"])
    pares = []
    for r in linhas:
        gid = principal.get(str(r["user_id"]))
        guild = bot.get_guild(int(gid)) if gid else None
        if guild:
            pares.append((r, guild))
    return pares[:limite]
