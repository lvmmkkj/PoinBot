"""Telas do painel do servidor e a API de estatísticas.

Importado no fim de bot/web.py (usa o mesmo blueprint e os helpers de lá).
"""
from __future__ import annotations

import csv
import io
import logging
import re
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone, timedelta
from flask import flash, Response
from cogs.leveling.rewards import sem_rodape_proprio
from shared.constants import LOG_HERDA
from shared.emoji import emoji_valido
from shared.protecoes import EMOJIS_COMUNS, canal_publico, riscos_automod
from shared.cache import guild_cache
import discord
from flask import jsonify, redirect, render_template, request, session
from bot.rbac import require_guild_access
from cogs.leveling.rewards import validar_anuncio
from cogs.moderation.automod import _compiled

from bot.web import (
    ErroFormulario,
    _campos_engajamento,
    _check_csrf,
    _dashboard_ctx,
    _exigir_admin,
    _exigir_canal,
    _exigir_cargo_permitido,
    _flash_erro,
    _get_bot,
    _get_settings_cached,
    _num,
    _run_async,
    _testar_anuncio_dm,
    _safe_hex_color,
    web_bp,
)

import bot.web_boas_vindas  # noqa: E402,F401  (registra as rotas de Boas-vindas)
import bot.web_poin  # noqa: E402,F401  (Personalizar e Automações)
import bot.web_mensagens  # noqa: E402,F401  (Mensagens de punição e canal armadilha)

logger = logging.getLogger(__name__)


# ============================================================
# Dashboard — XP & Níveis
# ============================================================
@web_bp.route("/dashboard/<guild_id>/levels", methods=["GET", "POST"])
def dashboard_levels(guild_id: str):
    ctx, err = _dashboard_ctx(guild_id, "levels", "XP & Níveis", "bar-chart-2")
    if err:
        return err
    assert ctx is not None

    bot = _get_bot()

    if request.method == "POST":
        testar = request.form.get("acao") == "testar"
        if not _check_csrf():
            if testar:
                return jsonify(erro="Sessão expirada. Recarregue a página."), 403
            flash("Sessão expirada.", "error")
            return redirect(f"/dashboard/{guild_id}/levels")

        form_type = request.form.get("form_type")

        try:
            if form_type == "general":
                announce_type = (request.form.get("announce_type") or "embed").lower()
                if announce_type not in ("embed", "modern", "text"):
                    announce_type = "embed"
                announce_channel = (request.form.get("announce_channel") or "").strip() or None
                if announce_channel == "__dm__":
                    announce_mode, announce_channel = "dm", None
                elif announce_channel == "__off__":
                    announce_mode, announce_channel = "off", None
                elif announce_channel and announce_channel.isdigit():
                    announce_mode = "canal"
                else:
                    announce_mode, announce_channel = "atual", None

                if announce_type == "text":
                    announce_message = (request.form.get("announce_message_text") or "").strip() or None
                else:
                    announce_message = (request.form.get("announce_message") or "").strip() or None

                field_names = request.form.getlist("field_name[]")
                field_values = request.form.getlist("field_value[]")
                field_inlines = request.form.getlist("field_inline[]")

                fields = []
                for i in range(len(field_names)):
                    valor = field_values[i].strip() if i < len(field_values) else ""
                    if field_names[i].strip() or valor:
                        fields.append({
                            "name": field_names[i].strip(),
                            "value": valor,
                            "inline": i < len(field_inlines) and field_inlines[i] == "true",
                        })

                atuais = _get_settings_cached(guild_id)
                join_role_id = request.form.get("join_role_id") or None
                # Cargo que já estava salvo não é revalidado (permite editar o resto)
                if not testar and join_role_id and join_role_id != str(atuais.get("join_role_id") or ""):
                    _exigir_cargo_permitido(guild_id, join_role_id)

                payload = {
                    "guild_id": guild_id,
                    "min_xp": _num(request.form.get("min_xp"), 15, 1, 200, "XP mínimo"),
                    "max_xp": _num(request.form.get("max_xp"), 25, 1, 200, "XP máximo"),
                    "cooldown": _num(request.form.get("cooldown"), 60, 2, 3600, "Cooldown"),
                    "announce_type": announce_type,
                    "announce_channel": announce_channel,
                    "announce_mode": announce_mode,
                    "announce_message": announce_message,
                    "announce_title": (request.form.get("announce_title") or "🎉 Level Up!"),
                    "announce_color": _safe_hex_color(request.form.get("announce_color"), "#F08742"),
                    "announce_author_name": (request.form.get("announce_author_name") or "").strip() or None,
                    "announce_author_icon": (request.form.get("announce_author_icon") or "").strip() or None,
                    "announce_thumbnail": (request.form.get("announce_thumbnail") or "").strip() or None,
                    "announce_image": (request.form.get("announce_image") or "").strip() or None,
                    "announce_footer_text": (request.form.get("announce_footer_text") or "").strip(),  # vazio = sem rodapé
                    "announce_footer_icon": (request.form.get("announce_footer_icon") or "").strip() or None,
                    "announce_fields": fields,
                }
                # o cargo de entrada agora é salvo em Boas-vindas; sem o campo, não apaga
                if "join_role_id" in request.form:
                    payload["join_role_id"] = join_role_id
                if request.form.get("stack_roles") in ("acumular", "substituir"):
                    payload["stack_roles"] = request.form["stack_roles"]
                # Página aberta antes desta versão não tem estes campos: não apaga o que está salvo
                if not testar and "prestige_level" in request.form:
                    payload.update(_campos_engajamento(guild_id, request.form, atuais))
                if payload["min_xp"] > payload["max_xp"]:
                    raise ErroFormulario("O XP mínimo não pode ser maior que o máximo.")
                if erro := validar_anuncio(payload):
                    raise ErroFormulario(erro)
                if not ctx["premium_info"].get("status"):  # rodapé é do Premium: não grava por cima
                    del payload["announce_footer_text"], payload["announce_footer_icon"]
                    atuais = sem_rodape_proprio(atuais)
                if testar:
                    # Usa o que está no formulário, sem salvar.
                    erro = _run_async(_testar_anuncio_dm(
                        bot, guild_id, session["discord_user"]["id"],
                        {**atuais, **payload},
                    ))
                    if erro is None:  # _run_async devolve None em timeout ou bot offline
                        erro = "Não foi possível confirmar o envio. Tente novamente em instantes."
                    return jsonify(erro=erro)
                bot.supabase.table("guild_settings").upsert(payload, on_conflict="guild_id").execute()
                flash("Configurações salvas!", "success")

            elif form_type == "reward_create":
                level = _num(request.form.get("level_required"), 1, 1, 1000, "Nível")
                role_id = request.form.get("role_id") or ""
                _exigir_cargo_permitido(guild_id, role_id)
                bot.supabase.table("level_rewards").upsert({
                    "guild_id": guild_id, "level_required": level, "role_id": role_id,
                }, on_conflict="guild_id,level_required").execute()
                flash("Recompensa adicionada!", "success")

            elif form_type == "blacklist":
                bot.supabase.table("guild_settings").upsert({
                    "guild_id": guild_id,
                    "blacklisted_roles": request.form.getlist("bl_roles"),
                    "blacklisted_text_channels": request.form.getlist("bl_channels"),
                    "blacklisted_voice_channels": request.form.getlist("bl_voice"),
                }).execute()
                flash("Lista negra atualizada!", "success")

            elif form_type == "reward_delete":
                level = int(request.form["level_required"])
                bot.supabase.table("level_rewards").delete() \
                    .eq("guild_id", guild_id).eq("level_required", level).execute()
                flash("Recompensa removida.", "success")

        except Exception as e:
            if testar and isinstance(e, ErroFormulario):
                return jsonify(erro=str(e))
            if testar:
                logger.exception("[Dashboard/levels] erro no teste guild=%s: %s", guild_id, e)
                return jsonify(erro="Confira os valores do formulário e tente de novo."), 400
            logger.exception(
                "[Dashboard/levels] erro ao salvar guild=%s form=%s: %s",
                guild_id, form_type, e,
            )
            _flash_erro(e)

        from shared.cache import guild_cache
        guild_cache.invalidate(f"settings:{guild_id}")
        return redirect(f"/dashboard/{guild_id}/levels")

    settings = _get_settings_cached(guild_id)

    rewards_db = bot.supabase.table("level_rewards").select("*") \
        .eq("guild_id", guild_id).order("level_required").execute().data or []

    guild_obj = bot.get_guild(int(guild_id))
    roles_list = [{"id": str(r.id), "name": r.name}
                  for r in guild_obj.roles if not r.is_default() and not r.managed] if guild_obj else []
    text_channels = list(guild_obj.text_channels) if guild_obj else []

    rewards = []
    for r in rewards_db:
        role = guild_obj.get_role(int(r["role_id"])) if guild_obj else None
        color_hex = f"#{role.color.value:06x}" if role and role.color.value != 0 else "#99aab5"
        rewards.append({
            "level_required": r["level_required"],
            "role_id": r["role_id"],
            "role_exists": role is not None,
            "role_name": role.name if role else "Desconhecido",
            "role_color": color_hex,
        })

    voice_channels = [*guild_obj.voice_channels, *guild_obj.stage_channels] if guild_obj else []
    listas = {k: {str(i) for i in settings.get(k) or []}
              for k in ("blacklisted_roles", "blacklisted_text_channels", "blacklisted_voice_channels")}

    return render_template(
        "dashboard/levels.html",
        voice_channels=voice_channels,
        listas=listas,
        settings=settings,
        rewards=rewards,
        roles=roles_list,
        text_channels=text_channels,
        **ctx,
    )


