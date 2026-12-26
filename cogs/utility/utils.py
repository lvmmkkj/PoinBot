# cogs/utility/utils.py
"""Apenas /bug — os demais comandos foram movidos para /info."""
import logging
from datetime import datetime, timezone

import discord
from discord import app_commands
from discord.ext import commands

from cogs.utility.dm import entregar_equipe
from shared.constants import DISCORD_INVITE
from utils import embeds

logger = logging.getLogger(__name__)


class UtilitiesCog(commands.Cog):
    def __init__(self, bot):
        self.bot = bot
        self.db = bot.db

    @app_commands.command(
        name="bug",
        description="[Todos] Reporta um bug para a equipe.",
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

        emb = embeds.base(
            "🐛 Novo Bug Reportado",
            f"```\n{descricao[:1500]}\n```",
            color=embeds.ERROR,
            footer_text="🦦 Poin • Bug Report",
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

        await interaction.response.defer(ephemeral=True, thinking=True)
        if not await entregar_equipe(self.bot, emb, "ERROR_WEBHOOK_URL", tipo="bug"):
            return await interaction.followup.send(
                embed=embeds.error(f"Não consegui entregar agora. Reporte no servidor de suporte: {DISCORD_INVITE}"),
                ephemeral=True,
            )
        await interaction.followup.send(
            embed=embeds.success(
                "Obrigado por nos ajudar a melhorar o bot! "
                "Sua mensagem foi enviada para a equipe de desenvolvimento.",
                title="<:positive:1566274397466009691> Bug reportado com sucesso",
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
                title="<:y_tempo:1585488774459039787> Calma aí",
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