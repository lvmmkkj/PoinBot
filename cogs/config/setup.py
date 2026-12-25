"""
Setup padrão — cria cargos, canais, recompensas e configurações base do servidor em um único clique.
"""
import asyncio
import logging
from typing import Any, Dict, List, Optional, Tuple

import discord
from discord import app_commands, ui
from discord.app_commands import locale_str
from discord.ext import commands

from utils import embeds
from utils.checks import is_admin_or_poinmod

logger = logging.getLogger(__name__)


DEFAULT_ROLES: List[Tuple[str, int, bool, bool]] = [
    ("Nível 5", embeds.SUCCESS, False, False),
    ("Nível 10", embeds.PRIMARY, False, False),
    ("Nível 20", embeds.WARN, True, False),
    ("Nível 30", embeds.PREMIUM, True, False),
    ("Nível 50", embeds.ERROR, True, True),
]

DEFAULT_REWARDS: List[Tuple[int, str]] = [
    (5, "Nível 5"),
    (10, "Nível 10"),
    (20, "Nível 20"),
    (30, "Nível 30"),
    (50, "Nível 50"),
]

DEFAULT_SETTINGS: Dict[str, Any] = {
    "min_xp": 15,
    "max_xp": 25,
    "cooldown": 60,
    "announce_mode": "canal",
    "announce_type": "modern",
    "announce_message": "Parabéns {mention}, você chegou ao nível {level}!",
    "stack_roles": "Substituir",
    "weekly_system": True,
}

POINMOD_PERMS = discord.Permissions(
    manage_messages=True,
    moderate_members=True,
    kick_members=True,
    view_audit_log=True,
    manage_nicknames=True,
)


class SetupOptions:
    def __init__(self) -> None:
        self.create_roles: bool = True
        self.create_poinmod: bool = True
        self.create_channels: bool = True
        self.apply_settings: bool = True
        self.apply_rewards: bool = True
        self.management_role_id: Optional[int] = None


async def _role_or_create(
    guild: discord.Guild, name: str,
    color: Optional[int] = None,
    hoist: bool = False, mentionable: bool = False,
    permissions: Optional[discord.Permissions] = None,
) -> Tuple[Optional[discord.Role], bool]:
    role = discord.utils.get(guild.roles, name=name)
    if role:
        return role, False

    kwargs: Dict[str, Any] = {
        "name": name,
        "hoist": hoist,
        "mentionable": mentionable,
        "reason": "Setup Automático Poin",
    }
    if color is not None:
        kwargs["color"] = discord.Color(color)
    if permissions is not None:
        kwargs["permissions"] = permissions

    try:
        new_role = await guild.create_role(**kwargs)
        return new_role, True
    except (discord.Forbidden, discord.HTTPException) as e:
        logger.error(f"[Setup] Erro ao criar cargo '{name}' em {guild.id}: {e}")
        return None, False


async def _channel_or_create(
    guild: discord.Guild, name: str, topic: str = "",
    overwrites: Optional[Dict[Any, discord.PermissionOverwrite]] = None,
) -> Tuple[Optional[discord.TextChannel], bool]:
    ch = discord.utils.get(guild.text_channels, name=name)
    if ch:
        return ch, False

    try:
        new_ch = await guild.create_text_channel(
            name=name, topic=topic,
            overwrites=overwrites or {},
            reason="Setup Automático Poin",
        )
        return new_ch, True
    except (discord.Forbidden, discord.HTTPException) as e:
        logger.error(f"[Setup] Erro ao criar canal '{name}' em {guild.id}: {e}")
        return None, False


