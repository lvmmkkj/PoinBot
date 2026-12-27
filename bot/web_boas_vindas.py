"""Painel — Boas-vindas: mensagens de entrada e saída, cartão, DM e cargo automático."""
from __future__ import annotations

import logging

import discord
from flask import Response, flash, jsonify, redirect, render_template, request, session

from bot.web import (
    ErroFormulario, _check_csrf, _dashboard_ctx, _exigir_canal, _exigir_cargo_permitido,
    _flash_erro, _get_bot, _get_settings_cached, _run_async, _safe_hex_color, web_bp,
)
from cogs.config.boas_vindas import ESTILOS, PADRAO, cartao_de, montar, sem_premium
from cogs.config.boas_vindas import FONTES, FORMAS, IMAGENS, NUMEROS, PREDEFINICOES, ler_arte
from shared.cache import guild_cache
from utils.imagem_url import checar_imagem_url, formato_valido

logger = logging.getLogger(__name__)


_LINKS = {"autor_icone": "ícone do autor", "miniatura": "miniatura", "imagem": "imagem grande",
          "rodape_icone": "ícone do rodapé"}


def _ler(form) -> dict:
    """Configuração como está no formulário (sem validar canal nem link)."""
    def campo(nome, limite):
        return (form.get(nome) or "").strip()[:limite]

    def mensagem(p):
        estilo = form.get(f"{p}_estilo")
        nomes, valores, lados = (form.getlist(f"{p}_campo_{k}[]") for k in ("nome", "valor", "lado"))
        return {
            "on": form.get(f"{p}_on") == "1", "estilo": estilo if estilo in ESTILOS else "texto",
            "mensagem": campo(f"{p}_mensagem", 1800), "fora": campo(f"{p}_fora", 1000),
            "e_titulo": campo(f"{p}_e_titulo", 256), "e_cor": _safe_hex_color(form.get(f"{p}_e_cor"), PADRAO["cor"]),
            "autor": campo(f"{p}_autor", 256), "rodape": campo(f"{p}_rodape", 300),
            **{k: campo(f"{p}_{k}", 500) for k in _LINKS},
            "campos": [{"name": n.strip()[:256], "value": v.strip()[:1024], "inline": l == "1"}
                       for n, v, l in zip(nomes, valores, lados) if n.strip() and v.strip()][:10],
        }

    return {
        "entrada": {
            **mensagem("entrada"), "canal": campo("entrada_canal", 25), "cartao": form.get("cartao") == "1",
            "layout": "esquerda" if form.get("layout") == "esquerda" else "centro",
            "titulo": campo("titulo", 80), "subtitulo": campo("subtitulo", 100),
            "cor": _safe_hex_color(form.get("cor"), PADRAO["cor"]), "fundo": campo("fundo", 500),
            "arte": ler_arte({k[5:]: v for k, v in form.items() if k.startswith("arte_")}),
        },
        "saida": {**mensagem("saida"), "canal": campo("saida_canal", 25)},
        "dm": mensagem("dm"),
    }


def _checar_links(cfg: dict) -> None:
    for parte in cfg.values():
        for chave, nome in _LINKS.items():
            url = parte.get(chave)
            if url and url != "{avatar}" and not formato_valido(url):
                raise ErroFormulario(f"O link de {nome} precisa começar com http:// ou https://.")


def _checar_tamanho(cfg: dict) -> None:
    """O Discord recusa embed acima de 6000 e Moderno acima de 4000; a folga cobre as variáveis."""
    for parte, p in cfg.items():
        campos = sum(len(c["name"]) + len(c["value"]) for c in p["campos"])
        soma = campos + sum(len(p[k]) for k in ("mensagem", "e_titulo", "rodape"))
        total, limite = {"embed": (soma + len(p["autor"]), 5600), "moderno": (soma + len(p["fora"]), 3600)}.get(
            p["estilo"], (0, 0))
        if total > limite:
            nome = {"saida": "saída", "dm": "mensagem privada"}.get(parte, parte)
            raise ErroFormulario(f"A mensagem de {nome} ficou grande demais para o Discord ({total} de {limite}).")


def _membro(guild_id: str):
    guild = _get_bot().get_guild(int(guild_id))
    uid = int((session.get("discord_user") or {}).get("id") or 0)
    membro = guild and (guild.get_member(uid) or _run_async(guild.fetch_member(uid), quiet=True))
    if not membro:
        raise ErroFormulario("Não encontrei você neste servidor.")
    return membro


def _premium(ctx: dict) -> bool:
    return bool((ctx.get("premium_info") or {}).get("status"))


async def _testar(membro, cfg: dict) -> str:
    try:
        await membro.send(**await montar(membro, "entrada", cfg["entrada"]))
    except discord.Forbidden:
        return "Não consegui te enviar a mensagem. Libere as DMs deste servidor e tente de novo."
    except discord.HTTPException:
        return "O Discord recusou a mensagem. Confira o texto."
    return ""