# ============================================================
# Dashboard — Premium
# ============================================================
@web_bp.route("/dashboard/<guild_id>/premium", methods=["GET", "POST"])
def dashboard_premium(guild_id: str):
    ctx, err = _dashboard_ctx(guild_id, "premium", "Sistema Premium", "gem")
    if err:
        return err
    assert ctx is not None
    bot = _get_bot()

    is_premium = ctx["premium_info"].get("status", False)

    if not is_premium:
        return render_template("dashboard/premium.html", settings={}, is_locked=True, **ctx)

    if request.method == "POST":
        if not _check_csrf():
            flash("Sessão expirada.", "error")
            return redirect(f"/dashboard/{guild_id}/premium")

        role_ids = request.form.getlist("role_booster_id[]")
        role_mults = request.form.getlist("role_booster_mult[]")
        channel_ids = request.form.getlist("channel_booster_id[]")
        channel_mults = request.form.getlist("channel_booster_mult[]")

        try:
            payload = {
                "guild_id": guild_id,
                "xp_multiplier": _num(request.form.get("xp_multiplier"), 1.0, 0.1, 10, "Multiplicador global", float),
                "voice_enabled": request.form.get("voice_enabled") == "on",
                "voice_multiplier": _num(request.form.get("voice_multiplier"), 1.0, 0.1, 100, "XP de voz", float),
                "voice_min_users": str(_num(request.form.get("voice_min_users"), 2, 1, 99, "Mínimo de usuários")),
                "role_boosters": [
                    {"role_id": rid, "multiplier": _num(mult, 1.0, 0.1, 10, "Booster de cargo", float)}
                    for rid, mult in zip(role_ids, role_mults) if rid.isdigit() and mult
                ],
                "channel_boosters": [
                    {"channel_id": cid, "multiplier": _num(mult, 1.0, 0.1, 10, "Booster de canal", float)}
                    for cid, mult in zip(channel_ids, channel_mults) if cid.isdigit() and mult
                ],
            }
            bot.supabase.table("guild_settings").upsert(payload, on_conflict="guild_id").execute()
            flash("Configurações Premium salvas!", "success")
        except Exception as e:
            logger.exception("[Dashboard/premium] erro guild=%s: %s", guild_id, e)
            _flash_erro(e)

        from shared.cache import guild_cache
        guild_cache.invalidate(f"settings:{guild_id}")
        return redirect(f"/dashboard/{guild_id}/premium")

    settings = _get_settings_cached(guild_id)
    guild_obj = bot.get_guild(int(guild_id))
    roles = [{"id": str(r.id), "name": r.name} for r in guild_obj.roles if not r.is_default() and not r.managed] if guild_obj else []
    channels = [{"id": str(c.id), "name": c.name} for c in guild_obj.text_channels] if guild_obj else []

    return render_template("dashboard/premium.html", settings=settings, roles=roles, channels=channels, is_locked=False, **ctx)


