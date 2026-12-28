"""Mochila, evolução e álbum de conquistas do /meu-perfil."""
from __future__ import annotations

import logging
from datetime import datetime, timezone

from flask import flash, redirect, request, session

from bot.web import _check_csrf, _get_bot, web_bp
from shared.conquistas import CONQUISTAS, POR_ID, atingidas, valor_campo
from shared.constants import xp_no_nivel
from utils.artes import bloqueio

logger = logging.getLogger(__name__)
MAX_DESTAQUES = 3


def _data(iso: str | None) -> datetime | None:
    try:
        return datetime.fromisoformat(str(iso).replace("Z", "+00:00")) if iso else None
    except ValueError:
        return None


def mochila(sb, guild_id: str, user_id: str) -> dict | None:
    try:
        cart = sb.table("user_economy").select("balance, daily_streak") \
            .eq("user_id", str(user_id)).eq("guild_id", str(guild_id)).execute().data
        cfg = sb.table("guild_config").select("currency_symbol").eq("guild_id", str(guild_id)).execute().data
        inv = sb.table("user_inventory").select("expires_at, role_removed_at, shop_items(name)") \
            .eq("user_id", str(user_id)).eq("guild_id", str(guild_id)) \
            .order("bought_at", desc=True).limit(50).execute().data or []
    except Exception as e:
        logger.warning("[perfil/mochila] %s", e)
        return None
    agora = datetime.now(timezone.utc)
    itens = []
    for i in inv:
        vence = _data(i.get("expires_at"))
        if not i.get("shop_items") or i.get("role_removed_at") or (vence and vence <= agora):
            continue
        itens.append({"nome": i["shop_items"]["name"], "vence": int(vence.timestamp()) if vence else None})
    c = cart[0] if cart else {}
    return {
        "saldo": int(c.get("balance") or 0),
        "sequencia": int(c.get("daily_streak") or 0),
        "moeda": (cfg[0].get("currency_symbol") if cfg else None) or "🪙",
        "itens": itens,
    }


def evolucao(sb, guild, guild_id: str, user_id: str) -> dict | None:
    try:
        res = sb.table("user_levels").select("level, exp") \
            .eq("user_id", str(user_id)).eq("guild_id", str(guild_id)).execute().data
        acima = sb.table("user_levels").select("user_id", count="exact").eq("guild_id", str(guild_id)) \
            .gt("exp", int(res[0].get("exp") or 0)).limit(1).execute().count if res else None
        premios = sb.table("level_rewards").select("level_required, role_id") \
            .eq("guild_id", str(guild_id)).order("level_required").execute().data or []
    except Exception as e:
        logger.warning("[perfil/evolucao] %s", e)
        return None
    nivel = int(res[0].get("level") or 0) if res else 0
    dentro, precisa = xp_no_nivel(int(res[0].get("exp") or 0) if res else 0, nivel)
    proximo = None
    for p in premios:
        cargo = guild.get_role(int(p["role_id"])) if int(p["level_required"]) > nivel else None
        if cargo:
            proximo = {"nivel": int(p["level_required"]), "cargo": cargo.name}
            break
    return {"nivel": nivel, "xp": dentro, "precisa": precisa, "falta": max(0, precisa - dentro),
            "pct": min(100, dentro * 100 // precisa) if precisa else 0, "proximo": proximo,
            "rank": None if acima is None else acima + 1}


def montar_album(ganhas: set[str], linhas: list[dict]) -> list[dict]:
    """Conquistas são por servidor: vale a melhor marca do membro entre eles."""
    ganhas = ganhas.union(*(atingidas(r) for r in linhas))
    album = []
    for cid, emoji, nome, desc, campo, meta in CONQUISTAS:
        valor = meta if cid in ganhas else max((valor_campo(r, campo) for r in linhas), default=0)
        album.append({"id": cid, "emoji": emoji, "nome": nome, "desc": desc, "ganha": cid in ganhas,
                      "valor": min(valor, meta), "meta": meta, "pct": min(100, valor * 100 // meta)})
    return album


def ids_ganhos(sb, user_id: str) -> set[str]:
    res = sb.table("user_achievements").select("ach_id").eq("user_id", str(user_id)).execute()
    return {r["ach_id"] for r in res.data or []} & set(POR_ID)


def album(sb, user_id: str) -> list[dict]:
    try:
        linhas = sb.table("user_levels").select("*").eq("user_id", str(user_id)).execute().data or []
        return montar_album(ids_ganhos(sb, user_id), linhas)
    except Exception as e:
        logger.warning("[perfil/album] %s", e)
        return []


def escolher_destaques(pedidos: list[str], album_: list[dict]) -> list[str]:
    ganhas = {c["id"] for c in album_ if c["ganha"]}
    return [p for p in dict.fromkeys(pedidos) if p in ganhas][:MAX_DESTAQUES]


@web_bp.route("/meu-perfil/destaques", methods=["POST"])
def salvar_destaques():
    if not session.get("discord_user"):
        return redirect("/auth/discord")
    user_id = session["discord_user"]["id"]
    bot = _get_bot()
    if not bot:
        return "Bot offline.", 500
    if not _check_csrf():
        flash("Sessão expirada.", "error")
    elif bloqueio(bot.supabase, user_id):
        flash("Seu perfil está bloqueado para edição por uso indevido.", "error")
    else:
        escolha = escolher_destaques(request.form.getlist("destaques"), album(bot.supabase, user_id))
        try:
            bot.supabase.table("user_profiles").upsert(
                {"guild_id": "global", "user_id": str(user_id), "destaques": ",".join(escolha) or None},
                on_conflict="guild_id,user_id").execute()
            flash("Destaques salvos!", "success")
        except Exception as e:
            logger.exception("[perfil/destaques] %s", e)
            flash("Não foi possível salvar os destaques agora.", "error")
    return redirect("/meu-perfil#album")
