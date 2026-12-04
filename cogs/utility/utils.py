# cogs/utility/utils.py
"""Apenas /bug — os demais comandos foram movidos para /info."""
import logging
import os
from datetime import datetime, timezone

import discord
from discord import app_commands
from discord.ext import commands

from utils import embeds
from utils.rate_limiter import rate_limiter

logger = logging.getLogger(__name__)


def _safe_int_env(name: str, default: int = 0) -> int:
    """Lê um env var como int, tolerando valores inválidos."""
    raw = (os.getenv(name) or "").strip()
    if not raw:
        return default
    try:
        return int(raw)
    except ValueError:
        logger.warning("[utils] %s=%r não é um inteiro válido — usando %s", name, raw, default)
        return default


class UtilitiesCog(commands.Cog):
    def __init__(self, bot):
        self.bot = bot
        self.db = bot.db

    @app_commands.command(
        name="bug",
        description="Reporta um bug para a equipe.",
    )
    @app_commands.describe(descricao="Descreva o bug com detalhes (10-1500 caracteres)")
    @app_commands.checks.cooldown(1, 60.0, key=lambda i: i.user.id)
    async def bug(self, interaction: discord.Interaction, descricao: str):
        descricao = (descricao or "").strip()
        if len(descricao) < 10:
            return await interaction.response.send_message(
                embed=embeds.error(
                    "Descreva o bug com pelo menos 10 caracteres para nos ajudar."
                ),
                ephemeral=True,
            )

        canal_id = _safe_int_env("BUG_LOG_CHANNEL_ID", 0)
        canal = self.bot.get_channel(canal_id) if canal_id else None

        if canal is None:
            logger.error(
                "UtilitiesCog.bug | BUG_LOG_CHANNEL_ID inválido ou canal inacessível: %s",
                canal_id,
            )
        else:
            emb = embeds.base(
                "🐛 Novo Bug Reportado",
                f"```\n{descricao[:1500]}\n```",
                color=embeds.ERROR,
                footer_text="🦦 PoinBot • Bug Report",
            )
            emb.timestamp = datetime.now(timezone.utc)
            emb.add_field(
                name="Autor",
                value=f"{interaction.user.mention}\n`{interaction.user.id}`",
                inline=True,
            )
            if interaction.guild:
                emb.add_field(
                    name="Servidor",
                    value=f"{interaction.guild.name}\n`{interaction.guild.id}`",
                    inline=True,
                )
            if interaction.user.display_avatar:
                emb.set_thumbnail(url=interaction.user.display_avatar.url)

            try:
                await rate_limiter.send(canal, embed=emb)
            except Exception as e:
                logger.exception(
                    "UtilitiesCog.bug | Falha ao enviar no canal %s: %s",
                    canal_id, e,
                )

        await interaction.response.send_message(
            embed=embeds.success(
                "Obrigado por nos ajudar a melhorar o bot! "
                "Sua mensagem foi enviada para a equipe de desenvolvimento.",
                title="✅ Bug reportado com sucesso",
            ),
            ephemeral=True,
        )

    async def cog_app_command_error(
        self, interaction: discord.Interaction, error: app_commands.AppCommandError,
    ):
        original = getattr(error, "original", error)

        async def _avisar(embed: discord.Embed):
            try:
                if interaction.response.is_done():
                    await interaction.followup.send(embed=embed, ephemeral=True)
                else:
                    await interaction.response.send_message(embed=embed, ephemeral=True)
            except discord.HTTPException:
                pass

        if isinstance(original, (app_commands.CheckFailure, app_commands.MissingPermissions)):
            return await _avisar(embeds.error("Você não tem permissão para usar este comando."))

        if isinstance(original, app_commands.CommandOnCooldown):
            return await _avisar(embeds.warn(
                f"Comando em cooldown. Tente em **{original.retry_after:.1f}s**.",
                title="⏳ Calma aí",
            ))

        await _avisar(embeds.error("Ocorreu um erro. A equipe já foi notificada."))
        cmd = interaction.command.name if interaction.command else "?"
        logger.exception(
            "Cog: UtilitiesCog | Cmd: /%s | User: %s | Guild: %s | %s",
            cmd,
            interaction.user.id,
            interaction.guild.id if interaction.guild else "DM",
            original,
        )


async def setup(bot):
    await bot.add_cog(UtilitiesCog(bot))