# ============================================================
# Dashboard — Configurações (Logs e Blacklists)
# ============================================================
# (título, ícone, [(chave, rótulo)])
LOGS_SITE = [
    ("Moderação", "shield", [
        ("mod", "Punições dadas pelo Poin e expulsões"), ("timeout", "Castigos (timeout)"),
        ("mem_ban", "Banimentos"), ("mem_unban", "Desbanimentos")]),
    ("Mensagens", "pencil", [
        ("msg_delete", "Mensagens apagadas"), ("msg_edit", "Mensagens editadas"), ("msg_bulk", "Limpezas em massa"), ("msg_poll", "Votos em enquetes")]),
    ("Membros", "user-plus", [
        ("mem_join", "Entradas"), ("mem_leave", "Saídas"), ("mem_nick", "Apelidos"),
        ("mem_role_add", "Cargo dado a membro"), ("mem_role_remove", "Cargo tirado de membro"), ("mem_boost", "Boosts e nomes")]),
    ("Cargos", "tag", [
        ("srv_role_create", "Cargo criado"), ("srv_role_delete", "Cargo excluído"), ("srv_role_update", "Cargo atualizado")]),
    ("Canais", "hash", [
        ("srv_channel_create", "Canal criado"), ("srv_channel_delete", "Canal excluído"), ("srv_channel_update", "Canal atualizado")]),
    ("Emojis, figurinhas e sons", "smile", [
        ("srv_emoji_create", "Criação"), ("srv_emoji_delete", "Exclusão"), ("srv_emoji_update", "Atualização")]),
    ("Servidor", "server", [
        ("srv_thread", "Tópicos"), ("srv_invite", "Convites"), ("srv_event", "Eventos"),
        ("srv_guild", "Servidor, webhooks e aplicativos")]),
    ("Voz", "mic", [
        ("voice_join", "Entrada em call"), ("voice_leave", "Saída de call"), ("voice_move", "Mudança de call")]),
    ("Níveis", "bar-chart-2", [("leveling", "Subidas de nível")]),
]


def _logs_atuais(settings: dict) -> dict[str, str]:
    """Canal em uso por tipo de log; o tipo sem canal próprio herda o do grupo, como em logs.py."""
    logs = settings.get("log_channels") or {}
    return {chave: str(next((logs[c] for c in (chave, *LOG_HERDA.get(chave, ())) if logs.get(c)), ""))
            for _, _, tipos in LOGS_SITE for chave, _ in tipos}


@web_bp.route("/dashboard/<guild_id>/settings", methods=["GET", "POST"])
def dashboard_settings(guild_id: str):
    ctx, err = _dashboard_ctx(guild_id, "settings", "Configurações", "settings-2")
    if err:
        return err
    assert ctx is not None
    bot = _get_bot()

    if request.method == "POST":
        if not _check_csrf():
            flash("Sessão expirada.", "error")
            return redirect(f"/dashboard/{guild_id}/settings")

        form_type = request.form.get("form_type")
        try:
            if form_type == "staff":
                raw = (request.form.get("poinmod_role_id") or "").strip()
                poinmod_role_id = int(raw) if raw.isdigit() else None
                _exigir_admin(guild_id)
                if poinmod_role_id and not bot.get_guild(int(guild_id)).get_role(poinmod_role_id):
                    raise ErroFormulario("Cargo não encontrado neste servidor.")
                bot.supabase.table("guild_settings").upsert({
                    "guild_id": guild_id,
                    "poinmod_role_id": poinmod_role_id,
                }, on_conflict="guild_id").execute()
                flash("Cargo de PoinMod configurado!", "success")

            elif form_type == "logs":
                atuais = _logs_atuais(_get_settings_cached(guild_id))
                log_channels = {k: request.form.get(f"log_{k}") or None for k in atuais}
                for chave, canal in log_channels.items():
                    if canal and canal != atuais[chave]:
                        _exigir_canal(guild_id, canal)
                guild = bot.get_guild(int(guild_id))
                ignorados = {
                    "ignore_channels": [i for i in request.form.getlist("ignore_channels")
                                        if i.isdigit() and guild and guild.get_channel(int(i))],
                    "ignore_roles": [i for i in request.form.getlist("ignore_roles")
                                     if i.isdigit() and guild and guild.get_role(int(i))],
                }
                bot.supabase.table("guild_settings").upsert(
                    {"guild_id": guild_id, "log_channels": {**log_channels, **ignorados}}).execute()
                flash("Logs configurados!", "success")
                publicos = sorted({c.name for i in log_channels.values()
                                   if i and guild and (c := guild.get_channel(int(i))) and canal_publico(c)})
                if publicos:
                    flash("Atenção: todo mundo vê " + ", ".join(f"#{n}" for n in publicos)
                          + ", inclusive mensagens apagadas. Deixe os logs só para a equipe.", "error")

        except Exception as e:
            logger.exception(
                "[Dashboard/settings] erro guild=%s form=%s: %s",
                guild_id, form_type, e,
            )
            _flash_erro(e)

        from shared.cache import guild_cache
        guild_cache.invalidate(f"settings:{guild_id}")
        return redirect(f"/dashboard/{guild_id}/settings")

    settings = _get_settings_cached(guild_id)
    guild_obj = bot.get_guild(int(guild_id))
    text_channels = list(guild_obj.text_channels) if guild_obj else []
    roles = [{"id": str(r.id), "name": r.name} for r in guild_obj.roles if not r.is_default()] if guild_obj else []

    cfg = settings.get("log_channels") or {}
    canais = [*guild_obj.text_channels, *guild_obj.voice_channels, *guild_obj.categories] if guild_obj else []
    return render_template("dashboard/settings.html", settings=settings, text_channels=text_channels, roles=roles,
                           canais_ignoraveis=[{"id": str(c.id), "name": c.name} for c in canais],
                           ignore_channels=[str(i) for i in cfg.get("ignore_channels") or []],
                           ignore_roles=[str(i) for i in cfg.get("ignore_roles") or []],
                           logs_site=LOGS_SITE,
                           logs=_logs_atuais(settings), **ctx)


