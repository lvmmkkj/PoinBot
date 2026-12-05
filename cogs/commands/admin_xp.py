# cogs/commands/admin_xp.py
"""Comandos admin de XP — agrupados em /xp."""
import discord
from discord import app_commands
from discord.ext import commands
import logging

from shared.constants import level_from_exp
from utils import embeds
from utils.checks import is_admin_or_poinmod

logger = logging.getLogger(__name__)



MAX_LEVEL = 10_000  # proteção contra typos


class AdminXP(commands.Cog):
    def __init__(self, bot):
        self.bot = bot
        self.db = bot.db

    group = app_commands.Group(
        name="xp",
        description="[Admin] Gerenciar XP e níveis dos membros",
    )

    # ═══════════════════════════════════════════════════════
    # /xp definir-nivel
    # ═══════════════════════════════════════════════════════
    @group.command(
        name="definir-nivel",
        description="[Admin] Coloca um membro em um nível exato.",
    )
    @app_commands.guild_only()
    @app_commands.describe(
        membro="Membro alvo",
        nivel="Novo nível (≥ 0)",
    )
    @app_commands.check(is_admin_or_poinmod)
    async def dar(
        self, interaction: discord.Interaction,
        membro: discord.Member, nivel: int,
    ):
        if not interaction.guild:
            return

        if nivel < 0:
            return await interaction.response.send_message(
                embed=embeds.error("Nível inválido (deve ser >= 0)."),
                ephemeral=True,
            )
        if nivel > MAX_LEVEL:
            return await interaction.response.send_message(
                embed=embeds.error(f"Nível máximo permitido: {MAX_LEVEL}."),
                ephemeral=True,
            )

        gid, uid = str(interaction.guild.id), str(membro.id)
        await interaction.response.defer(ephemeral=True)

        try:
            dados = await self.db.get_user_level(gid, uid)
            payload = {"level": nivel}

            # ─── FIX: se não existir, inicializa XP zerado ───
            if dados is None:
                payload["exp"] = 0
                payload["weekly_exp"] = 0

            await self.db.upsert_user_level(gid, uid, payload)
            await interaction.followup.send(
                embed=embeds.success(
                    f"Nível de {membro.mention} definido para **{nivel}**."
                ),
                ephemeral=True,
            )
        except Exception as e:
            logger.error(f"Cog: AdminXP | Cmd: /xp definir-nivel | Autor: {interaction.user.id}", exc_info=e)
            await interaction.followup.send(
                embed=embeds.error("Não foi possível concluir agora. Tente novamente em instantes."),
                ephemeral=True,
            )

    # ═══════════════════════════════════════════════════════
    # /xp adicionar · /xp remover
    # ═══════════════════════════════════════════════════════
    @group.command(
        name="adicionar",
        description="[Admin] Dá XP a um membro.",
    )
    @app_commands.guild_only()
    @app_commands.describe(membro="Membro que vai receber o XP", quantidade="Quanto XP adicionar")
    @app_commands.check(is_admin_or_poinmod)
    async def adicionar(
        self, interaction: discord.Interaction,
        membro: discord.Member, quantidade: app_commands.Range[int, 1, 10_000_000],
    ):
        await self._alterar_xp(interaction, "adicionar", quantidade, membro)

    @group.command(
        name="remover",
        description="[Admin] Tira XP de um membro.",
    )
    @app_commands.guild_only()
    @app_commands.describe(membro="Membro que vai perder o XP", quantidade="Quanto XP remover")
    @app_commands.check(is_admin_or_poinmod)
    async def remover(
        self, interaction: discord.Interaction,
        membro: discord.Member, quantidade: app_commands.Range[int, 1, 10_000_000],
    ):
        await self._alterar_xp(interaction, "remover", quantidade, membro)

    async def _alterar_xp(
        self, interaction: discord.Interaction,
        acao: str, quantidade: int, membro: discord.Member,
    ):
        if not interaction.guild:
            return

        if quantidade < 0:
            return await interaction.response.send_message(
                embed=embeds.error("A quantidade deve ser positiva."),
                ephemeral=True,
            )

        gid, uid = str(interaction.guild.id), str(membro.id)
        await interaction.response.defer(ephemeral=True)

        try:
            dados = await self.db.get_user_level(gid, uid)
            # ─── FIX: `int(None)` crashava ───
            xp_atual = int(dados.get("exp") or 0) if dados else 0
            weekly_atual = int(dados.get("weekly_exp") or 0) if dados else 0

            if acao == "adicionar":
                novo_xp = xp_atual + quantidade
            else:
                novo_xp = max(0, xp_atual - quantidade)

            # ─── Calcula novo nível via fórmula fechada ───
            novo_nivel = level_from_exp(novo_xp)

            await self.db.upsert_user_level(gid, uid, {
                "exp": novo_xp,
                "level": novo_nivel,
                "weekly_exp": weekly_atual,
            })

            sinal = "+" if acao == "adicionar" else "-"
            await interaction.followup.send(
                embed=embeds.success(
                    f"XP de {membro.mention} alterado ({sinal}{quantidade:,}).\n"
                    f"Agora: **{novo_xp:,}** XP (Nível **{novo_nivel}**)."
                ),
                ephemeral=True,
            )
        except Exception as e:
            logger.error(f"Cog: AdminXP | Cmd: /xp {acao} | Autor: {interaction.user.id}", exc_info=e)
            await interaction.followup.send(
                embed=embeds.error("Não foi possível concluir agora. Tente novamente em instantes."),
                ephemeral=True,
            )

    # ═══════════════════════════════════════════════════════
    # /xp resetar
    # ═══════════════════════════════════════════════════════
    @group.command(
        name="resetar",
        description="[Admin] Reseta XP de um membro ou do servidor todo.",
    )
    @app_commands.guild_only()
    @app_commands.describe(
        membro="Membro específico (deixe vazio para resetar TODOS)",
        confirmar="Confirme que quer resetar TUDO do servidor",
    )
    @app_commands.check(is_admin_or_poinmod)
    async def resetar(
        self, interaction: discord.Interaction,
        membro: discord.Member = None, confirmar: bool = False,
    ):
        if not interaction.guild:
            return

        gid = str(interaction.guild.id)
        await interaction.response.defer(ephemeral=True)

        try:
            if membro is None:
                if not confirmar:
                    return await interaction.followup.send(
                        embed=embeds.warn(
                            "Você deve passar `confirmar:True` para resetar todos."
                        ),
                        ephemeral=True,
                    )
                await self.db.delete_all_guild_levels(gid)
                return await interaction.followup.send(
                    embed=embeds.success("XP de **TODOS** os membros foi resetado."),
                    ephemeral=True,
                )

            await self.db.delete_user_level(gid, str(membro.id))
            await interaction.followup.send(
                embed=embeds.success(f"XP de {membro.mention} foi resetado."),
                ephemeral=True,
            )
        except Exception as e:
            logger.error(f"Cog: AdminXP | Cmd: /xp resetar | Autor: {interaction.user.id}", exc_info=e)
            await interaction.followup.send(
                embed=embeds.error("Não foi possível concluir agora. Tente novamente em instantes."),
                ephemeral=True,
            )

    async def cog_app_command_error(
        self, interaction: discord.Interaction, error: app_commands.AppCommandError,
    ):
        original = getattr(error, "original", error)

        async def _avisar(texto: str):
            try:
                if interaction.response.is_done():
                    await interaction.followup.send(embed=embeds.error(texto), ephemeral=True)
                else:
                    await interaction.response.send_message(embed=embeds.error(texto), ephemeral=True)
            except discord.HTTPException:
                pass

        if isinstance(original, (app_commands.CheckFailure, app_commands.MissingPermissions)):
            return await _avisar("Você não tem permissão para usar este comando.")
        if isinstance(original, app_commands.CommandOnCooldown):
            return await _avisar(f"Comando em cooldown. Tente em {original.retry_after:.1f}s.")

        await _avisar("Ocorreu um erro interno. A equipe já foi notificada.")
        cmd = interaction.command.name if interaction.command else "?"
        logger.error(f"Cog: AdminXP | Cmd: /{cmd} | Autor: {interaction.user.id}", exc_info=original)


async def setup(bot):
    await bot.add_cog(AdminXP(bot))