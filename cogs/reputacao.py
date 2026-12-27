"""/rep: elogiar alguém ou ver o ranking do servidor."""
from __future__ import annotations

import asyncio
import logging

import discord
from discord import app_commands
from discord.ext import commands

from shared import reputacao
from utils import embeds

logger = logging.getLogger(__name__)


class ReputacaoCog(commands.Cog):
    def __init__(self, bot: commands.Bot) -> None:
        self.bot = bot
        self._travas: dict[tuple[int, int], asyncio.Lock] = {}  # dois /rep juntos não passam os dois

    @app_commands.command(name="rep", description="[Todos] Dá reputação a alguém, ou mostra o ranking.")
    @app_commands.describe(membro="Quem você quer elogiar (vazio = ranking)", motivo="Por quê (opcional)")
    @app_commands.guild_only()
    async def rep(self, interaction: discord.Interaction, membro: discord.Member | None = None,
                  motivo: app_commands.Range[str, 1, 200] | None = None):
        if membro and (membro.bot or membro.id == interaction.user.id):
            return await interaction.response.send_message(
                embed=embeds.error("Escolha outra pessoa: não vale para você nem para bots."), ephemeral=True)
        await interaction.response.defer()
        sb, gid = self.bot.supabase, str(interaction.guild_id)
        try:
            if membro is None:
                top = await asyncio.to_thread(reputacao.ranking, sb, gid)
                linhas = [f"**{i}.** <@{r['user_id']}> · {r['total']}" for i, r in enumerate(top, 1)]
                return await interaction.followup.send(
                    embed=discord.Embed(title="⭐ Reputação do servidor", color=embeds.PRIMARY,
                                        description="\n".join(linhas) or "Ninguém recebeu reputação ainda."),
                    allowed_mentions=discord.AllowedMentions.none())
            async with self._travas.setdefault((interaction.guild_id, interaction.user.id), asyncio.Lock()):
                libera = await asyncio.to_thread(reputacao.pode_em, sb, gid, interaction.user.id)
                if libera:
                    return await interaction.followup.send(
                        embed=embeds.error(f"Você pode dar reputação de novo {discord.utils.format_dt(libera, 'R')}."))
                await asyncio.to_thread(reputacao.dar, sb, gid, interaction.user.id, membro.id, motivo or "")
                agora = await asyncio.to_thread(reputacao.total, sb, gid, membro.id)
            texto = f"{interaction.user.mention} deu **+1 de reputação** para {membro.mention} (agora {agora})."
            if motivo:
                texto += f"\n> {discord.utils.escape_markdown(motivo)}"
            await interaction.followup.send(
                texto, allowed_mentions=discord.AllowedMentions(everyone=False, roles=False, users=[membro]))
        except Exception as e:
            logger.exception("[rep] guild=%s: %s", gid, e)
            await interaction.followup.send(embed=embeds.error("Não consegui acessar a reputação agora."))


async def setup(bot: commands.Bot):
    await bot.add_cog(ReputacaoCog(bot))
