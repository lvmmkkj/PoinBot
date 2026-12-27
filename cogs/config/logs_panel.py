# cogs/config/logs_panel.py
"""Painel visual de configuração de logs."""
import logging

import discord
from discord import app_commands
from discord.app_commands import locale_str
from discord.ext import commands

from utils.checks import is_admin_or_poinmod
from shared.constants import LOG_HERDA
from shared.protecoes import canal_publico
from utils import embeds

logger = logging.getLogger(__name__)

_CAT_MAP: dict[str, list[str]] = {
    "mod": ["mod", "timeout", "mem_ban", "mem_unban"],
    "leveling": ["leveling"],
}
# a categoria grava a chave geral dela e todos os tipos que herdam dela (o site grava tipo a tipo)
for _cat in ("messages", "members", "server", "voice"):
    _tipos = {t: pais for t, pais in LOG_HERDA.items() if pais[-1] == _cat}
    _CAT_MAP[_cat] = list(dict.fromkeys([_cat, *(p for pais in _tipos.values() for p in pais), *_tipos]))


def _cat_labels(lang=None):
    return {
        "mod":      "<:y_mod:1585486258589802517> Moderação",
        "messages": "<:y_editar:1585488781035708517> Mensagens",
        "members":  "<:y_usuario:1585488784206594089> Membros",
        "server":   "<:y_dev:1585486250889056326> Servidor",
        "leveling": "<:y_grafico:1585488787985797170> Níveis",
        "voice":    "<:y_som:1585488837625520163> Voz",
    }


def _get_current_category_channel(logs: dict, tipo: str) -> int | None:
    for k in _CAT_MAP.get(tipo, [tipo]):
        cid = logs.get(k)
        if cid:
            try:
                return int(cid)
            except (ValueError, TypeError):
                continue
    return None


class LogsChannelSelect(discord.ui.ChannelSelect):
    def __init__(
        self,
        tipo: str,
        cat_label: str,
        atual_id: int | None,
        panel_message: discord.Message | None,
        lang=None,
    ):
        self.tipo = tipo
        self.cat_label = cat_label
        self.atual_id = atual_id
        self.panel_message = panel_message
        self.lang = lang

        super().__init__(
            placeholder=f"Digite ou escolha o canal de {cat_label}...",
            channel_types=[discord.ChannelType.text, discord.ChannelType.news],
            min_values=1,
            max_values=1,
        )

    async def callback(self, interaction: discord.Interaction):
        cog: "LogsPanelCog | None" = interaction.client.get_cog("LogsPanelCog")  # type: ignore[assignment]
        if not cog or not interaction.guild:
            return await interaction.response.send_message(
                embed=embeds.error("Erro: contexto inválido."),
                ephemeral=True,
            )

        selected_ref = self.values[0]
        channel = interaction.guild.get_channel(selected_ref.id)
        if channel is None:
            try:
                channel = await interaction.guild.fetch_channel(selected_ref.id)
            except discord.HTTPException:
                channel = None

        if channel is None:
            return await interaction.response.send_message(
                embed=embeds.error("Não foi possível acessar o canal selecionado."),
                ephemeral=True,
            )

        me = interaction.guild.me
        if me is not None and hasattr(channel, "permissions_for"):
            perms = channel.permissions_for(me)
            if not perms.view_channel or not perms.send_messages:
                return await interaction.response.send_message(
                    embed=embeds.warn(
                        f"O bot precisa das permissões **Ver Canal** e **Enviar Mensagens** em <#{channel.id}>."
                    ),
                    ephemeral=True,
                )

        gid = str(interaction.guild.id)
        cfg = await cog.db.get_guild_settings(gid)
        logs = dict(cfg.get("log_channels") or {})

        chaves = _CAT_MAP.get(self.tipo, [self.tipo])
        for k in chaves:
            logs[k] = channel.id

        await cog.db.upsert_guild_settings(gid, {"log_channels": logs})

        texto = f"Canal de logs de **{self.cat_label}** configurado para <#{channel.id}>."
        if canal_publico(channel):
            texto += "\n⚠️ **Todo mundo vê esse canal**, inclusive mensagens apagadas. Deixe só para a equipe."
        await cog.voltar_ao_painel(interaction, self.lang, aviso=texto)


