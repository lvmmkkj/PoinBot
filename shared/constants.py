"""Constantes globais — fonte única de verdade."""
from __future__ import annotations
import math

# ─── Links oficiais (centralizados) ───
DISCORD_INVITE = "https://discord.gg/snGDwy79Rs"   # Servidor de suporte (padronizado)
BOT_ID = "1545972933669818450"
BOT_INVITE = (
    f"https://discord.com/oauth2/authorize"
    f"?client_id={BOT_ID}&permissions=8&scope=bot%20applications.commands"
)
WEBSITE_URL = "https://poin.yngs.dev"

# Preço do Premium Vitalício (BRL) — usado no checkout do site, no /premium
# e na validação do webhook do Mercado Pago.
PREMIUM_PRICE = 15.00


class GSF:
    """Guild Settings Fields"""
    GUILD_ID = "guild_id"
    COOLDOWN = "cooldown"
    ANNOUNCE_CHANNEL = "announce_channel"
    ANNOUNCE_MESSAGE = "announce_message"
    ANNOUNCE_MODE = "announce_mode"
    ANNOUNCE_TYPE = "announce_type"
    ANNOUNCE_COLOR = "announce_color"
    ANNOUNCE_IMAGE = "announce_image"
    XP_MULTIPLIER = "xp_multiplier"
    MIN_XP = "min_xp"
    MAX_XP = "max_xp"
    JOIN_ROLE_ID = "join_role_id"
    STACK_ROLES = "stack_roles"
    COLEAVE = "coleave"
    WEEKLY_SYSTEM = "weekly_system"
    VOICE_ENABLED = "voice_enabled"
    VOICE_MULTIPLIER = "voice_multiplier"
    VOICE_COOLDOWN = "voice_cooldown"
    VOICE_MIN_USERS = "voice_min_users"
    BLACKLISTED_ROLES = "blacklisted_roles"
    BLACKLISTED_TEXT_CHANNELS = "blacklisted_text_channels"
    BLACKLISTED_VOICE_CHANNELS = "blacklisted_voice_channels"
    ROLE_BOOSTERS = "role_boosters"
    CHANNEL_BOOSTERS = "channel_boosters"
    LOG_CHANNELS = "log_channels"
    BLOCKED_COMMANDS = "blocked_commands"
    CMD_BLOCK_IGNORE_ADMINS = "cmd_block_ignore_admins"


PREMIUM_FIELDS = {
    GSF.XP_MULTIPLIER, GSF.VOICE_ENABLED, GSF.VOICE_MULTIPLIER,
    GSF.VOICE_COOLDOWN, GSF.VOICE_MIN_USERS,
    GSF.ROLE_BOOSTERS, GSF.CHANNEL_BOOSTERS,
}


# ============================================================
# Fórmula de XP
#   xp_for_level(L)   = (L+1)*200 + 500           → XP pra sair do nível L
#   acumulado(L)      = 100*L*(L+1) + 500*L       → XP total acumulado até o nível L
# ============================================================
def xp_for_level(level: int) -> int:
    """XP necessário pra sair do nível `level`."""
    return (level + 1) * 200 + 500


def xp_acumulado(level: int) -> int:
    """XP total acumulado ao atingir o nível `level`."""
    if level <= 0:
        return 0
    return 100 * level * (level + 1) + 500 * level


def level_from_exp(total_exp: int) -> int:
    """Nível a partir do XP acumulado — versão fechada (O(1)).

    Resolvendo 100L² + 600L - total_exp = 0:
      L = (-600 + sqrt(360000 + 400*total_exp)) / 200

    Usa isqrt (inteiro) e depois faz clamp com os while loops
    pra corrigir erros de truncamento da raiz.
    """
    if total_exp <= 0:
        return 0

    delta = 360_000 + 400 * total_exp
    if delta < 0:
        return 0

    lvl = int((-600 + math.isqrt(delta)) // 200)
    if lvl < 0:
        lvl = 0

    # Ajuste por truncamento da raiz inteira
    while xp_acumulado(lvl + 1) <= total_exp:
        lvl += 1
    while lvl > 0 and xp_acumulado(lvl) > total_exp:
        lvl -= 1
    return lvl


def xp_no_nivel(total_exp: int, level: int) -> tuple[int, int]:
    """Retorna (XP dentro do nível atual, XP necessário pra subir).

    Útil pra montar barras de progresso corretas.
    """
    if level < 0:
        level = 0
    if total_exp < 0:
        total_exp = 0

    inicio = xp_acumulado(level)
    necessario = xp_for_level(level)
    dentro = max(0, total_exp - inicio)

    # Clampa dentro caso o XP esteja acima do nível reportado (dado inconsistente)
    if necessario > 0 and dentro > necessario:
        dentro = necessario

    return dentro, necessario

# tipo de log -> chaves antigas (mais geral) que valem enquanto ele não tem canal próprio
LOG_HERDA: dict[str, list[str]] = {
    **{t: ["messages"] for t in ("msg_delete", "msg_edit", "msg_bulk", "msg_poll")},
    **{t: ["members"] for t in ("mem_join", "mem_leave")},
    **{t: ["mem_update", "members"] for t in ("mem_role_add", "mem_role_remove", "mem_nick", "mem_boost")},
    **{f"srv_{a}_{v}": [f"srv_{a}", "server"] for a in ("channel", "role", "emoji") for v in ("create", "update", "delete")},
    **{t: ["server"] for t in ("srv_thread", "srv_invite", "srv_event", "srv_guild")},
    **{t: ["voice"] for t in ("voice_join", "voice_leave", "voice_move")},
    "mem_unban": ["mem_ban"],
}
