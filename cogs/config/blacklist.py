# cogs/config/blacklist.py
"""Painel interativo de Blacklists de XP por cargo e canal."""
import discord
from discord import app_commands, ui
from discord.ext import commands
import logging

from utils import embeds
from utils.checks import is_admin_or_poinmod

logger = logging.getLogger(__name__)



def _truncate_list(items: list, prefix_fmt: str, limit: int = 1000) -> str:
    """Formata lista de menções truncando pra caber no limite do Discord."""
    if not items:
        return "`Nenhum`"
    partes = [prefix_fmt.format(i) for i in items]
    txt = ", ".join(partes)
    if len(txt) <= limit:
        return txt
    # Trunca por itens
    visiveis = []
    tam = 0
    for p in partes:
        if tam + len(p) + 2 > limit - 30:
            break
        visiveis.append(p)
        tam += len(p) + 2
    resto = len(partes) - len(visiveis)
    return ", ".join(visiveis) + f"... (+{resto})"


class BlacklistPanel(ui.View):
    """Painel principal para gerenciar as blacklists."""

    def __init__(self, cog, author_id: int):
        super().__init__(timeout=300)
        self.cog = cog
        self.author_id = author_id

    async def interaction_check(self, interaction: discord.Interaction) -> bool:
        if interaction.user.id != self.author_id:
            await interaction.response.send_message(
                embed=embeds.error(
                    "Este painel não pertence a você. Use `/listanegra` para abrir o seu."
                ),
                ephemeral=True,
            )
            return False
        return True

    @ui.button(label="Gerenciar Cargos", emoji="🛡️", style=discord.ButtonStyle.primary, row=0)
    async def btn_roles(self, interaction: discord.Interaction, button: ui.Button):
        view = ui.View(timeout=120)
        select = ui.RoleSelect(
            placeholder="Selecione cargos para bloquear/desbloquear...",
            min_values=1,
            max_values=10,
            row=0,
        )

        async def callback(select_interaction: discord.Interaction):
            if not select_interaction.guild:
                return
            gid = str(select_interaction.guild.id)
            cfg = await self.cog.db.get_guild_settings(gid)
            atual = set(map(str, cfg.get("blacklisted_roles") or []))

            adicionados = []
            removidos = []

            for role in select.values:
                rid = str(role.id)
                if rid in atual:
                    atual.remove(rid)
                    removidos.append(role.mention)
                else:
                    atual.add(rid)
                    adicionados.append(role.mention)

            await self.cog.db.upsert_guild_settings(gid, {"blacklisted_roles": list(atual)})

            msg = []
            if adicionados:
                msg.append(f"🚫 **Bloqueados:** {', '.join(adicionados)}")
            if removidos:
                msg.append(f"✅ **Desbloqueados:** {', '.join(removidos)}")

            await select_interaction.response.send_message(
                embed=embeds.success("\n".join(msg), title="Blacklist Atualizada"),
                ephemeral=True,
            )

            new_embed = await self.cog.build_main_embed(select_interaction.guild)
            try:
                await interaction.edit_original_response(embed=new_embed, view=self)
            except Exception:
                pass

        select.callback = callback
        view.add_item(select)
        await interaction.response.send_message(
            embed=embeds.info("Selecione os cargos que deseja alternar na blacklist.", title="🛡️ Cargos"),
            view=view,
            ephemeral=True,
        )

    @ui.button(label="Gerenciar Canais", emoji="📝", style=discord.ButtonStyle.primary, row=0)
    async def btn_channels(self, interaction: discord.Interaction, button: ui.Button):
        view = ui.View(timeout=120)
        select = ui.ChannelSelect(
            placeholder="Selecione canais para bloquear/desbloquear...",
            channel_types=[discord.ChannelType.text],
            min_values=1,
            max_values=10,
            row=0,
        )

        async def callback(select_interaction: discord.Interaction):
            if not select_interaction.guild:
                return
            gid = str(select_interaction.guild.id)
            cfg = await self.cog.db.get_guild_settings(gid)
            atual = set(map(str, cfg.get("blacklisted_text_channels") or []))

            adicionados = []
            removidos = []

            for chan in select.values:
                cid = str(chan.id)
                if cid in atual:
                    atual.remove(cid)
                    removidos.append(chan.mention)
                else:
                    atual.add(cid)
                    adicionados.append(chan.mention)

            await self.cog.db.upsert_guild_settings(gid, {"blacklisted_text_channels": list(atual)})

            msg = []
            if adicionados:
                msg.append(f"🚫 **Bloqueados:** {', '.join(adicionados)}")
            if removidos:
                msg.append(f"✅ **Desbloqueados:** {', '.join(removidos)}")

            await select_interaction.response.send_message(
                embed=embeds.success("\n".join(msg), title="Blacklist Atualizada"),
                ephemeral=True,
            )

            new_embed = await self.cog.build_main_embed(select_interaction.guild)
            try:
                await interaction.edit_original_response(embed=new_embed, view=self)
            except Exception:
                pass

        select.callback = callback
        view.add_item(select)
        await interaction.response.send_message(
            embed=embeds.info("Selecione os canais que deseja alternar na blacklist.", title="📝 Canais"),
            view=view,
            ephemeral=True,
        )

    @ui.button(label="Atualizar Painel", emoji="🔄", style=discord.ButtonStyle.secondary, row=1)
    async def btn_refresh(self, interaction: discord.Interaction, button: ui.Button):
        if not interaction.guild:
            return
        emb = await self.cog.build_main_embed(interaction.guild)
        await interaction.response.edit_message(embed=emb, view=self)


