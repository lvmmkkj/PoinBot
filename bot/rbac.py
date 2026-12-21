# bot/rbac.py
"""RBAC centralizado para o dashboard.

Este módulo NÃO importa `bot.web` no topo — de propósito.
O import de `bot.auth` é feito dentro das funções (lazy) para evitar
qualquer ciclo de importação entre `web`, `rbac` e `auth`.
"""
from __future__ import annotations

import logging
from functools import wraps

from flask import current_app, redirect, session

from shared.cache import TTLCache

logger = logging.getLogger(__name__)


# Cache das guilds que cada usuário pode gerenciar (evita re-fetch a cada request)
_candidatas_cache = TTLCache(ttl=60, max_size=5_000)


def _get_bot():
    return (
        getattr(current_app, "discord_bot", None)
        or getattr(current_app, "bot", None)
        or current_app.extensions.get("discord_bot")
    )


def _get_candidatas(token: str, bot) -> list[dict]:
    # Lazy import — evita ciclo web → rbac → auth → web
    from bot.auth import _get_candidatas as _impl
    return _impl(token, bot)


def _cache_key(user_id: str) -> str:
    return f"guilds:{user_id}"


def list_user_guilds(use_cache: bool = True) -> list[dict]:
    """Retorna as guilds que o usuário pode gerenciar, ou lista vazia."""
    user = session.get("discord_user")
    token = session.get("discord_token")
    if not user or not token:
        return []

    uid = str(user.get("id", "") or "")
    if not uid:
        return []

    if use_cache:
        cached = _candidatas_cache.get(_cache_key(uid))
        if cached is not None:
            return cached

    bot = _get_bot()
    if not bot:
        return []

    try:
        result = _get_candidatas(token, bot)
        if result:  # vazio também é o que volta quando a API do Discord falha
            _candidatas_cache.set(_cache_key(uid), result)
        return result
    except Exception as e:
        logger.exception("[rbac] _get_candidatas erro: %s", e)
        return []


def require_guild_access(guild_id: str) -> dict | None:
    """Retorna o dict da guild se o usuário tem MANAGE_GUILD nela."""
    if not session.get("discord_user") or not session.get("discord_token"):
        return None

    candidatas = list_user_guilds()
    for g in candidatas:
        if str(g["id"]) == str(guild_id):
            return g
    return None


def invalidate_user_cache(user_id: str | None = None) -> None:
    """Invalida cache de guilds do usuário (chamar após mudanças de permissão)."""
    if user_id:
        _candidatas_cache.invalidate(_cache_key(str(user_id)))
    else:
        _candidatas_cache.clear()


def require_guild_permission(fn):
    """Decorator que injeta `guild` nos kwargs se o usuário tiver acesso.

    Aceita `guild_id` como kwarg OU como primeiro argumento posicional
    (que é como o Flask passa nas rotas).
    """
    @wraps(fn)
    def wrapper(*args, **kwargs):
        # Aceita guild_id tanto em kwargs quanto em posicional
        guild_id = kwargs.get("guild_id")
        if guild_id is None and args:
            guild_id = args[0]
        if guild_id is None:
            return "guild_id required", 400

        if not session.get("discord_user"):
            return redirect("/auth/discord")

        guild = require_guild_access(str(guild_id))
        if not guild:
            return "Você não tem permissão para gerenciar este servidor.", 403

        kwargs["guild"] = guild
        return fn(*args, **kwargs)
    return wrapper