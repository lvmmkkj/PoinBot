"""Checks de permissão centralizados."""
from __future__ import annotations

import discord
from discord import app_commands
from discord.ext import commands


def _normalize_role_name(name: str) -> str:
    """Normaliza nome de cargo pra comparação: 'Poin-Mod', 'poin_mod', 'PoinMod' → 'poinmod'."""
    return name.lower().replace(" ", "").replace("_", "").replace("-", "")


def is_poinmod(member, role_id=None) -> bool:
    """True se o membro tem o cargo PoinMod.

    Usa o cargo escolhido no painel (`poinmod_role_id`) e, como fallback,
    qualquer cargo chamado "PoinMod" (Poin-Mod, poin_mod...).
    """
    if not isinstance(member, discord.Member):
        return False
    rid = str(role_id) if role_id not in (None, "", 0, "0") else None
    for r in member.roles:
        if rid and str(r.id) == rid:
            return True
        if _normalize_role_name(r.name) == "poinmod":
            return True
    return False


def _has_admin_or_poinmod(member: discord.Member, role_id=None) -> bool:
    """Retorna True se o membro é admin ou tem o cargo PoinMod."""
    if not isinstance(member, discord.Member):
        return False
    if member.guild_permissions.administrator or member.id == member.guild.owner_id:
        return True
    return is_poinmod(member, role_id)


async def _poinmod_role_id(bot, guild_id) -> str | None:
    db = getattr(bot, "db", None)
    if db is None:
        return None
    try:
        v = (await db.get_guild_settings(str(guild_id))).get("poinmod_role_id")
        return str(v) if v not in (None, "", 0, "0") else None
    except Exception:
        return None


def check_admin_or_poinmod():
    """Decorator pra comandos de prefix (mantido pra compatibilidade)."""
    async def predicate(ctx: commands.Context):
        if not ctx.guild:
            raise commands.CheckFailure("Este comando só pode ser usado em servidores.")
        rid = await _poinmod_role_id(ctx.bot, ctx.guild.id)
        if _has_admin_or_poinmod(ctx.author, rid):
            return True
        raise commands.CheckFailure("<:negative:1566274395603738634> Você não tem permissão para usar este comando.")
    return commands.check(predicate)


async def is_admin_or_poinmod(interaction: discord.Interaction) -> bool:
    """Check pra slash commands — usado em @app_commands.check(...)."""
    if not interaction.guild:
        raise app_commands.CheckFailure("Este comando só pode ser usado em servidores.")
    rid = await _poinmod_role_id(interaction.client, interaction.guild.id)
    if _has_admin_or_poinmod(interaction.user, rid):
        return True
    raise app_commands.CheckFailure(
        "<:negative:1566274395603738634> Você não tem permissão para usar este comando. Apenas Administradores ou PoinMods."
    )


# Permissões que nunca devem ser entregues automaticamente sem um admin decidir
from shared.protecoes import permissoes_graves

_PERMS_PERIGOSAS = (
    "administrator", "manage_guild", "manage_roles", "manage_channels",
    "ban_members", "kick_members", "manage_webhooks", "mention_everyone",
    "moderate_members", "manage_messages",
)


def validar_cargo_automatico(
    interaction: discord.Interaction, role: discord.Role,
) -> str | None:
    """Valida um cargo que o BOT vai entregar automaticamente
    (autorole, recompensa de nível, loja...).

    Retorna uma mensagem de erro, ou None se o cargo é seguro.
    Impede que um PoinMod (não-admin) use o bot para dar a todos um cargo
    com permissões de staff ou acima do próprio cargo.
    """
    guild = interaction.guild
    member = interaction.user
    if guild is None or not isinstance(member, discord.Member):
        return "Este comando só pode ser usado em servidores."
    if role.is_default():
        return "O cargo @everyone não pode ser usado."
    if role.managed:
        return f"O cargo {role.mention} é gerenciado por uma integração e não pode ser atribuído."
    if not role.is_assignable():
        return (
            f"Não consigo entregar {role.mention}: ele está **acima ou no mesmo nível** "
            f"do meu cargo. Mova meu cargo para cima nas configurações do servidor."
        )

    if graves := permissoes_graves(role):
        return (
            f"O cargo {role.mention} tem **{', '.join(graves[:3])}**. Cargos assim nunca são entregues "
            f"automaticamente, porque qualquer pessoa poderia ganhar controle do servidor."
        )
    is_admin = member.guild_permissions.administrator or member.id == guild.owner_id
    if not is_admin:
        if role >= member.top_role:
            return "Você não pode configurar um cargo **maior ou igual** ao seu."
        perigosas = [p for p in _PERMS_PERIGOSAS if getattr(role.permissions, p, False)]
        if perigosas:
            nomes = ", ".join(p.replace("_", " ") for p in perigosas[:3])
            return (
                f"O cargo {role.mention} tem permissões de staff (**{nomes}**). "
                f"Apenas administradores podem configurá-lo para entrega automática."
            )
    return None


async def require_premium(interaction: discord.Interaction) -> bool:
    """Check: exige que o servidor tenha Premium ativo."""
    bot = interaction.client
    if not interaction.guild:
        raise app_commands.CheckFailure("Este comando só pode ser usado em servidores.")

    # ─── Guard: bot pode não ter `db` se chamado antes do setup_hook ───
    db = getattr(bot, "db", None)
    if db is None:
        raise app_commands.CheckFailure("<:warning:1566274393787731978> Bot ainda iniciando. Tente novamente em alguns segundos.")

    try:
        is_prem = await db.is_premium(str(interaction.guild.id))
    except Exception as e:
        print(f"[checks.require_premium] erro ao checar premium: {e}")
        raise app_commands.CheckFailure("<:warning:1566274393787731978> Não foi possível verificar o Premium. Tente novamente.")

    if not is_prem:
        raise app_commands.CheckFailure("<:y_gema:1585488812648173610> Este recurso requer um servidor **Premium**.")
    return True


__all__ = [
    "check_admin_or_poinmod",
    "is_poinmod",
    "is_admin_or_poinmod",
    "require_premium",
    "validar_cargo_automatico",
]