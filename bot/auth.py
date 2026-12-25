"""OAuth2 do Discord — login + escolha de servidor."""
import asyncio
import logging
import os
import secrets
import time
from urllib.parse import urlencode

import aiohttp
from flask import (
    Blueprint, current_app, redirect, render_template,
    request, session,
)

from bot.rate_limit import _rate_limit
from shared.supabase_client import premium_ativo

logger = logging.getLogger(__name__)

auth_bp = Blueprint("auth", __name__, url_prefix="/auth")
DISCORD_API = "https://discord.com/api/v10"
PERM_ADMIN = 0x8
PERM_MANAGE_GUILD = 0x20


# ============================================================
# Helpers
# ============================================================
def _get_bot():
    return (
        getattr(current_app, "discord_bot", None)
        or getattr(current_app, "bot", None)
        or current_app.extensions.get("discord_bot")
    )


def _resolve_loop(bot, wait_s: float = 2.0):
    """Tenta obter o loop do bot; se ainda não existe, espera até `wait_s` segundos."""
    deadline = time.time() + wait_s
    while time.time() < deadline:
        loop = getattr(bot, "_loop", None) or getattr(bot, "loop", None)
        if loop is not None and not loop.is_closed():
            return loop
        time.sleep(0.1)
    return None


def _run_async(coro, timeout: float = 15.0):
    bot = _get_bot()
    if bot is None:
        return None

    loop = _resolve_loop(bot)
    if loop is None:
        logger.warning("[auth] _run_async: loop do bot indisponível (bot ainda iniciando?)")
        return None

    try:
        fut = asyncio.run_coroutine_threadsafe(coro, loop)
        return fut.result(timeout=timeout)
    except Exception as e:
        logger.exception("[auth] _run_async erro: %s", e)
        return None


def _oauth_url(state: str) -> str:
    client_id = os.getenv("DISCORD_CLIENT_ID", "").strip()
    redirect_uri = os.getenv("DISCORD_REDIRECT_URI", "").strip()
    if not client_id or not redirect_uri:
        return ""
    params = {
        "client_id": client_id,
        "redirect_uri": redirect_uri,
        "response_type": "code",
        "scope": "identify guilds",
        "state": state,
        "prompt": "none",  # quem já autorizou não vê a tela de novo
    }
    return f"https://discord.com/oauth2/authorize?{urlencode(params)}"


async def _exchange_code(code: str) -> dict | None:
    client_id = os.getenv("DISCORD_CLIENT_ID", "").strip()
    client_secret = os.getenv("DISCORD_CLIENT_SECRET", "").strip()
    redirect_uri = os.getenv("DISCORD_REDIRECT_URI", "").strip()

    data = {
        "client_id": client_id,
        "client_secret": client_secret,
        "grant_type": "authorization_code",
        "code": code,
        "redirect_uri": redirect_uri,
    }
    headers = {"Content-Type": "application/x-www-form-urlencoded"}
    try:
        async with aiohttp.ClientSession() as s:
            async with s.post(
                f"{DISCORD_API}/oauth2/token",
                data=data, headers=headers,
                timeout=aiohttp.ClientTimeout(total=10),
            ) as r:
                if r.status == 200:
                    return await r.json()
                body = await r.text()
                logger.error("[auth] token exchange %s: %s", r.status, body[:200])
    except Exception as e:
        logger.exception("[auth] token exchange erro: %s", e)
    return None


async def _fetch_user(access_token: str) -> dict | None:
    headers = {"Authorization": f"Bearer {access_token}"}
    try:
        async with aiohttp.ClientSession() as s:
            async with s.get(
                f"{DISCORD_API}/users/@me",
                headers=headers,
                timeout=aiohttp.ClientTimeout(total=10),
            ) as r:
                if r.status == 200:
                    return await r.json()
    except Exception as e:
        logger.exception("[auth] user fetch erro: %s", e)
    return None


async def _fetch_guilds(access_token: str) -> list[dict]:
    headers = {"Authorization": f"Bearer {access_token}"}
    try:
        async with aiohttp.ClientSession() as s:
            async with s.get(
                f"{DISCORD_API}/users/@me/guilds",
                headers=headers,
                timeout=aiohttp.ClientTimeout(total=10),
            ) as r:
                if r.status == 200:
                    return await r.json()
    except Exception as e:
        logger.exception("[auth] guilds fetch erro: %s", e)
    return []