# ============================================================
# Dashboard — AutoMod
# ============================================================
_FILTROS = {
    "link": "Links", "invite": "Convites", "caps": "Maiúsculas", "emoji": "Emojis", "newlines": "Quebras de linha",
    "mentions": "Menções", "repeat": "Repetição", "zalgo": "Zalgo", "phishing": "Phishing", "spam": "Spam",
    "words": "Palavras proibidas",
}


@web_bp.route("/dashboard/<guild_id>/automod", methods=["GET", "POST"])
def dashboard_automod(guild_id: str):
    ctx, err = _dashboard_ctx(guild_id, "automod", "AutoMod & Proteção", "shield-alert")
    if err:
        return err
    assert ctx is not None
    bot = _get_bot()

    if request.method == "POST":
        if not _check_csrf():
            flash("Sessão expirada.", "error")
            return redirect(f"/dashboard/{guild_id}/automod")

        try:
            def get_actions(mod_id):
                actions = []
                if request.form.get(f"mod_{mod_id}_action_delete"): actions.append("delete")
                if request.form.get(f"mod_{mod_id}_action_warn"): actions.append("warn")
                if request.form.get(f"mod_{mod_id}_action_timeout"): actions.append("timeout")
                if request.form.get(f"mod_{mod_id}_action_kick"): actions.append("kick")
                if request.form.get(f"mod_{mod_id}_action_ban"): actions.append("ban")
                return actions

            modules = {}
            for m in _FILTROS:
                mod_data = {
                    "enabled": request.form.get(f"mod_{m}_enabled") == "on",
                    "actions": get_actions(m),
                    "ignore_roles": request.form.getlist(f"mod_{m}_ignore_roles"),
                    "ignore_channels": request.form.getlist(f"mod_{m}_ignore_channels"),
                    "timeout_duration": _num(request.form.get(f"mod_{m}_timeout_duration"), 10, 1, 40320, "Duração do castigo (minutos)"),
                }

                if m in ["link", "invite"]:
                    mod_data["whitelist"] = request.form.get(f"mod_{m}_whitelist", "")
                if m in ["caps", "emoji", "newlines", "mentions"]:
                    mod_data["limit"] = _num(request.form.get(f"mod_{m}_limit"), 5, 1, 4000, "Limite do filtro")
                if m == "spam":
                    mod_data["threshold"] = _num(request.form.get("mod_spam_threshold"), 5, 2, 100, "Mensagens para spam")
                    mod_data["timeframe"] = _num(request.form.get("mod_spam_timeframe"), 3, 1, 60, "Intervalo de spam (segundos)")
                if m == "words":
                    mod_data["banned"] = [w.strip().lower() for w in request.form.get("mod_words_banned", "").split(",") if w.strip()]
                    mod_data["regex"] = request.form.get("mod_words_regex", "").strip()
                    if mod_data["regex"] and _compiled(mod_data["regex"]) is None:
                        raise ErroFormulario("A regex das palavras proibidas é inválida ou longa demais.")

                modules[m] = mod_data

            escalation_rules = []
            if request.form.get("escalation_enabled") == "on":
                warns_list = request.form.getlist("esc_warns[]")
                time_list = request.form.getlist("esc_time[]")
                time_unit_list = request.form.getlist("esc_time_unit[]")
                action_list = request.form.getlist("esc_action[]")
                dur_list = request.form.getlist("esc_duration[]")
                dur_unit_list = request.form.getlist("esc_duration_unit[]")

                for i in range(len(warns_list)):
                    escalation_rules.append({
                        "warns": _num(warns_list[i], 3, 1, 100, "Advertências da regra"),
                        "time": _num(time_list[i], 24, 1, 10000, "Prazo da regra"),
                        "time_unit": time_unit_list[i],
                        "action": action_list[i],
                        "duration": _num(dur_list[i] if i < len(dur_list) else "", 10, 1, 40320, "Duração da regra"),
                        "duration_unit": dur_unit_list[i] if i < len(dur_unit_list) else "minutes",
                    })

            automod_data = {
                "enabled": request.form.get("automod_enabled") == "on",
                "alert_channel_id": request.form.get("alert_channel_id") or None,
                "log_channel_id": request.form.get("log_channel_id") or None,
                "global_ignore_roles": request.form.getlist("global_ignore_roles"),
                "global_ignore_channels": request.form.getlist("global_ignore_channels"),
                "escalation_enabled": request.form.get("escalation_enabled") == "on",
                "escalation_rules": escalation_rules,
                "modules": modules
            }

            erros, riscos = riscos_automod(automod_data, _FILTROS)
            if erros:
                raise ErroFormulario(" ".join(erros))
            if riscos and request.form.get("confirmar_riscos") != "1":
                raise ErroFormulario("Nada foi salvo. Confirme os riscos: " + " ".join(riscos))

            bot.supabase.table("guild_settings").upsert({
                "guild_id": guild_id,
                "automod_config": automod_data,
            }, on_conflict="guild_id").execute()
            flash("Configurações do AutoMod salvas!", "success")
            sem_acao = [_FILTROS[m] for m, d in modules.items() if d["enabled"] and not d["actions"]]
            if automod_data["enabled"] and sem_acao:
                flash("Sem nenhuma ação marcada, estes filtros não fazem nada: " + ", ".join(sem_acao) + ".", "error")
        except Exception as e:
            logger.exception(
                "[Dashboard/automod] erro guild=%s: %s", guild_id, e,
            )
            _flash_erro(e)

        from shared.cache import guild_cache
        guild_cache.invalidate(f"settings:{guild_id}")
        return redirect(f"/dashboard/{guild_id}/automod")

    settings = _get_settings_cached(guild_id)
    guild_obj = bot.get_guild(int(guild_id))
    text_channels = list(guild_obj.text_channels) if guild_obj else []
    roles = [{"id": str(r.id), "name": r.name} for r in guild_obj.roles if not r.is_default()] if guild_obj else []

    return render_template(
        "dashboard/automod.html",
        settings=settings,
        text_channels=text_channels,
        roles=roles,
        **ctx,
    )


