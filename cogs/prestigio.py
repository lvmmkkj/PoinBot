"""Prestígio: no nível definido pelo servidor, a pessoa recomeça do zero e ganha um emblema permanente."""
import logging

import discord
from discord import app_commands
from discord.ext import commands

from cogs.config.command_block import _Confirmacao
from utils import embeds

logger = logging.getLogger(__name__)


class ConfirmarPrestigio(_Confirmacao):
    def __init__(self, cog: "Prestigio", author_id: int, minimo: int) -> None:
        super().__init__(author_id)
        self.cog, self.minimo = cog, minimo

    @discord.ui.button(label="Subir de prestígio", emoji="<:y_parceiro:1585486266441662474>", style=discord.ButtonStyle.success, row=0)
    async def confirmar(self, interaction: discord.Interaction, _: discord.ui.Button) -> None:
        self.stop()
        await interaction.response.defer()
        try:
            novo = await self.cog.subir(interaction.user, self.minimo)
        except Exception as e:
            logger.exception("[prestigio] user=%s: %s", interaction.user.id, e)
            novo = None
        if novo is None:
            return await interaction.edit_original_response(
                embed=embeds.error("Seu XP mudou enquanto você confirmava. Use `/prestigio` de novo."), view=None,
            )
        await interaction.edit_original_response(
            embed=embeds.success(f"Você chegou ao **Prestígio {novo}** <:y_parceiro:1585486266441662474> e recomeçou do nível 0."), view=None,
        )
        conquistas = interaction.client.get_cog("Conquistas")
        if conquistas:
            novas = await conquistas.verificar(interaction.guild_id, interaction.user.id, {"prestige": novo})
            await conquistas._anunciar(interaction.channel, interaction.user, novas)


class Prestigio(commands.Cog):
    def __init__(self, bot):
        self.bot = bot
        self.db = bot.db

    async def subir(self, membro: discord.Member, minimo: int) -> int | None:
        """Zera nível e XP e soma 1 prestígio. None se não pode ou se o XP mudou no meio."""
        gid, uid = str(membro.guild.id), str(membro.id)
        dados = await self.db.get_user_level(gid, uid) or {}
        if int(dados.get("level") or 0) < minimo:
            return None
        exp, novo = int(dados["exp"]), int(dados.get("prestige") or 0) + 1
        # O filtro por exp impede apagar XP ganho agora e também o clique duplo
        res = await self.db._run(
            lambda: self.bot.supabase.table("user_levels").update({
                "exp": 0, "level": 0, "prestige": novo,
                "season_base": int(dados.get("season_base") or 0) - exp,  # a temporada continua igual
            }).eq("guild_id", gid).eq("user_id", uid).eq("exp", exp).execute()
        )
        return novo if res.data else None

    @app_commands.command(name="prestigio", description="[Todos] Recomece do nível 0 em troca de um emblema permanente.")
    @app_commands.guild_only()
    async def prestigio(self, interaction: discord.Interaction):
        await interaction.response.defer(ephemeral=True)
        gid = str(interaction.guild_id)
        minimo = int((await self.db.get_guild_settings(gid)).get("prestige_level") or 0)
        dados = await self.db.get_user_level(gid, str(interaction.user.id)) or {}
        nivel, atual = int(dados.get("level") or 0), int(dados.get("prestige") or 0)
        if minimo <= 0:
            return await interaction.followup.send(embed=embeds.warn(
                "O prestígio está desligado neste servidor.\nQuem administra pode ligar com `/config prestigio`.",
            ), ephemeral=True)
        if nivel < minimo:
            return await interaction.followup.send(embed=embeds.info(
                f"Você está no nível **{nivel}** e precisa do nível **{minimo}**.\nSeu prestígio: **{atual}** <:y_parceiro:1585486266441662474>",
                title="<:y_parceiro:1585486266441662474> Prestígio",
            ), ephemeral=True)
        await interaction.followup.send(
            embed=embeds.warn(
                f"Você vai para o **Prestígio {atual + 1}** <:y_parceiro:1585486266441662474>, que é permanente e aparece no ranking.\n\n"
                f"Em troca, seu nível (**{nivel}**) e seu XP (**{int(dados['exp']):,}**) voltam a **zero**. "
                "Isso não pode ser desfeito.\nMoedas, conquistas, cargos e XP da temporada continuam com você.",
                title="<:y_parceiro:1585486266441662474> Subir de prestígio?",
            ),
            view=ConfirmarPrestigio(self, interaction.user.id, minimo), ephemeral=True,
        )


async def setup(bot):
    await bot.add_cog(Prestigio(bot))