class BlacklistCog(commands.Cog):
    def __init__(self, bot):
        self.bot = bot
        self.db = bot.db

    # ═══════════════════════════════════════════════════════
    # AUTO-CLEANUP
    # ═══════════════════════════════════════════════════════
    @commands.Cog.listener()
    async def on_guild_role_delete(self, role: discord.Role):
        if not role.guild:
            return
        gid = str(role.guild.id)
        try:
            cfg = await self.db.get_guild_settings(gid)
            atual = set(map(str, cfg.get("blacklisted_roles") or []))
            if str(role.id) in atual:
                atual.discard(str(role.id))
                await self.db.upsert_guild_settings(gid, {"blacklisted_roles": list(atual)})
        except Exception as e:
            logger.error(f"BlacklistCog.on_guild_role_delete (Guild: {gid}, Role: {role.id})", exc_info=e,
            )

    @commands.Cog.listener()
    async def on_guild_channel_delete(self, channel: discord.abc.GuildChannel):
        if not channel.guild:
            return
        gid = str(channel.guild.id)
        try:
            cfg = await self.db.get_guild_settings(gid)
            for chave in ("blacklisted_text_channels", "blacklisted_voice_channels"):
                atual = set(map(str, cfg.get(chave) or []))
                if str(channel.id) in atual:
                    atual.discard(str(channel.id))
                    await self.db.upsert_guild_settings(gid, {chave: list(atual)})
        except Exception as e:
            logger.error(f"BlacklistCog.on_guild_channel_delete (Guild: {gid}, Channel: {channel.id})", exc_info=e,
            )

    # ═══════════════════════════════════════════════════════
    # HELPER: Monta o Embed do Painel
    # ═══════════════════════════════════════════════════════
    async def build_main_embed(self, guild: discord.Guild) -> discord.Embed:
        gid = str(guild.id)
        cfg = await self.db.get_guild_settings(gid)
        roles = cfg.get("blacklisted_roles") or []
        chans = cfg.get("blacklisted_text_channels") or []

        # Limpa fantasmas (role/canal deletado) — tolerante a IDs inválidos
        valid_roles = []
        for r in roles:
            try:
                if guild.get_role(int(r)):
                    valid_roles.append(r)
            except (TypeError, ValueError):
                continue

        valid_chans = []
        for c in chans:
            try:
                if guild.get_channel(int(c)):
                    valid_chans.append(c)
            except (TypeError, ValueError):
                continue

        if len(roles) != len(valid_roles) or len(chans) != len(valid_chans):
            await self.db.upsert_guild_settings(gid, {
                "blacklisted_roles": valid_roles,
                "blacklisted_text_channels": valid_chans,
            })
            roles, chans = valid_roles, valid_chans

        emb = embeds.base(
            title="🚫 Blacklist de XP",
            description="Bloqueie cargos ou canais de receberem XP no servidor.",
            color=embeds.ERROR if (roles or chans) else embeds.NEUTRAL,
        )

        # ─── FIX: trunca listas longas ───
        if roles:
            txt_roles = _truncate_list(roles, "<@&{}>")
            emb.add_field(
                name=f"🛡️ Cargos Bloqueados ({len(roles)})",
                value=txt_roles,
                inline=False,
            )
        else:
            emb.add_field(name="🛡️ Cargos Bloqueados", value="`Nenhum cargo bloqueado`", inline=False)

        if chans:
            txt_chans = _truncate_list(chans, "<#{}>")
            emb.add_field(
                name=f"📝 Canais Bloqueados ({len(chans)})",
                value=txt_chans,
                inline=False,
            )
        else:
            emb.add_field(name="📝 Canais Bloqueados", value="`Nenhum canal bloqueado`", inline=False)

        emb.set_footer(
            text="Poin · Gerenciamento de XP",
            icon_url=guild.icon.url if guild.icon else None,
        )
        return emb

    # ═══════════════════════════════════════════════════════
    # COMANDO ÚNICO
    # ═══════════════════════════════════════════════════════
    @app_commands.command(
        name="listanegra",
        description="[Admin] Abre o painel visual de blacklist de XP.",
    )
    @app_commands.guild_only()
    @app_commands.check(is_admin_or_poinmod)
    async def listanegra(self, interaction: discord.Interaction):
        if not interaction.guild:
            return
        try:
            emb = await self.build_main_embed(interaction.guild)
            view = BlacklistPanel(self, interaction.user.id)
            await interaction.response.send_message(embed=emb, view=view, ephemeral=True)
        except Exception as e:
            logger.error(f"Cog: Blacklist | /listanegra | {interaction.user.id}", exc_info=e)
            await interaction.response.send_message(
                embed=embeds.error("Ocorreu um erro ao abrir o painel."),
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

        await _avisar(embeds.error("Ocorreu um erro interno. A equipe já foi notificada."))
        cmd = interaction.command.name if interaction.command else "?"
        logger.error(f"Cog: Blacklist | Comando: /{cmd} | Autor: {interaction.user.id}", exc_info=original)


async def setup(bot):
    await bot.add_cog(BlacklistCog(bot))