# ============================================================
# Dashboard — Moderação
# ============================================================
def _eh_dono(guild_id: str) -> bool:
    guild = _get_bot().get_guild(int(guild_id))
    return bool(guild) and int((session.get("discord_user") or {}).get("id") or 0) == guild.owner_id


def _salvar_protecao(guild_id: str, form) -> list[str]:
    """Denúncias (administrador) e anti-nuke (só o dono). Devolve avisos para a tela."""
    bot, secao = _get_bot(), form.get("acao")
    if secao == "antinuke":
        if not _eh_dono(guild_id):
            raise ErroFormulario("Só o dono do servidor pode mudar o anti-nuke.")
    else:
        _exigir_admin(guild_id)

    res = bot.supabase.table("guild_settings").select("protecao").eq("guild_id", guild_id).execute()
    protecao = dict((res.data[0].get("protecao") if res.data else None) or {})
    canal, ligado, avisos = (form.get("canal") or "").strip(), form.get("on") == "1", []
    if ligado:
        _exigir_canal(guild_id, canal)

    if secao == "denuncias":
        emoji = (form.get("emoji") or "🚩").strip()
        if ligado:
            if not emoji_valido(emoji):
                raise ErroFormulario("Use um único emoji, como 🚩 ou 🚨.")
            if emoji.replace("\ufe0f", "") in EMOJIS_COMUNS:
                raise ErroFormulario(f"{emoji} é usado no dia a dia: cada reação viraria denúncia. Escolha outro.")
            guild = bot.get_guild(int(guild_id))
            if canal_publico(guild.get_channel(int(canal))):
                avisos.append("Todo mundo vê esse canal. Deixe as denúncias só para a equipe.")
        protecao["denuncias"] = {"canal": canal, "emoji": emoji} if ligado else {}
    else:
        atual = dict(protecao.get("antinuke") or {})  # mantém confiáveis e quem está em quarentena
        limite = _num(form.get("limite"), 5, 2, 30, "Limite")
        protecao["antinuke"] = {**atual, "on": ligado, "canal": canal or atual.get("canal"), "limite": limite}

    bot.supabase.table("guild_settings").upsert(
        {"guild_id": guild_id, "protecao": protecao}, on_conflict="guild_id",
    ).execute()
    return avisos


@web_bp.route("/dashboard/<guild_id>/moderation", methods=["GET", "POST"])
def dashboard_moderation(guild_id: str):
    ctx, err = _dashboard_ctx(guild_id, "moderation", "Moderação", "gavel")
    if err:
        return err
    assert ctx is not None
    bot = _get_bot()

    if request.method == "POST":
        if not _check_csrf():
            flash("Sessão expirada.", "error")
            return redirect(f"/dashboard/{guild_id}/moderation")
        if request.form.get("acao") == "denuncias":
            try:
                for aviso in _salvar_protecao(guild_id, request.form):
                    flash(aviso, "warning")
                flash("Proteção salva!", "success")
            except Exception as e:
                logger.exception("[Dashboard/protecao] erro guild=%s: %s", guild_id, e)
                _flash_erro(e)
            guild_cache.invalidate(f"settings:{guild_id}")
            return redirect(f"/dashboard/{guild_id}/moderation")
        return redirect(f"/dashboard/{guild_id}/moderation")

    infractions = bot.supabase.table("user_infractions").select("*") \
        .eq("guild_id", guild_id).order("created_at", desc=True).limit(50).execute().data or []

    guild_obj = bot.get_guild(int(guild_id))
    user_cache = {}
    for inf in infractions:
        for k in ("user_id", "moderator_id"):
            uid = str(inf.get(k, "") or "")
            if uid and uid not in user_cache:
                try:
                    u = bot.get_user(int(uid))
                    user_cache[uid] = u.name if u else f"User {uid}"
                except Exception:
                    user_cache[uid] = f"User {uid}"

    settings = _get_settings_cached(guild_id)

    canais = [{"id": str(c.id), "name": c.name} for c in guild_obj.text_channels] if guild_obj else []
    protecao = settings.get("protecao") or {}
    return render_template(
        "dashboard/moderation.html", infractions=infractions, user_cache=user_cache,
        canais=canais, denuncias=protecao.get("denuncias") or {}, **ctx,
    )


