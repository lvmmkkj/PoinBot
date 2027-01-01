"""Painel: aba Mensagens (punições e canal armadilha). Importado pelo web_dashboard."""
from __future__ import annotations

import logging

from flask import flash, redirect, render_template, request

from bot.web import (
    ErroFormulario, _check_csrf, _dashboard_ctx, _exigir_admin, _exigir_canal,
    _flash_erro, _get_bot, _get_settings_cached, _num, _run_async, web_bp,
)
from cogs.moderation.armadilha import publicar_aviso
from shared import mensagens as msgs
from shared.cache import guild_cache

logger = logging.getLogger(__name__)


def _texto(form, nome: str, limite: int) -> str:
    return (form.get(nome) or "").replace("\r\n", "\n").strip()[:limite]


def _ler_mensagens(form) -> dict:
    acoes = {}
    for acao in msgs.ACOES:
        dados = {k: _texto(form, f"{acao}_{k}", lim) for k, lim in
                 (("dm_titulo", 200), ("dm_texto", 2000), ("titulo", 200), ("texto", 2000))}
        dados = {k: v for k, v in dados.items() if v}
        if acao not in msgs.SEM_DM and form.get(f"{acao}_dm_on") != "1":
            dados["dm_on"] = False
        if dados:
            acoes[acao] = dados
    modo = form.get("resposta")
    return {
        "resposta": modo if modo in msgs.MODOS else "publica",
        "segundos": _num(form.get("segundos"), 10, 3, 300, "Segundos"),
        "acoes": acoes,
        "textos": {k: v for k in msgs.TEXTOS if (v := _texto(form, f"tx_{k}", 1500))},
    }


def _ler_armadilha(guild_id: str, form) -> dict:
    ligado, canal = form.get("on") == "1", (form.get("canal") or "").strip()
    if ligado:
        _exigir_canal(guild_id, canal)
    acao = form.get("acao_armadilha")
    return {
        "on": ligado, "canal": canal,
        "acao": acao if acao in msgs.ACOES_ARMADILHA else "softban",
        "titulo": _texto(form, "arm_titulo", 200),
        "aviso": _texto(form, "arm_aviso", 2000),
        "dm_texto": _texto(form, "arm_dm", 2000),
    }


@web_bp.route("/dashboard/<guild_id>/mensagens", methods=["GET", "POST"])
def dashboard_mensagens(guild_id: str):
    ctx, err = _dashboard_ctx(guild_id, "mensagens", "Mensagens", "message-square")
    if err:
        return err
    assert ctx is not None
    bot = _get_bot()

    if request.method == "POST":
        if not _check_csrf():
            flash("Sessão expirada.", "error")
            return redirect(f"/dashboard/{guild_id}/mensagens")
        try:
            _exigir_admin(guild_id)
            armadilha = request.form.get("secao") == "armadilha"
            coluna = "armadilha" if armadilha else "mensagens"
            dados = _ler_armadilha(guild_id, request.form) if armadilha else _ler_mensagens(request.form)
            bot.supabase.table("guild_settings").upsert(
                {"guild_id": guild_id, coluna: dados}, on_conflict="guild_id",
            ).execute()
            flash("Salvo!", "success")
            if armadilha and dados["on"] and request.form.get("publicar") == "1":
                canal = bot.get_guild(int(guild_id)).get_channel(int(dados["canal"]))
                if _run_async(_publicar(canal, dados)) is not True:
                    flash("Salvo, mas não consegui publicar o aviso no canal.", "error")
        except Exception as e:
            if not isinstance(e, ErroFormulario):
                logger.exception("[Dashboard/mensagens] guild=%s: %s", guild_id, e)
            _flash_erro(e)
        guild_cache.invalidate(f"settings:{guild_id}")
        return redirect(f"/dashboard/{guild_id}/mensagens")

    guild = bot.get_guild(int(guild_id))
    canais = [{"id": str(c.id), "name": c.name} for c in guild.text_channels] if guild else []
    settings = _get_settings_cached(guild_id)
    return render_template(
        "dashboard/mensagens.html", canais=canais, cfg=settings.get("mensagens") or {},
        arm=settings.get("armadilha") or {}, acoes=msgs.ACOES, sem_dm=msgs.SEM_DM, modos=msgs.MODOS,
        textos=msgs.TEXTOS, acoes_armadilha=msgs.ACOES_ARMADILHA, variaveis=msgs.VARIAVEIS, aviso_padrao=msgs.AVISO_PADRAO, **ctx,
    )


async def _publicar(canal, cfg: dict) -> bool:
    await publicar_aviso(canal, cfg)
    return True