def _avatar_url(user: dict, size: int = 128) -> str | None:
    if not user.get("avatar"):
        try:
            idx = (int(user["id"]) >> 22) % 6
        except (TypeError, ValueError, KeyError):
            idx = 0
        return f"https://cdn.discordapp.com/embed/avatars/{idx}.png"
    ext = "gif" if str(user["avatar"]).startswith("a_") else "png"
    return f"https://cdn.discordapp.com/avatars/{user['id']}/{user['avatar']}.{ext}?size={size}"


def _icon_url(guild: dict, size: int = 128) -> str | None:
    if not guild.get("icon"):
        return None
    ext = "gif" if str(guild["icon"]).startswith("a_") else "png"
    return f"https://cdn.discordapp.com/icons/{guild['id']}/{guild['icon']}.{ext}?size={size}"


# ============================================================
# Servidores que o usuário pode gerenciar
# ============================================================
def _get_candidatas(access_token: str, bot) -> list[dict]:
    guilds = _run_async(_fetch_guilds(access_token)) or []
    bot_guild_ids = {str(g.id) for g in bot.guilds} if bot else set()

    gerenciaveis = []
    for g in guilds:
        try:
            perms = int(g.get("permissions", 0))
        except (TypeError, ValueError):
            perms = 0

        if perms & (PERM_ADMIN | PERM_MANAGE_GUILD) and str(g.get("id")) in bot_guild_ids:
            gerenciaveis.append(g)

    planos: dict[str, dict] = {}
    if bot and gerenciaveis:
        ids = [str(g["id"]) for g in gerenciaveis]
        try:
            res = bot.supabase.table("bot_premium").select("*").in_("guild_id", ids).execute()
            planos = {str(r["guild_id"]): r for r in res.data or []}
        except Exception as e:
            logger.warning("[auth] premium dos servidores: %s", e)

    candidatas = []
    for g in gerenciaveis:
        gid = str(g["id"])
        info = planos.get(gid)
        candidatas.append({
            "id": gid,
            "name": g.get("name", "Servidor"),
            "icon_url": _icon_url(g),
            "owner": bool(g.get("owner")),
            "premium": premium_ativo(info),
            "expires_at": info.get("expires_at") if info and info.get("status") else None,
        })

    candidatas.sort(key=lambda x: (x["premium"], x["name"].lower()))
    return candidatas


# ============================================================
# Rotas
# ============================================================
@auth_bp.route("/discord")
@_rate_limit(limit=10, window=60)
def login():
    state = secrets.token_urlsafe(24)
    session["oauth_state"] = state
    url = _oauth_url(state)
    if not url:
        return render_template(
            "premium.html",
            erro=(
                "Login com Discord indisponível. O administrador precisa "
                "configurar DISCORD_CLIENT_ID e DISCORD_REDIRECT_URI."
            ),
        ), 500
    return redirect(url)


@auth_bp.route("/discord/callback")
@_rate_limit(limit=20, window=60)
def callback():
    state = request.args.get("state", "").strip()
    saved = session.pop("oauth_state", None)
    if not state or not saved or state != saved:
        return render_template(
            "premium.html",
            erro="Sessão expirada ou inválida. Tente novamente.",
        ), 400

    code = request.args.get("code", "").strip()
    if not code:
        return render_template("premium.html", erro="Login cancelado."), 400

    token_data = _run_async(_exchange_code(code))
    if not token_data or "access_token" not in token_data:
        return render_template(
            "premium.html",
            erro="Não foi possível autenticar com o Discord. Tente novamente.",
        ), 500

    access_token = token_data["access_token"]
    # Nova sessão a cada login (evita session fixation) + novo token CSRF
    session.clear()
    session.permanent = True  # sobrevive a fechar o navegador
    session["csrf_token"] = secrets.token_urlsafe(32)
    session["discord_token"] = access_token

    user = _run_async(_fetch_user(access_token))
    if not user:
        return render_template(
            "premium.html",
            erro="Não conseguimos obter seus dados do Discord.",
        ), 500

    session["discord_user"] = {
        "id": user["id"],
        "username": user.get("global_name") or user.get("username"),
        "avatar_url": _avatar_url(user),
    }

    return redirect("/meus-servidores")


@auth_bp.route("/logout")
def logout():
    session.pop("discord_user", None)
    session.pop("discord_token", None)
    return redirect("/premium")