@web_bp.route("/dashboard/<guild_id>/boas-vindas", methods=["GET", "POST"])
def dashboard_boas_vindas(guild_id: str):
    ctx, err = _dashboard_ctx(guild_id, "welcome", "Boas-vindas", "hand")
    if err:
        return err
    bot = _get_bot()
    url = f"/dashboard/{guild_id}/boas-vindas"

    if request.method == "POST":
        testar = request.form.get("acao") == "testar"
        if not _check_csrf():
            if testar:
                return jsonify(erro="Sessão expirada. Recarregue a página."), 403
            flash("Sessão expirada.", "error")
            return redirect(url)
        try:
            cfg = _ler(request.form)
            _checar_links(cfg)
            _checar_tamanho(cfg)
            fundo = cfg["entrada"]["fundo"]
            if not _premium(ctx):
                if testar:
                    cfg = sem_premium(cfg)
                    fundo = ""
                elif fundo and fundo != ((_get_settings_cached(guild_id).get("boas_vindas") or {}).get("entrada") or {}).get("fundo"):
                    raise ErroFormulario("Fundo próprio na imagem é do Premium.")
            if fundo and (erro := checar_imagem_url(fundo)):
                raise ErroFormulario(erro)
            salva = ((_get_settings_cached(guild_id).get("boas_vindas") or {}).get("entrada") or {}).get("arte") or {}
            for nome in IMAGENS:
                link = cfg["entrada"].get("arte", {}).get(nome)
                if not link:
                    continue
                if not _premium(ctx) and link != salva.get(nome) and not testar:
                    raise ErroFormulario("Imagens próprias no cartão são do Premium.")
                if erro := checar_imagem_url(link):
                    raise ErroFormulario(erro)
            if testar:
                erro = _run_async(_testar(_membro(guild_id), cfg))
                return jsonify(erro="Não foi possível confirmar o envio." if erro is None else erro)

            atuais = _get_settings_cached(guild_id)
            if not _premium(ctx):  # rodapé é do Premium: fica o que já estava salvo
                for parte, dados in cfg.items():
                    antes = (atuais.get("boas_vindas") or {}).get(parte) or {}
                    dados.update(rodape=antes.get("rodape", ""), rodape_icone=antes.get("rodape_icone", ""))
            for chave, nome in (("entrada", "entrada"), ("saida", "saída")):
                if cfg[chave]["on"]:
                    if not cfg[chave]["canal"]:
                        raise ErroFormulario(f"Escolha o canal da mensagem de {nome}.")
                    _exigir_canal(guild_id, cfg[chave]["canal"])
            cargo = request.form.get("join_role_id") or None
            if cargo and cargo != str(atuais.get("join_role_id") or ""):
                _exigir_cargo_permitido(guild_id, cargo)
            bot.supabase.table("guild_settings").upsert(
                {"guild_id": guild_id, "boas_vindas": cfg, "join_role_id": cargo}, on_conflict="guild_id",
            ).execute()
            flash("Boas-vindas salvas!", "success")
        except Exception as e:
            if testar:
                return jsonify(erro=str(e) if isinstance(e, ErroFormulario) else "Não foi possível enviar o teste.")
            logger.exception("[Dashboard/boas-vindas] guild=%s: %s", guild_id, e)
            _flash_erro(e)
        guild_cache.invalidate(f"settings:{guild_id}")
        return redirect(url)

    settings = _get_settings_cached(guild_id)
    guild = bot.get_guild(int(guild_id))
    return render_template(
        "dashboard/welcome.html", avatar=(session.get("discord_user") or {}).get("avatar_url") or "", settings=settings, cfg=settings.get("boas_vindas") or {}, padrao=PADRAO,
        canais=list(guild.text_channels) if guild else [], premium=_premium(ctx),
        membros=getattr(guild, "member_count", None) or 0,
        fontes=FONTES, formas=FORMAS, numeros=NUMEROS, imagens=IMAGENS, modelos=PREDEFINICOES,
        roles=[{"id": str(r.id), "name": r.name} for r in guild.roles
               if not r.is_default() and not r.managed] if guild else [],
        **ctx,
    )


@web_bp.route("/dashboard/<guild_id>/boas-vindas/previa.png")
def previa_boas_vindas(guild_id: str):
    """O mesmo desenho que o bot envia, com o que está no formulário."""
    ctx, err = _dashboard_ctx(guild_id, "welcome", "Boas-vindas", "hand")
    if err:
        return err
    try:
        cfg = _ler(request.args)
        png = _run_async(cartao_de(_membro(guild_id), (cfg if _premium(ctx) else sem_premium(cfg))["entrada"]))
    except ErroFormulario as e:
        return str(e), 404
    if not png:
        return "Não foi possível gerar a imagem.", 503
    return Response(png, mimetype="image/gif" if png[:3] == b"GIF" else "image/png", headers={"Cache-Control": "no-store"})
