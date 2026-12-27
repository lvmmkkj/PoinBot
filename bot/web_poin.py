"""Painel — Personalizar o Poin e Automações."""
from __future__ import annotations

import io
import json
import logging
import uuid

import discord
from flask import flash, redirect, render_template, request
from PIL import Image

from bot.web import (
    ErroFormulario, _check_csrf, _dashboard_ctx, _exigir_admin, _exigir_canal, _exigir_cargo_permitido,
    _flash_erro, _get_bot, _get_settings_cached, _run_async, web_bp,
)
from cogs.automacoes import ENTAO, GRATIS, MAX_PREMIO, PREMIUM, QUANDO, SE
from shared.cache import guild_cache
from shared.emoji import emoji_valido

logger = logging.getLogger(__name__)


def _premium(ctx: dict) -> bool:
    return bool((ctx.get("premium_info") or {}).get("status"))


# ── Personalizar ─────────────────────────────────────────
def _png(arquivo, lado: int) -> bytes | None:
    """Regrava o que foi enviado como PNG (e recusa o que não for imagem)."""
    if not arquivo or not arquivo.filename:
        return None
    try:
        img = Image.open(arquivo.stream)
        if img.width * img.height > 4096 * 4096:
            raise ErroFormulario("Imagem grande demais (máximo 4096x4096).")
        img = img.convert("RGBA")
    except ErroFormulario:
        raise
    except Exception:
        raise ErroFormulario("Não consegui ler esse arquivo como imagem.")
    img.thumbnail((lado, lado))
    saida = io.BytesIO()
    img.save(saida, "PNG")
    return saida.getvalue()


async def _aplicar(guild, mudar: dict) -> str:
    try:
        await guild.me.edit(**mudar)
    except discord.Forbidden:
        return "O Poin precisa da permissão de mudar o próprio apelido."
    except discord.HTTPException:
        return "O Discord recusou. Trocas de avatar e banner têm limite: tente de novo mais tarde."
    return ""


@web_bp.route("/dashboard/<guild_id>/personalizar", methods=["GET", "POST"])
def dashboard_personalizar(guild_id: str):
    ctx, err = _dashboard_ctx(guild_id, "personalizar", "Personalizar o Poin", "smile")
    if err:
        return err
    guild = _get_bot().get_guild(int(guild_id))

    if request.method == "POST":
        try:
            if not _check_csrf():
                raise ErroFormulario("Sessão expirada.")
            if request.form.get("acao") == "restaurar":  # vale mesmo depois do Premium acabar
                mudar = {"nick": None, "avatar": None, "banner": None, "bio": None}
            else:
                if not _premium(ctx):
                    raise ErroFormulario("Personalizar o Poin é do Premium.")
                mudar = {"nick": (request.form.get("nome") or "").strip()[:32] or None}
                if avatar := _png(request.files.get("avatar"), 512):
                    mudar["avatar"] = avatar
                if banner := _png(request.files.get("banner"), 1360):
                    mudar["banner"] = banner
                if bio := (request.form.get("bio") or "").strip()[:190]:
                    mudar["bio"] = bio
            _exigir_admin(guild_id)
            erro = _run_async(_aplicar(guild, mudar))
            if erro != "":
                raise ErroFormulario(erro or "O Discord demorou demais. Tente de novo.")
            flash("Poin atualizado neste servidor.", "success")
        except Exception as e:
            logger.exception("[Dashboard/personalizar] guild=%s: %s", guild_id, e)
            _flash_erro(e)
        return redirect(f"/dashboard/{guild_id}/personalizar")

    me = getattr(guild, "me", None)
    return render_template(
        "dashboard/personalizar.html", premium=_premium(ctx),
        apelido=(getattr(me, "nick", None) or ""),
        avatar=str(me.display_avatar.url) if me and getattr(me, "display_avatar", None) else "", **ctx)


# ── Automações ───────────────────────────────────────────
def _numero(v: str, maximo: int, nome: str) -> str:
    if not v.isdigit() or not 0 < int(v) <= maximo:
        raise ErroFormulario(f"{nome}: use um número de 1 a {maximo}.")
    return v