class ToggleButton(ui.Button):
    def __init__(self, label: str, attr_name: str, initial_state: bool = True):
        self.attr_name = attr_name
        self._on = initial_state
        self.base_label = label
        super().__init__(
            style=discord.ButtonStyle.success if initial_state else discord.ButtonStyle.secondary,
            label=f"{self.base_label}: {'Ativado' if initial_state else 'Desativado'}",
            emoji="<:positive:1566274397466009691>" if initial_state else "<:negative:1566274395603738634>",
            row=self._get_target_row(),
        )

    def _get_target_row(self) -> int:
        rows_map = {
            "create_roles": 0, "create_poinmod": 0,
            "create_channels": 1, "apply_settings": 1,
            "apply_rewards": 2,
        }
        return rows_map.get(self.attr_name, 0)

    def toggle(self) -> bool:
        self._on = not self._on
        self.style = (
            discord.ButtonStyle.success if self._on
            else discord.ButtonStyle.secondary
        )
        self.label = f"{self.base_label}: {'Ativado' if self._on else 'Desativado'}"
        self.emoji = "<:positive:1566274397466009691>" if self._on else "<:negative:1566274395603738634>"
        return self._on


class SetupView(ui.View):
    def __init__(self, cog: "SetupCog", author_id: int, guild: discord.Guild):
        super().__init__(timeout=300)
        self.cog = cog
        self.author_id = author_id
        self.guild = guild
        self.opts = SetupOptions()
        self.applying = False

        self.btn_roles = ToggleButton("1. Cargos de Nível", "create_roles", self.opts.create_roles)
        self.btn_poinmod = ToggleButton("2. Cargo PoinMod", "create_poinmod", self.opts.create_poinmod)
        self.btn_channels = ToggleButton("3. Canais Padrão", "create_channels", self.opts.create_channels)
        self.btn_settings = ToggleButton("4. Configs de XP", "apply_settings", self.opts.apply_settings)
        self.btn_rewards = ToggleButton("5. Recompensas", "apply_rewards", self.opts.apply_rewards)

        for btn in (
            self.btn_roles, self.btn_poinmod, self.btn_channels,
            self.btn_settings, self.btn_rewards,
        ):
            btn.callback = self._make_toggle_callback(btn)
            self.add_item(btn)

        self.role_select = ui.RoleSelect(
            placeholder="Clique e digite para buscar o cargo Staff...",
            min_values=1, max_values=1, row=3,
        )
        self.role_select.callback = self._on_role_select
        self.add_item(self.role_select)

        self.btn_apply = ui.Button(
            label="Aplicar Setup", style=discord.ButtonStyle.primary,
            emoji="🚀", row=4,
        )
        self.btn_apply.callback = self._on_confirm
        self.add_item(self.btn_apply)

        self.btn_cancel = ui.Button(
            label="Cancelar", style=discord.ButtonStyle.danger,
            emoji="<:negative:1566274395603738634>", row=4,
        )
        self.btn_cancel.callback = self._on_cancel
        self.add_item(self.btn_cancel)

    def _make_toggle_callback(self, btn: ToggleButton):
        async def callback(interaction: discord.Interaction):
            new_state = btn.toggle()
            setattr(self.opts, btn.attr_name, new_state)
            await interaction.response.edit_message(embed=self.build_embed(), view=self)
        return callback

    async def _on_role_select(self, interaction: discord.Interaction):
        selected_role = self.role_select.values[0]
        # @everyone como gestão tornaria o #poin-logs público.
        if selected_role.is_default():
            return await interaction.response.send_message(
                "<:negative:1566274395603738634> O `@everyone` não pode ser o cargo de gestão.",
                ephemeral=True,
            )
        self.opts.management_role_id = selected_role.id
        await interaction.response.edit_message(embed=self.build_embed(), view=self)

    async def interaction_check(self, interaction: discord.Interaction) -> bool:
        if interaction.user.id != self.author_id:
            await interaction.response.send_message(
                "<:negative:1566274395603738634> Apenas o autor deste comando pode interagir com o painel.",
                ephemeral=True,
            )
            return False
        return True

    def build_embed(self) -> discord.Embed:
        embed = discord.Embed(
            title="<:y_suporte:1585486277640200262> Assistente de Setup Automático",
            description=(
                "Personalize abaixo quais componentes deseja criar e aplicar no servidor.\n"
                "Ao finalizar, clique em **Aplicar Setup**."
            ),
            color=embeds.PRIMARY,
        )

        mgmt_str = (
            f"<@&{self.opts.management_role_id}>"
            if self.opts.management_role_id else "*Nenhum selecionado*"
        )

        embed.add_field(
            name="📋 Opções Selecionadas",
            value=(
                f"• **Cargos de Nível:** {'`Sim`' if self.opts.create_roles else '`Não`'}\n"
                f"• **Cargo PoinMod:** {'`Sim`' if self.opts.create_poinmod else '`Não`'}\n"
                f"• **Canais (`level-up` & `poin-logs`):** {'`Sim`' if self.opts.create_channels else '`Não`'}\n"
                f"• **Configurações Base de XP:** {'`Sim`' if self.opts.apply_settings else '`Não`'}\n"
                f"• **Recompensas de Nível:** {'`Sim`' if self.opts.apply_rewards else '`Não`'}\n"
            ),
            inline=False,
        )
        embed.add_field(
            name="<:y_mod:1585486258589802517> Cargo de Moderação / Gestão",
            value=f"Cargo vinculado para permissões de log/canais: {mgmt_str}",
            inline=False,
        )
        embed.set_footer(text="Poin · Sistema de Configuração Automática")
        return embed

    async def _on_confirm(self, interaction: discord.Interaction):
        if self.opts.create_channels and not self.opts.management_role_id:
            return await interaction.response.send_message(
                "<:negative:1566274395603738634> Selecione um **Cargo de Moderação / Gestão** antes de criar os canais.",
                ephemeral=True,
            )

        if self.applying:  # clique duplo criaria cargos e canais repetidos
            return await interaction.response.defer()
        self.applying = True

        for item in self.children:
            item.disabled = True

        await interaction.response.edit_message(embed=self.build_embed(), view=self)

        progress_msg = await interaction.followup.send(
            "<:y_tempo:1585488774459039787> Aplicando configurações no servidor... Por favor, aguarde.",
            ephemeral=True,
        )

        try:
            result = await self.cog.aplicar(guild=interaction.guild, opts=self.opts)
            summary_embed = self._build_summary_embed(result)
            await progress_msg.edit(content=None, embed=summary_embed)
        except Exception:
            logger.exception(f"[Setup] Falha crítica na guild {interaction.guild.id}")

            # ─── FIX: reabilita botões em caso de erro ───
            self.applying = False
            for item in self.children:
                item.disabled = False
            try:
                await interaction.edit_original_response(view=self)
            except Exception:
                pass

            await progress_msg.edit(content="<:negative:1566274395603738634> Ocorreu um erro ao aplicar o setup. Verifique minhas permissões e tente novamente.")

    async def _on_cancel(self, interaction: discord.Interaction):
        for item in self.children:
            item.disabled = True

        embed = self.build_embed()
        embed.color = embeds.ERROR
        embed.title = "🛠️ Setup Cancelado"
        embed.description = "A operação de setup automático foi cancelada pelo usuário."

        await interaction.response.edit_message(embed=embed, view=self)

    def _build_summary_embed(self, r: dict) -> discord.Embed:
        embed = discord.Embed(
            title="<:y_parceiro:1585486266441662474> Setup Concluído com Sucesso!",
            description="O seu servidor foi configurado e está pronto para operação.",
            color=embeds.SUCCESS,
        )

        poinmod_status = (
            "Criado com sucesso" if r.get("poinmod_created")
            else "Já existia no servidor" if r.get("poinmod_existing")
            else "Ignorado"
        )

        embed.add_field(
            name="🏷️ Cargos de Nível",
            value=f"`{r['roles_created']}` criados | `{r['roles_existing']}` já existentes",
            inline=True,
        )
        embed.add_field(name="<:y_mod:1585486258589802517> Cargo PoinMod", value=f"`{poinmod_status}`", inline=True)
        embed.add_field(
            name="<:y_novidades:1585486261278212207> Canais",
            value=f"`{r['channels_created']}` criados | `{r['channels_existing']}` já existentes",
            inline=True,
        )
        embed.add_field(name="<:y_presente:1585488794344493178> Recompensas Vinculadas", value=f"`{r['rewards']}` nível(is)", inline=True)
        embed.add_field(
            name="⚡ Status das Configurações",
            value="`Aplicadas`" if r["settings_applied"] else "`Ignoradas`",
            inline=True,
        )

        if r.get("levelup_mention") or r.get("logs_mention"):
            embed.add_field(
                name="📌 Canais Configurados",
                value=(
                    f"• **Level Up:** {r.get('levelup_mention') or '`—`'}\n"
                    f"• **Logs Auditoria:** {r.get('logs_mention') or '`—`'}"
                ),
                inline=False,
            )

        embed.set_footer(text="Poin · Tudo pronto!")
        return embed