class DisableCategoryButton(discord.ui.Button):
    def __init__(
        self,
        tipo: str,
        cat_label: str,
        panel_message: discord.Message | None,
        lang=None,
    ):
        super().__init__(
            label="Desativar categoria",
            emoji="<:negative:1566274395603738634>",
            style=discord.ButtonStyle.danger,
        )
        self.tipo = tipo
        self.cat_label = cat_label
        self.panel_message = panel_message
        self.lang = lang

    async def callback(self, interaction: discord.Interaction):
        cog: "LogsPanelCog | None" = interaction.client.get_cog("LogsPanelCog")  # type: ignore[assignment]
        if not cog or not interaction.guild:
            return await interaction.response.send_message(
                embed=embeds.error("Erro: contexto inválido."),
                ephemeral=True,
            )

        gid = str(interaction.guild.id)
        cfg = await cog.db.get_guild_settings(gid)
        logs = dict(cfg.get("log_channels") or {})

        chaves = _CAT_MAP.get(self.tipo, [self.tipo])
        for k in chaves:
            logs.pop(k, None)

        await cog.db.upsert_guild_settings(gid, {"log_channels": logs})
        await cog.voltar_ao_painel(interaction, self.lang, aviso=f"Os logs de **{self.cat_label}** foram desativados.")


class VoltarPainelButton(discord.ui.Button):
    def __init__(self, lang=None):
        super().__init__(label="Voltar", emoji="◀️", style=discord.ButtonStyle.secondary)
        self.lang = lang

    async def callback(self, interaction: discord.Interaction):
        cog: "LogsPanelCog | None" = interaction.client.get_cog("LogsPanelCog")  # type: ignore[assignment]
        if cog and interaction.guild:
            await cog.voltar_ao_painel(interaction, self.lang)


class LogsChannelPickerView(discord.ui.View):
    def __init__(
        self,
        tipo: str,
        cat_label: str,
        atual_id: int | None,
        panel_message: discord.Message | None,
        lang=None,
    ):
        super().__init__(timeout=120)
        self.add_item(
            LogsChannelSelect(
                tipo=tipo,
                cat_label=cat_label,
                atual_id=atual_id,
                panel_message=panel_message,
                lang=lang,
            )
        )
        self.add_item(
            DisableCategoryButton(
                tipo=tipo,
                cat_label=cat_label,
                panel_message=panel_message,
                lang=lang,
            )
        )
        self.add_item(VoltarPainelButton(lang))


class LogsConfigButton(discord.ui.Button):
    def __init__(
        self,
        tipo: str,
        label: str,
        emoji: str,
        atual_id: int | None,
        lang=None,
    ):
        style = (
            discord.ButtonStyle.success if atual_id
            else discord.ButtonStyle.secondary
        )
        super().__init__(label=label, emoji=emoji, style=style)
        self.tipo = tipo
        self.label_text = label
        self.atual_id = atual_id
        self.lang = lang

    async def callback(self, interaction: discord.Interaction):
        if not interaction.guild:
            return await interaction.response.send_message(
                embed=embeds.error("Só em servidores."),
                ephemeral=True,
            )

        atual_info = f"<#{self.atual_id}>" if self.atual_id else "`Desativado`"
        view_temp = LogsChannelPickerView(
            tipo=self.tipo,
            cat_label=self.label_text,
            atual_id=self.atual_id,
            panel_message=interaction.message,
            lang=self.lang,
        )
        # Abre o seletor na própria mensagem do painel (ela é efêmera e só
        # pode ser editada respondendo à interação).
        await interaction.response.edit_message(
            embed=embeds.info(
                f"Selecione ou digite o nome do canal para **{self.label_text}**.\n"
                f"Canal atual: {atual_info}",
                title="📋 Configuração de Canal",
            ),
            view=view_temp,
        )