def _csv_punicoes(linhas: list[dict], nome) -> str:
    """CSV que o Excel em português abre direto. `nome` traduz ID em nome de usuário."""
    def seguro(v):  # motivo é texto de usuário: sem isto, "=..." vira fórmula na planilha
        v = "" if v is None else str(v)
        return "'" + v if v[:1] in ("=", "+", "-", "@", "\t", "\r") else v

    saida = io.StringIO()
    w = csv.writer(saida, delimiter=";")
    w.writerow(["Caso", "Data (UTC)", "Tipo", "Membro", "ID do membro", "Moderador", "ID do moderador", "Motivo"])
    for i in linhas:
        uid, mod = i.get("user_id"), i.get("moderator_id")
        w.writerow([seguro(v) for v in (
            i.get("numero"), str(i.get("created_at") or "")[:19].replace("T", " "), i.get("type"),
            nome(uid), uid, nome(mod), mod, i.get("reason"))])
    return "\ufeff" + saida.getvalue()


@web_bp.route("/dashboard/<guild_id>/moderation/punicoes.csv")
def baixar_punicoes(guild_id: str):
    ctx, err = _dashboard_ctx(guild_id, "moderation", "Moderação", "gavel")
    if err:
        return err
    bot = _get_bot()
    linhas: list[dict] = []
    while True:  # o Supabase devolve no máximo 1000 por consulta
        lote = bot.supabase.table("user_infractions").select("*").eq("guild_id", guild_id) \
            .order("created_at", desc=True).range(len(linhas), len(linhas) + 999).execute().data or []
        linhas += lote
        if len(lote) < 1000:
            break

    def nome(uid):
        u = bot.get_user(int(uid)) if str(uid or "").isdigit() else None
        return u.name if u else ""

    return Response(_csv_punicoes(linhas, nome), mimetype="text/csv; charset=utf-8", headers={
        "Content-Disposition": f'attachment; filename="punicoes-{int(guild_id)}.csv"', "Cache-Control": "no-store"})


@web_bp.route("/dashboard/<guild_id>/antinuke", methods=["GET", "POST"])
def dashboard_antinuke(guild_id: str):
    ctx, err = _dashboard_ctx(guild_id, "antinuke", "Anti-Nuke", "siren")
    if err:
        return err
    assert ctx is not None

    if request.method == "POST":
        if not _check_csrf():
            flash("Sessão expirada.", "error")
        else:
            try:
                _salvar_protecao(guild_id, request.form)  # acao=antinuke; só o dono
                flash("Anti-nuke salvo!", "success")
            except Exception as e:
                logger.exception("[Dashboard/antinuke] erro guild=%s: %s", guild_id, e)
                _flash_erro(e)
            guild_cache.invalidate(f"settings:{guild_id}")
        return redirect(f"/dashboard/{guild_id}/antinuke")

    guild_obj = _get_bot().get_guild(int(guild_id))
    canais = [{"id": str(c.id), "name": c.name} for c in guild_obj.text_channels] if guild_obj else []
    protecao = _get_settings_cached(guild_id).get("protecao") or {}
    return render_template("dashboard/antinuke.html", canais=canais, antinuke=protecao.get("antinuke") or {},
                           eh_dono=_eh_dono(guild_id), **ctx)


# ============================================================
# Dashboard — Travas de comandos (canal + cargo)
# ============================================================
def _travas_nomes_comandos(bot) -> list[str]:
    from shared.travas import RESERVED_COMMANDS
    nomes = {"diversao"}
    try:
        for cmd in bot.tree.walk_commands():
            if not {cmd.qualified_name, cmd.qualified_name.split()[0]} & RESERVED_COMMANDS:
                nomes.add(cmd.qualified_name)
    except Exception:
        pass
    return sorted(nomes)


