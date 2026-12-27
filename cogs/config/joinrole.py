# cogs/config/joinrole.py
"""Cargo automático ao entrar."""
import logging

import discord
from discord import app_commands
from discord.ext import commands

from shared.protecoes import permissoes_graves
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

        if permissoes_graves(role):  # o cargo ganhou poder depois de configurado
            logger.warning("JoinRoleCog | Guild: %s | autorole %s tem permissão grave, não entregue", gid, role_id)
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

    @app_commands.command(name="autorole", description="[Admin] Cargo entregue a quem entra no servidor.")
    @app_commands.guild_only()
    @app_commands.describe(acao="Definir, remover ou ver o cargo", cargo="Cargo (só para definir)")
    @app_commands.choices(acao=[
        app_commands.Choice(name="Definir", value="definir"),
        app_commands.Choice(name="Remover", value="remover"),
        app_commands.Choice(name="Ver", value="ver"),
    ])
    @app_commands.check(is_admin_or_poinmod)
    async def autorole(
        self, interaction: discord.Interaction,
        acao: app_commands.Choice[str] | None = None, cargo: discord.Role | None = None,
    ):
        if not interaction.guild:
            return
        gid = str(interaction.guild.id)

        acao_valor = acao.value if acao else ("definir" if cargo else "ver")
        aviso = None
        if acao_valor == "definir":
            if cargo is None:
                return await interaction.response.send_message(
                    embed=embeds.error("Escolha o **cargo**."), ephemeral=True,
                )
            if erro := validar_cargo_automatico(interaction, cargo):
                return await interaction.response.send_message(embed=embeds.error(erro), ephemeral=True)
            await self.db.upsert_guild_settings(gid, {"join_role_id": str(cargo.id)})
            aviso = f"Cargo automático definido para {cargo.mention}."
            jr = str(cargo.id)
        elif acao_valor == "remover":
            await self.db.upsert_guild_settings(gid, {"join_role_id": "Nenhum"})
            aviso = "Cargo automático removido."
            jr = None
        else:
            jr = (await self.db.get_guild_settings(gid)).get("join_role_id")

        await interaction.response.send_message(
            embed=self._painel(interaction.guild, None if jr == "Nenhum" else jr, aviso), ephemeral=True,
        )

    @staticmethod
    def _painel(guild: discord.Guild, jr: str | None, aviso: str | None) -> discord.Embed:
        cargo = guild.get_role(int(jr)) if jr else None
        intro = "Quem entra no servidor recebe este cargo na hora, sem precisar fazer nada."
        emb = embeds.base("<:y_bot:1585488834827784343> Cargo automático", f"<:positive:1566274397466009691> {aviso}\n\n{intro}" if aviso else intro,
                          footer_text=f"Poin · {guild.name}"[:2048])
        if not jr:
            estado, valor = "<:negative:1566274395603738634> Desligado", "Nenhum cargo configurado"
        elif cargo is None:
            estado, valor = "<:negative:1566274395603738634> O cargo foi apagado", "Escolha outro"
        else:
            pode = guild.me.guild_permissions.manage_roles and guild.me.top_role > cargo
            estado = "<:positive:1566274397466009691> Funcionando" if pode else "<:negative:1566274395603738634> Sem permissão: suba o meu cargo acima deste"
            valor = f"{cargo.mention} · {len(cargo.members)} membro(s)"
        emb.add_field(name="<:y_usuario:1585488784206594089> Cargo", value=valor, inline=True)
        emb.add_field(name="<:y_suporte:1585486277640200262> Situação", value=estado, inline=True)
        emb.add_field(name="<:y_editar:1585488781035708517> Como usar", value="`/config autorole cargo:@Cargo` define\n`/config autorole acao:Remover` desliga", inline=False)
        if guild.icon:
            emb.set_thumbnail(url=guild.icon.url)
        return emb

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