class LogsPanelView(discord.ui.View):
    def __init__(self, guild: discord.Guild, logs: dict, lang=None):
        super().__init__(timeout=180)
        labels = _cat_labels(lang)

        categories = [
            ("mod", "<:y_mod:1585486258589802517>"),
            ("messages", "<:y_editar:1585488781035708517>"),
            ("members", "<:y_usuario:1585488784206594089>"),
            ("server", "<:y_dev:1585486250889056326>"),
            ("leveling", "<:y_grafico:1585488787985797170>"),
            ("voice", "<:y_som:1585488837625520163>"),
        ]
        for cat_key, emoji in categories:
            clean_label = labels[cat_key].split(" ", 1)[-1]
            self.add_item(
                LogsConfigButton(
                    tipo=cat_key,
                    label=clean_label,
                    emoji=emoji,
                    atual_id=_get_current_category_channel(logs, cat_key),
                    lang=lang,
                )
            )


class LogsPanelCog(commands.Cog):
    def __init__(self, bot):
        self.bot = bot
        self.db = bot.db

    async def build_embed(self, guild: discord.Guild, logs: dict | None = None, lang=None) -> discord.Embed:
        if logs is None:
            cfg = await self.db.get_guild_settings(str(guild.id))
            logs = cfg.get("log_channels") or {}
        labels = _cat_labels(lang)
        o_que = {
            "mod": "Banimentos, expulsões e silenciamentos",
            "messages": "Mensagens apagadas, editadas e enquetes",
            "members": "Entradas, saídas e mudanças de perfil",
            "server": "Canais, cargos, emojis, convites, tópicos e eventos",
            "leveling": "Subidas de nível",
            "voice": "Entradas e saídas de call",
        }
        ativas = sum(1 for c in o_que if _get_current_category_channel(logs, c))
        emb = embeds.base(
            "<:y_docs:1585486252973625426> Logs do servidor",
            f"**{ativas} de {len(o_que)}** categorias ligadas.\nClique em um botão abaixo para escolher o canal ou desligar.",
        )
        for cat, texto in o_que.items():
            canal = _get_current_category_channel(logs, cat)
            estado = f"<:positive:1566274397466009691> <#{canal}>" if canal else "<:negative:1566274395603738634> Desligado"
            emb.add_field(name=labels[cat], value=f"{texto}\n{estado}", inline=True)
        if guild.me and not guild.me.guild_permissions.view_audit_log:
            emb.description += "\n⚠️ Me dê **Ver registro de auditoria**: sem isso os logs de servidor não chegam."
        if guild.icon:
            emb.set_thumbnail(url=guild.icon.url)
        return emb

    async def voltar_ao_painel(self, interaction: discord.Interaction, lang=None, aviso: str | None = None) -> None:
        """Mostra o painel atualizado na mesma mensagem (e o aviso, se houver)."""
        cfg = await self.db.get_guild_settings(str(interaction.guild.id))
        logs = cfg.get("log_channels") or {}
        emb = await self.build_embed(interaction.guild, logs=logs, lang=lang)
        if aviso:
            emb.description = f"<:positive:1566274397466009691> {aviso}\n\n{emb.description}"
        await interaction.response.edit_message(embed=emb, view=LogsPanelView(interaction.guild, logs=logs, lang=lang))

    async def refresh_panel_message(
        self,
        panel_message: discord.Message | None,
        guild: discord.Guild,
        lang=None,
    ) -> None:
        if not panel_message:
            return
        try:
            cfg = await self.db.get_guild_settings(str(guild.id))
            logs = cfg.get("log_channels") or {}
            emb = await self.build_embed(guild, logs=logs, lang=lang)
            view = LogsPanelView(guild, logs=logs, lang=lang)
            await panel_message.edit(embed=emb, view=view)
        except Exception as e:
            logger.exception(
                "LogsPanelCog.refresh_panel_message | edit falhou guild=%s: %s",
                guild.id,
                e,
            )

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

        view = LogsPanelView(interaction.guild, logs=logs, lang=interaction.locale)
        emb = await self.build_embed(interaction.guild, logs=logs, lang=interaction.locale)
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