@web_bp.route("/dashboard/<guild_id>/travas", methods=["GET", "POST"])
def dashboard_travas(guild_id: str):
    import json
    from shared.travas import normalizar_cmds, SOMENTE, canais_somente, regras_cargos, MODOS
    ctx, err = _dashboard_ctx(guild_id, "travas", "Travas", "lock")
    if err:
        return err
    assert ctx is not None
    bot = _get_bot()
    guild_obj = bot.get_guild(int(guild_id))

    if request.method == "POST":
        if not _check_csrf():
            flash("Sessão expirada.", "error")
            return redirect(f"/dashboard/{guild_id}/travas")
        try:
            dados = json.loads(request.form.get("travas_json") or "{}")
            canais_ok = {str(c.id) for c in guild_obj.channels} if guild_obj else set()
            cargos_ok = {str(r.id) for r in guild_obj.roles if not r.managed} if guild_obj else set()
            blocked, wl, regras = {}, {}, {}

            # Mesmas regras do /travas: quem não é admin só mexe em cargos abaixo
            # do seu (e sem Administrador) e não muda o bypass dos admins.
            uid = int((session.get("discord_user") or {}).get("id") or 0)
            membro = guild_obj.get_member(uid) if guild_obj else None
            eh_admin = bool(membro and (membro.guild_permissions.administrator or membro.id == guild_obj.owner_id))
            antes = _get_settings_cached(guild_id)
            regras_antes = regras_cargos(antes)

            def _protegido(rid: str) -> bool:
                if eh_admin:
                    return False
                role = guild_obj.get_role(int(rid)) if guild_obj and rid.isdigit() else None
                if role is None or role.is_default():
                    return False
                return membro is None or role.permissions.administrator or role >= membro.top_role

            for item in (dados.get("canais") or [])[:200]:
                cid, modo = str(item.get("id") or ""), item.get("mode")
                if cid not in canais_ok or modo not in MODOS:
                    continue
                cmds, _ = normalizar_cmds(item.get("commands") or [], permitir_asterisco=modo == "blacklist")
                if modo == "whitelist":
                    wl[cid] = cmds
                elif cmds:
                    blocked[cid] = cmds
            if somente := canais_somente(antes):  # definido pelo /config travas; o formulário não mexe
                blocked[SOMENTE] = somente
            for item in (dados.get("cargos") or [])[:200]:
                rid, modo = str(item.get("id") or ""), item.get("mode")
                if rid not in cargos_ok or modo not in MODOS or _protegido(rid):
                    continue
                cmds, _ = normalizar_cmds(item.get("commands") or [], permitir_asterisco=modo == "blacklist")
                if cmds or modo == "whitelist":
                    regras[rid] = {"mode": modo, "commands": cmds}
            for rid, regra in regras_antes.items():
                if _protegido(rid):
                    regras[rid] = regra
            ignore_admins = bool(dados.get("ignore_admins", True)) if eh_admin \
                else antes.get("cmd_block_ignore_admins", True) is not False
            bot.supabase.table("guild_settings").upsert({
                "guild_id": guild_id,
                "blocked_commands": blocked,
                "whitelisted_channels": wl,
                "role_command_rules": regras,
                "cmd_block_ignore_admins": ignore_admins,
            }, on_conflict="guild_id").execute()
            flash("Travas salvas.", "success")
            enviados = {str(i.get("id") or ""): {"mode": i.get("mode"), "commands": sorted(i.get("commands") or [])}
                         for i in (dados.get("cargos") or [])}
            mexeu = any(
                _protegido(rid) and enviados.get(rid) != (
                    {"mode": regras_antes[rid]["mode"], "commands": sorted(regras_antes[rid]["commands"])}
                    if rid in regras_antes else None)
                for rid in set(enviados) | set(regras_antes)
            ) or (not eh_admin and bool(dados.get("ignore_admins", True)) != ignore_admins)
            if mexeu:
                flash("Cargos iguais ou acima do seu (ou com Administrador) e o bypass dos admins "
                      "só podem ser alterados por administradores.", "error")
        except Exception as e:
            logger.exception("[Dashboard/travas] guild=%s: %s", guild_id, e)
            flash("Não foi possível salvar as travas.", "error")
        guild_cache.invalidate(f"settings:{guild_id}")
        return redirect(f"/dashboard/{guild_id}/travas")

    settings = _get_settings_cached(guild_id)
    tipos = (discord.TextChannel, discord.VoiceChannel, discord.StageChannel, discord.ForumChannel)
    canais = [{"id": str(c.id), "name": c.name} for c in guild_obj.channels if isinstance(c, tipos)] if guild_obj else []
    cargos = []
    if guild_obj:
        for r in reversed(guild_obj.roles):
            if r.managed:
                continue
            cargos.append({"id": str(r.id), "name": "@everyone" if r.is_default() else r.name})
    atual = {
        "canais": [{"id": k, "mode": "blacklist", "commands": v} for k, v in (settings.get("blocked_commands") or {}).items() if k != SOMENTE]
                + [{"id": k, "mode": "whitelist", "commands": v} for k, v in (settings.get("whitelisted_channels") or {}).items()],
        "cargos": [{"id": k, **v} for k, v in regras_cargos(settings).items()],
        "ignore_admins": settings.get("cmd_block_ignore_admins", True) is not False,
    }
    return render_template(
        "dashboard/travas.html", atual=atual, canais=canais, cargos=cargos,
        comandos=_travas_nomes_comandos(bot), settings=settings, **ctx,
    )