class SetupCog(commands.Cog):
    def __init__(self, bot: commands.Bot):
        self.bot = bot
        self.db = bot.db

    @app_commands.command(
        name="setup",
        description=locale_str(
            "[Admin] Aplica a configuração padrão do servidor.",
            en="[Admin] Applies the default server configuration.",
        ),
    )
    @app_commands.guild_only()  # ─── FIX ───
    @app_commands.check(is_admin_or_poinmod)
    @app_commands.describe(cargo_staff="Cargo da equipe (digite o nome para buscar)")
    async def setup(self, interaction: discord.Interaction, cargo_staff: Optional[discord.Role] = None):
        if not interaction.guild:
            return await interaction.response.send_message(
                "<:negative:1566274395603738634> Este comando só pode ser utilizado dentro de um servidor.",
                ephemeral=True,
            )

        me = interaction.guild.me
        # ─── FIX: `me` pode ser None em edge cases ───
        if me is None:
            return await interaction.response.send_message(
                "<:negative:1566274395603738634> Não consegui obter o membro do bot no servidor.",
                ephemeral=True,
            )

        missing_perms = []
        if not me.guild_permissions.manage_roles:
            missing_perms.append("Gerenciar Cargos (`manage_roles`)")
        if not me.guild_permissions.manage_channels:
            missing_perms.append("Gerenciar Canais (`manage_channels`)")

        if missing_perms:
            return await interaction.response.send_message(
                "<:negative:1566274395603738634> O bot não possui permissões suficientes para realizar o setup:\n"
                + "\n".join(f"• {p}" for p in missing_perms),
                ephemeral=True,
            )

        view = SetupView(self, interaction.user.id, interaction.guild)
        # @everyone como gestão tornaria o #poin-logs público.
        if cargo_staff and not cargo_staff.is_default():
            view.opts.management_role_id = cargo_staff.id
        await interaction.response.send_message(
            embed=view.build_embed(), view=view, ephemeral=True,
        )

    async def aplicar(self, guild: discord.Guild, opts: SetupOptions) -> dict:
        gid = str(guild.id)
        result = {
            "roles_created": 0, "roles_existing": 0,
            "poinmod_created": False, "poinmod_existing": False,
            "channels_created": 0, "channels_existing": 0,
            "rewards": 0, "settings_applied": False,
            "levelup_mention": None, "logs_mention": None,
        }
        roles_map: Dict[str, discord.Role] = {}
        mgmt_role = (
            guild.get_role(opts.management_role_id)
            if opts.management_role_id else None
        )

        # 1) Cargos de nível
        if opts.create_roles:
            for name, color, hoist, mentionable in DEFAULT_ROLES:
                role, novo = await _role_or_create(
                    guild, name, color, hoist, mentionable,
                )
                if role:
                    roles_map[name] = role
                    if novo:
                        result["roles_created"] += 1
                    else:
                        result["roles_existing"] += 1
                await asyncio.sleep(0.3)

        # 2) Cargo PoinMod
        poinmod_role = None
        if opts.create_poinmod:
            poinmod_role, novo = await _role_or_create(
                guild, "PoinMod", color=embeds.SUCCESS,
                hoist=True, mentionable=True, permissions=POINMOD_PERMS,
            )
            if poinmod_role:
                result["poinmod_created"] = novo
                result["poinmod_existing"] = not novo
        elif opts.create_channels:
            poinmod_role = discord.utils.get(guild.roles, name="PoinMod")

        # 3) Canais
        levelup = logs = None
        if opts.create_channels:
            staff_roles = [r for r in (mgmt_role, poinmod_role) if r]
            bot_member = guild.me

            levelup_ow = {
                guild.default_role: discord.PermissionOverwrite(
                    view_channel=True, send_messages=False, add_reactions=True,
                ),
                bot_member: discord.PermissionOverwrite(
                    view_channel=True, send_messages=True, embed_links=True,
                ),
            }
            for r in staff_roles:
                levelup_ow[r] = discord.PermissionOverwrite(
                    view_channel=True, send_messages=True,
                )

            logs_ow = {
                guild.default_role: discord.PermissionOverwrite(view_channel=False),
                bot_member: discord.PermissionOverwrite(
                    view_channel=True, send_messages=True,
                    embed_links=True, read_message_history=True,
                ),
            }
            for r in staff_roles:
                logs_ow[r] = discord.PermissionOverwrite(
                    view_channel=True, send_messages=True,
                    read_message_history=True,
                )

            levelup, n1 = await _channel_or_create(
                guild, "level-up", "Anúncios de level up do Poin", levelup_ow,
            )
            await asyncio.sleep(0.3)
            logs, n2 = await _channel_or_create(
                guild, "poin-logs", "Logs de auditoria do Poin", logs_ow,
            )

            if levelup:
                result["channels_created"] += int(n1)
                result["channels_existing"] += int(not n1)
                result["levelup_mention"] = levelup.mention
            if logs:
                result["channels_created"] += int(n2)
                result["channels_existing"] += int(not n2)
                result["logs_mention"] = logs.mention
        elif opts.apply_settings:
            levelup = discord.utils.get(guild.text_channels, name="level-up")
            logs = discord.utils.get(guild.text_channels, name="poin-logs")
            if levelup:
                result["levelup_mention"] = levelup.mention
            if logs:
                result["logs_mention"] = logs.mention

        # 4) Configurações
        if opts.apply_settings:
            payload = dict(DEFAULT_SETTINGS)
            if levelup:
                payload["announce_channel"] = str(levelup.id)
            if logs:
                lid = str(logs.id)
                payload["log_channels"] = {
                    "mod": lid, "messages": lid, "members": lid,
                    "server": lid, "voice": lid, "leveling": lid,
                }
            await self.db.upsert_guild_settings(gid, payload)
            result["settings_applied"] = True

        # 5) Recompensas
        if opts.apply_rewards:
            for lvl, name in DEFAULT_REWARDS:
                role = (
                    roles_map.get(name)
                    or discord.utils.get(guild.roles, name=name)
                )
                if role:
                    await self.db.upsert_level_reward(gid, lvl, str(role.id))
                    result["rewards"] += 1

        return result

    async def cog_app_command_error(
        self, interaction: discord.Interaction, error: app_commands.AppCommandError,
    ):
        original = getattr(error, "original", error)

        async def _avisar(texto: str):
            try:
                if interaction.response.is_done():
                    await interaction.followup.send(texto, ephemeral=True)
                else:
                    await interaction.response.send_message(texto, ephemeral=True)
            except discord.HTTPException:
                pass

        if isinstance(original, (app_commands.CheckFailure, app_commands.MissingPermissions)):
            return await _avisar(
                "<:negative:1566274395603738634> Você precisa ser um Administrador ou possuir o cargo PoinMod "
                "para utilizar este comando."
            )

        if isinstance(original, app_commands.CommandOnCooldown):
            return await _avisar(f"<:y_tempo:1585488774459039787> Comando em cooldown. Tente em {original.retry_after:.1f}s.")

        await _avisar("<:negative:1566274395603738634> Ocorreu um erro não tratado durante o setup. A equipe já foi notificada.")
        try:
            
            cmd = interaction.command.name if interaction.command else "?"
            ctx = (
                f"Cog: SetupCog\nComando: /{cmd}\n"
                f"Autor: {interaction.user} ({interaction.user.id})\n"
                f"Servidor: {interaction.guild.name if interaction.guild else 'DM'}"
            )
            logger.error(ctx, exc_info=original)
        except Exception as e:
            print(f"[setup cog_app_command_error] {e}")


async def setup(bot: commands.Bot):
    await bot.add_cog(SetupCog(bot))