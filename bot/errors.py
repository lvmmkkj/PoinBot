# bot/errors.py
"""Tratamento global de erros dos comandos slash.

O discord.py chama `CommandTree.on_error` SEMPRE, mesmo depois do
`cog_app_command_error` de um cog. Por isso este handler:

  1. Só responde ao usuário se ninguém respondeu ainda (ou se o comando
     não tem handler próprio e ficou preso no "pensando...").
  2. Só registra/reporta erros inesperados (permissão, cooldown etc. são
     erros "do usuário" e não poluem o log).
  3. Envia um resumo do erro para ERROR_WEBHOOK_URL (ou BUG_LOG_CHANNEL_ID), com um ID
     curto que o usuário pode informar ao suporte.
"""
from __future__ import annotations

import logging
import os
import secrets
import traceback

import discord
from discord import app_commands
from discord.ext import commands

from shared.cache import TTLCache
from shared.webhook import enviar_webhook
from utils import embeds

logger = logging.getLogger("poinbot.errors")

# Evita floodar o canal de bugs com o mesmo erro repetido
_reported: TTLCache = TTLCache(ttl=300, max_size=500)

ERRO_INTERNO = (
    "Algo deu errado do nosso lado. Tente novamente em instantes.\n"
    "Se o problema continuar, informe o código abaixo no servidor de suporte."
)


def _has_custom_handler(interaction: discord.Interaction) -> bool:
    """True se o comando/cog já tem um handler de erro próprio."""
    cmd = interaction.command
    if cmd is None:
        return False
    if getattr(cmd, "on_error", None) is not None:
        return True
    binding = getattr(cmd, "binding", None)
    if isinstance(binding, commands.Cog):
        return type(binding).cog_app_command_error is not commands.Cog.cog_app_command_error
    return False


async def _send(interaction: discord.Interaction, embed: discord.Embed) -> None:
    try:
        if interaction.response.is_done():
            await interaction.followup.send(embed=embed, ephemeral=True)
        else:
            await interaction.response.send_message(embed=embed, ephemeral=True)
    except discord.HTTPException:
        pass


def _user_message(error: app_commands.AppCommandError) -> str | None:
    """Mensagem amigável para erros esperados. None = erro inesperado."""
    if isinstance(error, app_commands.CommandOnCooldown):
        return f"⏳ Calma! Tente novamente em **{error.retry_after:.1f}s**."
    if isinstance(error, app_commands.MissingPermissions):
        perms = ", ".join(p.replace("_", " ") for p in error.missing_permissions)
        return f"Você precisa da permissão **{perms}** para usar este comando."
    if isinstance(error, app_commands.BotMissingPermissions):
        perms = ", ".join(p.replace("_", " ") for p in error.missing_permissions)
        return f"Eu preciso da permissão **{perms}** para executar isso."
    if isinstance(error, app_commands.NoPrivateMessage):
        return "Este comando só pode ser usado em servidores."
    if isinstance(error, app_commands.CheckFailure):
        texto = str(error).strip()
        return texto or "Você não tem permissão para usar este comando."
    if isinstance(error, app_commands.TransformerError):
        return "Não consegui entender um dos valores informados. Confira e tente de novo."
    if isinstance(error, app_commands.CommandInvokeError):
        original = error.original
        if isinstance(original, discord.Forbidden):
            return (
                "Não tenho permissão para fazer isso. Verifique minhas permissões "
                "e se o meu cargo está **acima** do cargo do alvo."
            )
        if isinstance(original, discord.NotFound) and getattr(original, "code", 0) == 10062:
            # Interação expirou (resposta demorou >3s) — não há como responder.
            return None
    return None


async def report_error(
    bot: commands.Bot,
    error: BaseException,
    *,
    context: str,
    error_id: str | None = None,
) -> str:
    """Loga e envia o erro ao canal de bugs. Retorna o ID do erro."""
    error_id = error_id or secrets.token_hex(3).upper()
    logger.error("[%s] %s", error_id, context, exc_info=error)

    raw = (os.getenv("BUG_LOG_CHANNEL_ID") or "").strip()
    if not raw.isdigit() and not os.getenv("ERROR_WEBHOOK_URL"):
        return error_id

    assinatura = f"{type(error).__name__}:{context}"
    if _reported.get(assinatura):
        return error_id
    _reported.set(assinatura, True)

    try:
        tb = "".join(traceback.format_exception(type(error), error, error.__traceback__))
        emb = discord.Embed(
            title=f"🐛 Erro `{error_id}`",
            description=f"**Contexto:** {context[:900]}\n```py\n{tb[-3500:]}\n```",
            color=embeds.ERROR,
            timestamp=discord.utils.utcnow(),
        )
        if await enviar_webhook("ERROR_WEBHOOK_URL", embed=emb):
            return error_id
        if raw.isdigit():
            channel = bot.get_channel(int(raw)) or await bot.fetch_channel(int(raw))
            await channel.send(embed=emb)  # type: ignore[union-attr]
    except Exception as e:  # nunca deixar o reporter derrubar nada
        logger.warning("Não foi possível enviar erro ao canal de bugs: %s", e)
    return error_id


def install(bot: commands.Bot) -> None:
    """Registra o handler global na CommandTree do bot."""

    async def on_app_command_error(
        interaction: discord.Interaction,
        error: app_commands.AppCommandError,
    ) -> None:
        msg = _user_message(error)
        handled_by_cog = _has_custom_handler(interaction)

        if msg is not None:
            # Erro esperado: só responde se nenhum handler do cog cuidou dele
            if not handled_by_cog and not interaction.response.is_done():
                await _send(interaction, embeds.error(msg))
            return

        original = getattr(error, "original", error)
        if isinstance(original, discord.NotFound) and getattr(original, "code", 0) == 10062:
            logger.warning(
                "Interação expirou em /%s (resposta >3s sem defer).",
                interaction.command.qualified_name if interaction.command else "?",
            )
            return

        cmd = interaction.command.qualified_name if interaction.command else "?"
        guild = f"{interaction.guild.name} ({interaction.guild_id})" if interaction.guild else "DM"
        context = f"/{cmd} | user {interaction.user} ({interaction.user.id}) | {guild}"
        error_id = await report_error(bot, original, context=context)

        # Cogs com handler próprio já avisaram o usuário — só reportamos.
        if handled_by_cog:
            return
        await _send(
            interaction,
            embeds.error(f"{ERRO_INTERNO}\n\n-# Código do erro: `{error_id}`"),
        )

    bot.tree.on_error = on_app_command_error  # type: ignore[method-assign]


__all__ = ["install", "report_error", "ERRO_INTERNO"]