# ============================================================
# Dashboard — Tribunal
# ============================================================
@web_bp.route("/dashboard/<guild_id>/tribunal", methods=["GET", "POST"])
def dashboard_tribunal(guild_id: str):
    from cogs.moderation.tribunal import config_tribunal, ACOES
    ctx, err = _dashboard_ctx(guild_id, "tribunal", "Tribunal", "scale")
    if err:
        return err
    assert ctx is not None
    bot = _get_bot()

    if request.method == "POST":
        if not _check_csrf():
            flash("Sessão expirada.", "error")
            return redirect(f"/dashboard/{guild_id}/tribunal")
        try:
            motivos = []
            labels = request.form.getlist("r_label[]")
            acoes = request.form.getlist("r_action[]")
            duracoes = request.form.getlist("r_duration[]")
            votos = request.form.getlist("r_votes[]")
            ids_usados = set()
            for i, label in enumerate(labels):
                label = label.strip()[:80]
                if not label:
                    continue
                acao = acoes[i] if i < len(acoes) and acoes[i] in ACOES else "warn"
                rid = re.sub(r"[^a-z0-9]+", "-", label.lower()).strip("-")[:40] or f"motivo-{i}"
                while rid in ids_usados:
                    rid += "-2"
                ids_usados.add(rid)
                if acao in ("ban", "kick") and _num(votos[i], 2, 1, 25, f"Votos de “{label}”") < 2:
                    raise ErroFormulario(f"“{label}” expulsa ou bane: exija pelo menos 2 votos.")
                motivos.append({
                    "id": rid, "label": label, "action": acao,
                    "duration": _num(duracoes[i], 60, 1, 40320, f"Duração de “{label}” (minutos)") if acao == "timeout" else 0,
                    "votes": _num(votos[i], 2, 1, 25, f"Votos de “{label}”"),
                })
            cfg = {
                "enabled": request.form.get("enabled") == "on",
                "forum_channel_id": request.form.get("forum_channel_id") or None,
                "staff_role_ids": request.form.getlist("staff_role_ids"),
                "superior_role_ids": request.form.getlist("superior_role_ids"),
                "vote_hours": _num(request.form.get("vote_hours"), 24, 1, 336, "Prazo da votação (horas)"),
                "reasons": motivos[:25],
            }
            if cfg["enabled"] and not cfg["forum_channel_id"]:
                raise ErroFormulario("Escolha o fórum dos casos antes de ligar o tribunal.")
            bot.supabase.table("guild_settings").upsert(
                {"guild_id": guild_id, "tribunal_config": cfg}, on_conflict="guild_id",
            ).execute()
            flash("Tribunal salvo.", "success")
        except Exception as e:
            logger.exception("[Dashboard/tribunal] guild=%s: %s", guild_id, e)
            _flash_erro(e)
        from shared.cache import guild_cache
        guild_cache.invalidate(f"settings:{guild_id}")
        return redirect(f"/dashboard/{guild_id}/tribunal")

    cfg = config_tribunal(_get_settings_cached(guild_id))
    guild_obj = bot.get_guild(int(guild_id))
    forums = list(guild_obj.forums) if guild_obj else []
    roles = [{"id": str(r.id), "name": r.name} for r in guild_obj.roles if not r.is_default() and not r.managed] if guild_obj else []

    casos = []
    try:
        casos = bot.supabase.table("tribunal_cases").select("*") \
            .eq("guild_id", guild_id).order("created_at", desc=True).limit(30).execute().data or []
    except Exception as e:
        logger.warning("[Dashboard/tribunal] casos: %s", e)

    nomes = {}
    for c in casos:
        for k in ("target_id", "reporter_id"):
            uid = str(c.get(k) or "")
            if uid and uid not in nomes:
                u = bot.get_user(int(uid)) if uid.isdigit() else None
                nomes[uid] = u.name if u else uid

    return render_template(
        "dashboard/tribunal.html", cfg=cfg, forums=forums, roles=roles,
        casos=casos, nomes=nomes, acoes=ACOES, **ctx,
    )


# ============================================================
# API de insights (Overview)
# ============================================================
@web_bp.route("/api/guilds/<guild_id>/insights", methods=["GET"])
def api_guild_insights(guild_id: str):
    bot = _get_bot()
    if not bot:
        return jsonify({"error": "bot_offline"}), 503
    if not session.get("discord_user"):
        return jsonify({"error": "unauthorized"}), 401
    if not require_guild_access(guild_id):
        return jsonify({"error": "forbidden"}), 403

    try:
        guild = bot.get_guild(int(guild_id))
        total_members = guild.member_count if guild else 0
        online_members = sum(1 for m in guild.members if m.status != discord.Status.offline) if guild else 0

        sb = bot.supabase

        def _contar(tipo: str) -> int:  # o banco conta; nenhuma linha precisa vir
            return sb.table("user_infractions").select("id", count="exact") \
                .eq("guild_id", guild_id).eq("type", tipo).limit(1).execute().count or 0

        hoje = datetime.now(timezone.utc).date()
        periodo = request.args.get("dias", "")
        periodo = int(periodo) if periodo in ("1", "7", "14", "30") else 7
        dias = [(hoje - timedelta(days=i)) for i in range(periodo - 1, -1, -1)]
        chart_labels = [d.strftime("%d/%m") for d in dias]

        # consultas independentes vão juntas: o gráfico não espera uma de cada vez
        with ThreadPoolExecutor(max_workers=6) as pool:
            f_total = pool.submit(lambda: sb.rpc("econ_total", {"p_guild_id": guild_id}).execute())
            f_top = pool.submit(lambda: sb.table("user_economy").select("user_id, balance")
                                .eq("guild_id", guild_id).order("balance", desc=True).limit(5).execute())
            f_mod = [pool.submit(_contar, t) for t in ("BAN", "KICK", "WARN")]
            f_an = pool.submit(lambda: sb.table("guild_analytics").select("*")
                               .eq("guild_id", guild_id).order("date", desc=True).limit(periodo).execute())

        total_coins, top_coins = 0, []
        try:
            total_coins = int(f_total.result().data or 0)
            top_coins = f_top.result().data or []
        except Exception as e:
            logger.exception("[Insights] Erro economia: %s", e)

        total_bans = total_kicks = total_warns = 0
        try:
            total_bans, total_kicks, total_warns = (f.result() for f in f_mod)
        except Exception as e:
            logger.exception("[Insights] Erro moderação: %s", e)

        analytics_by_date: dict[str, dict] = {}
        try:
            for row in (f_an.result().data or []):
                analytics_by_date[str(row.get("date", ""))[:10]] = row
        except Exception as e:
            logger.exception("[Insights] Erro analytics: %s", e)

        chart_messages = []
        chart_coins = []
        for d in dias:
            row = analytics_by_date.get(d.isoformat(), {})
            chart_messages.append(int(row.get("messages_count", 0) or 0))
            chart_coins.append(int(row.get("coins_earned", 0) or 0))

        return jsonify({
            "members": {"total": total_members, "online": online_members},
            "economy": {"total_coins": total_coins, "top_coins": top_coins},
            "moderation": {"bans": total_bans, "kicks": total_kicks, "warns": total_warns},
            "charts": {"labels": chart_labels, "messages": chart_messages, "coins": chart_coins},
        }), 200

    except Exception as e:
        logger.exception("[api/insights] erro crítico: %s", e)
        return jsonify({"error": "internal_error"}), 500
