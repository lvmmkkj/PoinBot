"""Matemática de XP — delega pro shared.constants."""
from __future__ import annotations

import random

import discord

from shared.constants import xp_for_level, level_from_exp


def xp_necessario_nivel(nivel: int) -> int:
    return xp_for_level(nivel)


def calcular_novo_nivel(xp_atual: int, nivel_atual: int) -> tuple[int, bool]:
    """Retorna (novo_nivel, subiu_de_nivel)."""
    novo = level_from_exp(xp_atual)
    return novo, novo > nivel_atual


def xp_por_mensagem(min_xp: int = 15, max_xp: int = 25) -> int:
    """XP aleatório entre min e max (inclusivo). Aceita min > max (inverte)."""
    # ─── FIX: guard contra valores negativos ───
    min_xp = max(0, int(min_xp))
    max_xp = max(0, int(max_xp))
    if min_xp > max_xp:
        min_xp, max_xp = max_xp, min_xp
    return random.randint(min_xp, max_xp)


def aplicar_multiplicadores(
    base_xp: int,
    global_mult: float = 1.0,
    role_mult: float = 1.0,
    channel_mult: float = 1.0,
) -> int:
    """Aplica todos os multiplicadores e retorna XP final (>= 0)."""
    # ─── FIX: multiplicadores negativos são tratados como 0 ───
    g = max(0.0, float(global_mult))
    r = max(0.0, float(role_mult))
    c = max(0.0, float(channel_mult))

    final = int(base_xp * g * r * c)
    return max(0, final)


def calcular_boosters(
    config: dict,
    member: discord.Member,
    channel: discord.abc.GuildChannel,
) -> float:
    """Calcula o multiplicador combinado de boosters (global × role × channel).

    - `global_mult`: config['xp_multiplier']
    - `role_mult`: maior multiplicador entre os cargos do membro
    - `channel_mult`: maior multiplicador entre os canais batidos
    """
    try:
        global_mult = float(config.get("xp_multiplier") or 1.0)
    except (TypeError, ValueError):
        global_mult = 1.0

    user_role_ids = {str(r.id) for r in member.roles}
    role_mult = 1.0
    for rb in config.get("role_boosters") or []:
        if isinstance(rb, dict) and str(rb.get("role_id")) in user_role_ids:
            try:
                role_mult = max(role_mult, float(rb.get("multiplier", 1.0)))
            except (TypeError, ValueError):
                pass

    channel_mult = 1.0
    chan_id = str(channel.id)
    for cb in config.get("channel_boosters") or []:
        if isinstance(cb, dict) and str(cb.get("channel_id")) == chan_id:
            try:
                channel_mult = max(channel_mult, float(cb.get("multiplier", 1.0)))
            except (TypeError, ValueError):
                pass

    return global_mult * role_mult * channel_mult


def calcular_xp_final(
    config: dict,
    member: discord.Member,
    channel: discord.abc.GuildChannel,
    *,
    base_xp: int | None = None,
    vote_boost: bool = False,
) -> int:
    """Junta config + boosters + voto boost e retorna o XP final.

    - Se `base_xp` for None, sorteia entre min_xp/max_xp do config.
    - `vote_boost=True` aplica 1.5x adicional (upvote).
    """
    if base_xp is None:
        min_xp = int(config.get("min_xp") or 15)
        max_xp = int(config.get("max_xp") or 25)
        base_xp = xp_por_mensagem(min_xp, max_xp)

    mult = calcular_boosters(config, member, channel)
    if vote_boost:
        mult *= 1.5

    return aplicar_multiplicadores(base_xp, global_mult=mult)


__all__ = [
    "xp_necessario_nivel",
    "calcular_novo_nivel",
    "xp_por_mensagem",
    "aplicar_multiplicadores",
    "calcular_boosters",
    "calcular_xp_final",
]