def ler_automacoes(bruto: str, guild_id: str, antigas: list, maximo: int) -> list[dict]:
    """Valida o que veio do editor. Cargo que já estava salvo não é conferido de novo."""
    try:
        regras = json.loads(bruto)
        assert isinstance(regras, list)
    except Exception:
        raise ErroFormulario("Não entendi as automações. Recarregue a página.")
    if len(regras) > maximo and len(regras) > len(antigas):
        raise ErroFormulario(f"Você pode ter até {maximo} automações. No Premium são {PREMIUM}.")
    guild = _get_bot().get_guild(int(guild_id))
    cargos_ok = {str(a.get("valor")) for r in antigas for a in r.get("entao") or [] if a["tipo"].endswith("_cargo")}
    canais = {str(c.id) for c in guild.text_channels}
    cargos = {str(r.id) for r in guild.roles}
    saida = []
    for i, r in enumerate(regras[:PREMIUM], 1):
        nome = str(r.get("nome") or f"Automação {i}").strip()[:60]
        quando = r.get("quando")
        if quando not in QUANDO:
            raise ErroFormulario(f"{nome}: escolha quando ela começa.")
        cargo_gatilho = str(r.get("cargo") or "")
        if quando == "cargo" and cargo_gatilho not in cargos:
            raise ErroFormulario(f"{nome}: escolha qual cargo dispara a automação.")
        se, entao = [], []
        for c in (r.get("se") or [])[:5]:
            tipo, v = c.get("tipo"), str(c.get("valor") or "").strip()[:100]
            if tipo not in SE or not v:
                raise ErroFormulario(f"{nome}: há uma condição sem valor.")
            if tipo in ("nivel", "rep", "conta_dias", "membro_dias", "chance"):
                v = _numero(v, 100 if tipo == "chance" else 100_000, SE[tipo])
            se.append({"tipo": tipo, "valor": v})
        for a in (r.get("entao") or [])[:5]:
            tipo, v = a.get("tipo"), str(a.get("valor") or "").strip()[:100]
            texto = str(a.get("texto") or "").strip()[:1500]
            if tipo not in ENTAO:
                raise ErroFormulario(f"{nome}: há uma ação inválida.")
            if tipo in ("enviar", "dm", "responder") and not texto:
                raise ErroFormulario(f"{nome}: escreva a mensagem.")
            if tipo in ("responder", "reagir") and quando not in ("mensagem", "reacao"):
                raise ErroFormulario(f"{nome}: responder e reagir precisam de uma mensagem.")
            if tipo == "enviar":
                if v not in canais:
                    raise ErroFormulario(f"{nome}: escolha o canal.")
                _exigir_canal(guild_id, v)
            elif tipo.endswith("_cargo"):
                if v not in cargos:
                    raise ErroFormulario(f"{nome}: escolha o cargo.")
                if v not in cargos_ok:
                    _exigir_cargo_permitido(guild_id, v)
            elif tipo in ("xp", "moedas"):
                v = _numero(v, MAX_PREMIO, ENTAO[tipo])
            elif tipo == "reagir" and not emoji_valido(v):
                raise ErroFormulario(f"{nome}: use um único emoji.")
            entao.append({"tipo": tipo, "valor": v, "texto": texto})
        if not entao:
            raise ErroFormulario(f"{nome}: escolha pelo menos uma ação.")
        saida.append({"id": str(r.get("id") or uuid.uuid4().hex[:8])[:16], "nome": nome, "on": bool(r.get("on")),
                      "quando": quando, "cargo": cargo_gatilho if quando == "cargo" else "",
                      "se": se, "entao": entao})
    return saida


@web_bp.route("/dashboard/<guild_id>/automacoes", methods=["GET", "POST"])
def dashboard_automacoes(guild_id: str):
    ctx, err = _dashboard_ctx(guild_id, "automacoes", "Automações", "zap")
    if err:
        return err
    bot = _get_bot()
    maximo = PREMIUM if _premium(ctx) else GRATIS

    if request.method == "POST":
        try:
            if not _check_csrf():
                raise ErroFormulario("Sessão expirada.")
            _exigir_admin(guild_id)  # automação dá moedas, XP e cargos
            antigas = _get_settings_cached(guild_id).get("automacoes") or []
            regras = ler_automacoes(request.form.get("automacoes_json") or "[]", guild_id, antigas, maximo)
            bot.supabase.table("guild_settings").upsert(
                {"guild_id": guild_id, "automacoes": regras}, on_conflict="guild_id").execute()
            flash("Automações salvas!", "success")
        except Exception as e:
            logger.exception("[Dashboard/automacoes] guild=%s: %s", guild_id, e)
            _flash_erro(e)
        guild_cache.invalidate(f"settings:{guild_id}")
        return redirect(f"/dashboard/{guild_id}/automacoes")

    guild = bot.get_guild(int(guild_id))
    return render_template(
        "dashboard/automacoes.html", regras=_get_settings_cached(guild_id).get("automacoes") or [],
        quando=QUANDO, se=SE, entao=ENTAO, maximo=maximo,
        canais=[{"id": str(c.id), "nome": "#" + c.name} for c in guild.text_channels],
        cargos=[{"id": str(r.id), "nome": "@" + r.name} for r in guild.roles
                if not r.is_default() and not r.managed], **ctx)
