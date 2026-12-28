"""Editor do card de rank (/meu-perfil).

Importado no fim de bot/web.py (usa o mesmo blueprint e os helpers de lá).
"""
from __future__ import annotations

import logging
import os
from datetime import datetime
from typing import Any
from flask import flash, url_for
from flask import redirect, render_template, request, session

from bot.web import (
    _ALLOWED_ANIMS,
    _ALLOWED_DECOS,
    _ALLOWED_FONTS,
    _CURSOR_DIR,
    _apagar_cursor,
    _check_csrf,
    _get_bot,
    _run_async,
    _validar_form_perfil,
    web_bp,
)

from bot import web_perfil_extra as extra
from shared.supabase_client import pode_personalizar
from utils.artes import bloqueio, packs_publicados

logger = logging.getLogger(__name__)


# ============================================================
# Meu Perfil (editor do card de rank)
# ============================================================
@web_bp.route("/meu-perfil", methods=["GET", "POST"])
def meu_perfil():
    if not session.get("discord_user"):
        return redirect("/auth/discord")

    user_id = session["discord_user"]["id"]
    guild_id = request.args.get("guild_id", "global")
    user = session["discord_user"]

    bot = _get_bot()
    if not bot:
        return "Bot offline.", 500

    guild_data = {"id": "global", "name": "Global", "icon_url": None}
    premium_info = {}
    is_guild_premium = False

    is_user_premium = False
    try:
        res_badge = bot.supabase.table("user_badges").select("badge_name").eq("user_id", str(user_id)).eq("badge_name", "Premium").execute()
        is_user_premium = bool(res_badge.data)
    except Exception:
        pass

    can_edit_profile = False
    motivo = "sem_premium"  # por que a edição está fechada

    if guild_id != "global":
        try:
            guild_obj = bot.get_guild(int(guild_id))
            if guild_obj:
                guild_data = {
                    "id": str(guild_obj.id),
                    "name": guild_obj.name,
                    "icon_url": guild_obj.icon.url if guild_obj.icon else None,
                }
                info = _run_async(bot.db.get_premium_info(guild_id)) or {}
                if info:
                    is_guild_premium = bool(_run_async(bot.db.is_premium(guild_id)))
                    info["status"] = is_guild_premium
                    premium_info = info

                    if pode_personalizar(info, user_id, guild_obj.owner_id):
                        can_edit_profile = True
                    elif is_guild_premium:
                        motivo = "outro_comprador"
        except Exception as e:
            logger.exception("[meu-perfil] Erro ao buscar guild: %s", e)
            motivo = "falha"
    else:
        can_edit_profile = is_user_premium
        is_guild_premium = True

    if bloqueio(bot.supabase, user_id):
        if request.method == "POST":
            flash("Seu perfil está bloqueado para edição por uso indevido.", "error")
            return redirect(url_for("web.meu_perfil", guild_id=guild_id))
        can_edit_profile = False
        motivo = "bloqueado"
        flash("Seu perfil está bloqueado para edição por uso indevido.", "error")

    erros: dict[str, str] = {}
    rascunho: dict[str, Any] = {}

    if request.method == "POST":
        if not _check_csrf():
            flash("Sessão expirada.", "error")
            return redirect(url_for("web.meu_perfil", guild_id=guild_id))

        if not can_edit_profile:
            flash("Apenas quem comprou o Premium para este servidor pode customizar o perfil.", "error")
            return redirect(url_for("web.meu_perfil", guild_id=guild_id))

        # Perfil salvo: base para não revalidar o que não mudou (fundo, cursor)
        try:
            _salvo_res = bot.supabase.table("user_profiles") \
                .select("background_url, profile_cursor") \
                .eq("user_id", str(user_id)).eq("guild_id", str(guild_id)).execute()
            perfil_salvo = _salvo_res.data[0] if _salvo_res.data else {}
        except Exception as e:  # sem o perfil salvo, o cursor atual seria apagado
            logger.exception("[meu-perfil] perfil salvo: %s", e)
            flash("Não foi possível salvar o perfil agora. Tente de novo em instantes.", "error")
            return redirect(url_for("web.meu_perfil", guild_id=guild_id))

        erros, rascunho = _validar_form_perfil(request.form, guild_id, perfil_salvo)

        if erros:
            flash("Alguns campos precisam de ajuste. Veja as mensagens em vermelho abaixo.", "error")
        else:
            try:
                bio = rascunho["bio"]
                color = rascunho["color"]
                bg_url = rascunho["background_url"]
                blur = rascunho["blur"]
                opacity = rascunho["opacity"]
                deco_raw = request.form.get("avatar_decoration", "none")
                deco = deco_raw if deco_raw in _ALLOWED_DECOS else None
                cursor_a_apagar = None

                # Só aceita insígnias que o usuário realmente possui
                res_own = bot.supabase.table("user_badges").select("badge_name").eq("user_id", str(user_id)).execute()
                possui = {b["badge_name"] for b in (res_own.data or [])}
                badges = [b for b in request.form.getlist("badges") if b in possui]
                badges_str = ",".join(badges) if badges else None

                payload = {
                    "guild_id": str(guild_id),
                    "user_id": str(user_id),
                    "bio": bio,
                    "color": color,
                    "background_url": bg_url,
                    "blur": blur,
                    "opacity": opacity,
                    "avatar_decoration": deco,
                    "selected_badges": badges_str,
                }

                if guild_id == "global":
                    font = request.form.get("profile_font", "Poppins")
                    payload["profile_font"] = font if font in _ALLOWED_FONTS else "Poppins"

                    anim = request.form.get("profile_animation", "none")
                    payload["profile_animation"] = anim if anim in _ALLOWED_ANIMS else "none"

                    payload["show_view_counter"] = request.form.get("show_view_counter") == "true"
                    payload["show_wallet"] = request.form.get("show_wallet") == "true"
                    payload["custom_slug"] = rascunho["custom_slug"]
                    payload["social_links"] = rascunho["social_links"]

                    if is_user_premium:
                        cursor_img = rascunho.get("_cursor_img")
                        antigo = perfil_salvo.get("profile_cursor")
                        if request.form.get("remove_cursor") == "true":
                            payload["profile_cursor"] = "default"
                            cursor_a_apagar = antigo
                        elif cursor_img is not None:
                            os.makedirs(_CURSOR_DIR, exist_ok=True)
                            filename = f"{user_id}_cursor_{int(datetime.now().timestamp())}.png"
                            cursor_img.save(_CURSOR_DIR / filename, format="PNG")
                            payload["profile_cursor"] = f"/uploads/cursors/{filename}"
                            cursor_a_apagar = antigo
                        else:
                            payload["profile_cursor"] = antigo or "default"
                    else:
                        payload["profile_cursor"] = "default"
                else:
                    font = request.form.get("font", "Segoe UI Gras 700.ttf")
                    payload["font_style"] = font if font in _ALLOWED_FONTS else "Segoe UI Gras 700.ttf"

                bot.supabase.table("user_profiles").upsert(payload, on_conflict="guild_id,user_id").execute()
                if cursor_a_apagar:
                    _apagar_cursor(cursor_a_apagar)
                flash("Perfil salvo com sucesso!", "success")
                return redirect(url_for("web.meu_perfil", guild_id=guild_id))
            except Exception as e:
                if "duplicate key" in str(e).lower():
                    flash("Essa URL personalizada já está em uso. Escolha outra.", "error")
                else:
                    logger.exception("Erro ao salvar perfil: %s", e)
                    flash("Não foi possível salvar o perfil agora. Confira os campos e tente de novo.", "error")

    perfil_res = bot.supabase.table("user_profiles").select("*") \
        .eq("user_id", str(user_id)).eq("guild_id", str(guild_id)).execute()
    perfil_data = perfil_res.data[0] if perfil_res.data else {}

    if "social_links" not in perfil_data or not isinstance(perfil_data["social_links"], dict):
        perfil_data["social_links"] = {}

    if erros:  # reexibe o que foi digitado para a pessoa só corrigir o campo
        perfil_data.update({k: v for k, v in rascunho.get("_exibir", {}).items() if v is not None})

    available_badges = []
    try:
        res_b = bot.supabase.table("user_badges").select("badge_name").eq("user_id", str(user_id)).execute()
        available_badges = [b["badge_name"] for b in res_b.data] if res_b.data else []
    except Exception:
        pass

    selected_badges = []
    if perfil_data.get("selected_badges"):
        selected_badges = [b.strip() for b in perfil_data["selected_badges"].split(",") if b.strip()]
    if erros:
        selected_badges = [b for b in request.form.getlist("badges") if b in available_badges]

    stats = {"level": 1, "exp": 0, "rank_servidor": 1, "rank_semanal": 1, "streak": 0}
    if guild_id == "global":
        try:
            res_global = bot.supabase.table("global_ranking").select("total_xp").eq("user_id", str(user_id)).execute()
            if res_global.data:
                stats["exp"] = res_global.data[0]["total_xp"]
        except Exception:
            pass
    else:
        try:
            res_lvl = bot.supabase.table("user_levels").select("*") \
                .eq("user_id", str(user_id)).eq("guild_id", str(guild_id)).execute()
            if res_lvl.data:
                row = res_lvl.data[0]
                stats["level"] = row.get("level", 1)
                stats["exp"] = row.get("exp", 0)
                stats["streak"] = row.get("streak", 0)
        except Exception:
            pass

    template = (
        "dashboard/profile_editor.html"
        if guild_id == "global"
        else "dashboard/profile_editor_server.html"
    )

    mochila = evolucao = None
    album = []
    if guild_id == "global":
        album = extra.album(bot.supabase, user_id)
    elif (guild_obj := bot.get_guild(int(guild_id))):
        mochila = extra.mochila(bot.supabase, guild_id, user_id)
        evolucao = extra.evolucao(bot.supabase, guild_obj, guild_id, user_id)

    return render_template(
        template,
        mochila=mochila,
        evolucao=evolucao,
        album=album,
        perfil=perfil_data,
        stats=stats,
        user=user,
        guild=guild_data,
        premium_info=premium_info,
        is_guild_premium=is_guild_premium,
        can_edit_profile=can_edit_profile,
        motivo=motivo,
        is_user_premium=is_user_premium,
        available_badges=available_badges,
        selected_badges=selected_badges,
        erros=erros,
        packs=packs_publicados(bot.supabase),
        active_page="profile",
        title="Meu Perfil",
        page_icon="user-cog",
    )
