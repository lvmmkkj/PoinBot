# cogs/config/joinrole.py
"""Cargo automático ao entrar."""
import logging

import discord
from discord import app_commands
from discord.ext import commands

from utils import embeds
from utils.checks import is_admin_or_poinmod, validar_cargo_automatico

logger = logging.getLogger(__name__)


class JoinRoleCog(commands.Cog):
    def __init__(self, bot):
        self.bot = bot
        self.db = bot.db

    @commands.Cog.listener()
    async def on_member_update(self, before: discord.Member, after: discord.Member):
        # Servidores com "Verificação de Membros": entrega o cargo só depois que
        # o membro aceita as regras (antes disso o Discord pode recusar).
        if before.pending and not after.pending:
            await self._entregar_autorole(after)

    @commands.Cog.listener()
    async def on_member_join(self, member: discord.Member):
        if member.pending:
            return  # on_member_update entrega quando o membro concluir a verificação
        await self._entregar_autorole(member)

    async def _entregar_autorole(self, member: discord.Member):
        if member.bot or not member.guild:
            return

        gid = str(member.guild.id)
        try:
            cfg = await self.db.get_guild_settings(gid)
        except Exception as e:
            logger.exception(
                "JoinRoleCog.on_member_join | get_guild_settings falhou guild=%s user=%s: %s",
                gid, member.id, e,
            )
            return

        jr = cfg.get("join_role_id")
        if not jr or jr == "Nenhum":
            return

        try:
            role_id = int(jr)
        except (ValueError, TypeError):
            logger.error(
                "JoinRoleCog | Guild: %s | autorole inválido: %r", gid, jr,
            )
            return

        role = member.guild.get_role(role_id)
        if not role:
            logger.warning(
                "JoinRoleCog | Guild: %s | cargo de autorole %s não existe mais",
                gid, role_id,
            )
            return

        try:
            await member.add_roles(role, reason="Autorole")
        except (discord.Forbidden, discord.HTTPException) as e:
            # Normalmente hierarquia/permissão do servidor — não é bug do bot
            logger.warning(
                "JoinRoleCog | add_roles falhou guild=%s role=%s user=%s: %s",
                gid, role_id, member.id, e,
            )

    @commands.Cog.listener()
    async def on_guild_role_delete(self, role: discord.Role):
        if not role.guild:
            return

        gid = str(role.guild.id)
        try:
            cfg = await self.db.get_guild_settings(gid)
            if str(cfg.get("join_role_id")) == str(role.id):
                await self.db.upsert_guild_settings(gid, {"join_role_id": "Nenhum"})
                logger.info(
                    "[autorole] cargo %s deletado — autorole limpo em %s",
                    role.id, gid,
                )
        except Exception as e:
            logger.exception(
                "JoinRoleCog.on_guild_role_delete (Guild: %s, Role: %s): %s",
                gid, role.id, e,
            )

    group = app_commands.Group(
        name="autorole",
        description="[Admin] Cargos automáticos ao entrar.",
    )

    @group.command(
        name="definir",
        description="[Admin] Define o cargo de autorole.",
    )
    @app_commands.guild_only()
    @app_commands.describe(cargo="Cargo")
    @app_commands.check(is_admin_or_poinmod)
    async def set_role(self, interaction, cargo: discord.Role):
        if not interaction.guild:
            return
        if erro := validar_cargo_automatico(interaction, cargo):
            return await interaction.response.send_message(
                embed=embeds.error(erro), ephemeral=True,
            )
        await self.db.upsert_guild_settings(
            str(interaction.guild.id), {"join_role_id": str(cargo.id)},
        )
        await interaction.response.send_message(
            embed=embeds.success(
                f"Cargo automático definido para {cargo.mention}."
            ),
            ephemeral=True,
        )

    @group.command(
        name="remover",
        description="[Admin] Remove o autorole.",
    )
    @app_commands.guild_only()
    @app_commands.check(is_admin_or_poinmod)
    async def rm_role(self, interaction):
        if not interaction.guild:
            return
        await self.db.upsert_guild_settings(
            str(interaction.guild.id), {"join_role_id": "Nenhum"},
        )
        await interaction.response.send_message(
            embed=embeds.success("Cargo automático removido."),
            ephemeral=True,
        )

    @group.command(
        name="ver",
        description="[Admin] Mostra o autorole atual.",
    )
    @app_commands.guild_only()
    @app_commands.check(is_admin_or_poinmod)
    async def show(self, interaction):
        if not interaction.guild:
            return
        cfg = await self.db.get_guild_settings(str(interaction.guild.id))
        jr = cfg.get("join_role_id")
        if not jr or jr == "Nenhum":
            return await interaction.response.send_message(
                embed=embeds.info("Nenhum cargo automático configurado."),
                ephemeral=True,
            )
        await interaction.response.send_message(
            embed=embeds.info(f"O cargo automático atual é <@&{jr}>."),
            ephemeral=True,
        )

    async def cog_app_command_error(self, interaction, error):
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

        await _avisar("Ocorreu um erro. A equipe já foi notificada.")
        cmd = interaction.command.name if interaction.command else "?"
        logger.exception(
            "Cog: JoinRoleCog | Cmd: /%s | User: %s | Guild: %s | %s",
            cmd,
            interaction.user.id,
            interaction.guild.id if interaction.guild else "DM",
            original,
        )


async def setup(bot):
    await bot.add_cog(JoinRoleCog(bot))