# cogs/config/logs_panel.py
"""Painel visual de configuração de logs."""
import logging

import discord
from discord import app_commands
from discord.app_commands import locale_str
from discord.ext import commands

from utils.checks import is_admin_or_poinmod
from utils import embeds

logger = logging.getLogger(__name__)

_CAT_MAP: dict[str, list[str]] = {
    "mod":      ["mod"],
    "messages": ["messages", "msg_delete", "msg_edit", "msg_bulk"],
    "members":  ["members", "mem_join", "mem_leave", "mem_update"],
    "server":   ["server", "srv_channel", "srv_role", "srv_emoji"],
    "leveling": ["leveling"],
    "voice":    ["voice"],
}


def _cat_labels(lang=None):
    return {
        "mod":      "🛡️ Moderação",
        "messages": "✏️ Mensagens",
        "members":  "👥 Membros",
        "server":   "⚙️ Servidor",
        "leveling": "📊 Níveis",
        "voice":    "🔊 Voz",
    }


class LogsConfigSelect(discord.ui.Select):
    def __init__(self, tipo: str, atual_id: int | None, guild: discord.Guild, lang=None):
        self.tipo = tipo
        self.lang = lang
        opcoes = [discord.SelectOption(label="Desativar", value="0", emoji="❌")]
        if guild is not None:
            for chan in guild.text_channels[:24]:
                opcoes.append(discord.SelectOption(
                    label=f"#{chan.name}"[:100],
                    value=str(chan.id),
                    emoji="📝",
                    default=(str(chan.id) == str(atual_id)),
                ))
        super().__init__(placeholder="Selecione um canal para os logs...", options=opcoes)

    async def callback(self, interaction: discord.Interaction):
        await interaction.response.defer(ephemeral=True)
        cog = interaction.client.get_cog("LogsPanelCog")
        if not cog or not interaction.guild:
            return await interaction.followup.send(
                embed=embeds.error("Erro: contexto inválido."),
                ephemeral=True,
            )

        gid = str(interaction.guild.id)
        cfg = await cog.db.get_guild_settings(gid)
        logs = dict(cfg.get("log_channels") or {})
        novo_canal = self.values[0]
        cat_name = _cat_labels(self.lang).get(self.tipo, self.tipo).split(" ", 1)[-1]

        chaves = _CAT_MAP.get(self.tipo, [self.tipo])

        if novo_canal == "0":
            for k in chaves:
                logs.pop(k, None)
            texto = f"Os logs de **{cat_name}** foram desativados."
        else:
            cid = int(novo_canal)
            for k in chaves:
                logs[k] = cid
            texto = f"Canal de logs de **{cat_name}** configurado para <#{novo_canal}>."

        await cog.db.upsert_guild_settings(gid, {"log_channels": logs})
        await interaction.followup.send(embed=embeds.success(texto), ephemeral=True)

        try:
            if interaction.message:
                emb = await cog.build_embed(interaction.guild, self.lang)
                view = LogsPanelView(interaction.guild, self.lang)
                await interaction.message.edit(embed=emb, view=view)
        except Exception as e:
            logger.exception(
                "LogsConfigSelect.callback | edit falhou guild=%s: %s", gid, e,
            )


class LogsConfigButton(discord.ui.Button):
    def __init__(self, tipo: str, label: str, emoji: str,
                  atual_id: int | None, lang=None):
        style = (
            discord.ButtonStyle.success if atual_id
            else discord.ButtonStyle.secondary
        )
        super().__init__(label=label, emoji=emoji, style=style)
        self.tipo = tipo
        self.atual_id = atual_id
        self.lang = lang

    async def callback(self, interaction: discord.Interaction):
        if not interaction.guild:
            return await interaction.response.send_message(
                embed=embeds.error("Só em servidores."),
                ephemeral=True,
            )
        view_temp = discord.ui.View(timeout=60)
        view_temp.add_item(LogsConfigSelect(
            self.tipo, self.atual_id, interaction.guild, self.lang,
        ))
        await interaction.response.send_message(
            embed=embeds.info(
                f"Selecione o canal para **{self.label}**:",
                title="📋 Configuração",
            ),
            view=view_temp,
            ephemeral=True,
        )


class LogsPanelView(discord.ui.View):
    def __init__(self, guild: discord.Guild, lang=None):
        super().__init__(timeout=180)
        self.guild = guild
        self.lang = lang


class LogsPanelCog(commands.Cog):
    def __init__(self, bot):
        self.bot = bot
        self.db = bot.db

    async def build_embed(self, guild: discord.Guild, lang=None) -> discord.Embed:
        cfg = await self.db.get_guild_settings(str(guild.id))
        logs = cfg.get("log_channels") or {}
        labels = _cat_labels(lang)
        disabled = "`Desativado`"

        emb = discord.Embed(
            title="📋 Configuração de Logs",
            description=(
                "Configure um canal para cada tipo de evento.\n"
                "Clique nos botões abaixo para alterar."
            ),
            color=embeds.NEUTRAL,
        )

        def _fmt(cid):
            return disabled if not cid else f"<#{cid}>"

        def _first(cat_key: str):
            for k in _CAT_MAP.get(cat_key, [cat_key]):
                cid = logs.get(k)
                if cid:
                    return cid
            return None

        emb.add_field(name=labels["mod"], value=_fmt(_first("mod")), inline=True)
        emb.add_field(name=labels["messages"], value=_fmt(_first("messages")), inline=True)
        emb.add_field(name=labels["members"], value=_fmt(_first("members")), inline=True)
        emb.add_field(name=labels["server"], value=_fmt(_first("server")), inline=True)
        emb.add_field(name=labels["leveling"], value=_fmt(_first("leveling")), inline=True)
        emb.add_field(name=labels["voice"], value=_fmt(_first("voice")), inline=True)
        return emb

    @app_commands.command(
        name="logs",
        description=locale_str(
            "[Admin] Configura o sistema de logs do servidor.",
            en="[Admin] Configures the server log system.",
        ),
    )
    @app_commands.guild_only()
    @app_commands.check(is_admin_or_poinmod)
    async def logs_cmd(self, interaction: discord.Interaction):
        if not interaction.guild:
            return await interaction.response.send_message(
                embed=embeds.error("Este comando só pode ser usado em servidores."),
                ephemeral=True,
            )

        cfg = await self.db.get_guild_settings(str(interaction.guild.id))
        logs = cfg.get("log_channels") or {}
        labels = _cat_labels(interaction.locale)

        def _first(cat_key: str):
            for k in _CAT_MAP.get(cat_key, [cat_key]):
                cid = logs.get(k)
                if cid:
                    return cid
            return None

        view = LogsPanelView(interaction.guild, interaction.locale)
        view.add_item(LogsConfigButton("mod", labels["mod"].split(" ", 1)[-1], "🛡️", _first("mod"), interaction.locale))
        view.add_item(LogsConfigButton("messages", labels["messages"].split(" ", 1)[-1], "✏️", _first("messages"), interaction.locale))
        view.add_item(LogsConfigButton("members", labels["members"].split(" ", 1)[-1], "👥", _first("members"), interaction.locale))
        view.add_item(LogsConfigButton("server", labels["server"].split(" ", 1)[-1], "⚙️", _first("server"), interaction.locale))
        view.add_item(LogsConfigButton("leveling", labels["leveling"].split(" ", 1)[-1], "📊", _first("leveling"), interaction.locale))
        view.add_item(LogsConfigButton("voice", labels["voice"].split(" ", 1)[-1], "🔊", _first("voice"), interaction.locale))

        emb = await self.build_embed(interaction.guild, interaction.locale)
        await interaction.response.send_message(embed=emb, view=view, ephemeral=True)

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

        await _avisar("Ocorreu um erro ao executar este comando. A equipe já foi notificada.")
        cmd = interaction.command.name if interaction.command else "?"
        logger.exception(
            "Cog: LogsPanelCog | Cmd: /%s | User: %s | Guild: %s | %s",
            cmd,
            interaction.user.id,
            interaction.guild.id if interaction.guild else "DM",
            original,
        )


async def setup(bot):
    await bot.add_cog(LogsPanelCog(bot))