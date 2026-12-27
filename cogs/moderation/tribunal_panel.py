# cogs/moderation/tribunal_panel.py
"""Painel visual de configuração do Tribunal (/tribunal)."""
from __future__ import annotations

import logging
import re

import discord
from discord import app_commands, ui
from discord.app_commands import locale_str
from discord.ext import commands

from cogs.moderation.tribunal import ACOES, MOTIVOS_PADRAO, _fmt_duracao, config_tribunal
from utils import embeds
from utils.checks import is_admin_or_poinmod

logger = logging.getLogger(__name__)


def _slug_id(texto: str) -> str:
    slug = re.sub(r"[^a-z0-9]+", "_", texto.lower()).strip("_")
    return slug[:32] or "motivo"


class ForumSelectView(ui.View):
    def __init__(self, cog: "TribunalPanelCog", panel_message: "discord.Interaction | None"):
        super().__init__(timeout=120)
        self.cog = cog
        self.panel_message = panel_message

        select = ui.ChannelSelect(
            placeholder="Selecione o canal de fórum do tribunal...",
            channel_types=[discord.ChannelType.forum],
            min_values=1,
            max_values=1,
        )
        select.callback = self._on_select
        self.add_item(select)

    async def _on_select(self, interaction: discord.Interaction):
        await interaction.response.defer(ephemeral=True)
        if not interaction.guild:
            return
        canal = self.children[0].values[0]  # type: ignore[attr-defined]
        guild_id = str(interaction.guild.id)
        settings = await self.cog.db.get_guild_settings(guild_id)
        cfg = config_tribunal(settings)
        cfg["forum_channel_id"] = int(canal.id)
        await self.cog.db.upsert_guild_settings(guild_id, {"tribunal_config": cfg})
        await interaction.followup.send(
            embed=embeds.success(f"Fórum do tribunal definido para <#{canal.id}>."),
            ephemeral=True,
        )
        await self.cog.refresh_panel(self.panel_message, interaction.guild)


class RolesSelectView(ui.View):
    def __init__(
        self,
        cog: "TribunalPanelCog",
        campo: str,
        placeholder: str,
        panel_message: "discord.Interaction | None",
    ):
        super().__init__(timeout=120)
        self.cog = cog
        self.campo = campo
        self.panel_message = panel_message

        select = ui.RoleSelect(
            placeholder=placeholder,
            min_values=0,
            max_values=10,
        )
        select.callback = self._on_select
        self.add_item(select)

    async def _on_select(self, interaction: discord.Interaction):
        await interaction.response.defer(ephemeral=True)
        if not interaction.guild:
            return
        role_ids = [int(r.id) for r in self.children[0].values]  # type: ignore[attr-defined]
        guild_id = str(interaction.guild.id)
        settings = await self.cog.db.get_guild_settings(guild_id)
        cfg = config_tribunal(settings)
        cfg[self.campo] = role_ids
        await self.cog.db.upsert_guild_settings(guild_id, {"tribunal_config": cfg})

        mencoes = ", ".join(f"<@&{rid}>" for rid in role_ids) or "`Nenhum cargo`"
        await interaction.followup.send(
            embed=embeds.success(f"Cargos atualizados: {mencoes}"),
            ephemeral=True,
        )
        await self.cog.refresh_panel(self.panel_message, interaction.guild)


class VoteHoursModal(ui.Modal, title="Prazo de Votação do Tribunal"):
    horas = ui.TextInput(
        label="Duração da votação em horas (1 a 168)",
        placeholder="Ex: 24",
        min_length=1,
        max_length=3,
        required=True,
    )

    def __init__(
        self,
        cog: "TribunalPanelCog",
        atual: int,
        panel_message: "discord.Interaction | None",
    ):
        super().__init__()
        self.cog = cog
        self.panel_message = panel_message
        self.horas.default = str(atual)

    async def on_submit(self, interaction: discord.Interaction):
        if not interaction.guild:
            return
        try:
            valor = int(self.horas.value.strip())
        except ValueError:
            return await interaction.response.send_message(
                embed=embeds.error("Digite um número inteiro válido de horas."),
                ephemeral=True,
            )
        if not (1 <= valor <= 168):
            return await interaction.response.send_message(
                embed=embeds.error("O prazo deve ficar entre **1** e **168** horas."),
                ephemeral=True,
            )

        guild_id = str(interaction.guild.id)
        settings = await self.cog.db.get_guild_settings(guild_id)
        cfg = config_tribunal(settings)
        cfg["vote_hours"] = valor
        await self.cog.db.upsert_guild_settings(guild_id, {"tribunal_config": cfg})

        await interaction.response.send_message(
            embed=embeds.success(f"Prazo de votação definido para **{valor}h**."),
            ephemeral=True,
        )
        await self.cog.refresh_panel(self.panel_message, interaction.guild)


class AddReasonModal(ui.Modal, title="Adicionar Motivo de Denúncia"):
    label_input = ui.TextInput(
        label="Nome do motivo",
        placeholder="Ex: Flood em call",
        max_length=80,
        required=True,
    )
    action_input = ui.TextInput(
        label="Ação (warn, timeout, kick, ban)",
        placeholder="timeout",
        max_length=15,
        required=True,
    )
    duration_input = ui.TextInput(
        label="Duração em minutos (só p/ timeout)",
        placeholder="60",
        max_length=6,
        required=False,
    )
    votes_input = ui.TextInput(
        label="Votos necessários (1 a 20)",
        placeholder="2",
        max_length=2,
        required=True,
    )

    def __init__(self, cog: "TribunalPanelCog", panel_message: "discord.Interaction | None"):
        super().__init__()
        self.cog = cog
        self.panel_message = panel_message

    async def on_submit(self, interaction: discord.Interaction):
        if not interaction.guild:
            return
        acao = self.action_input.value.strip().lower()
        if acao not in ACOES:
            return await interaction.response.send_message(
                embed=embeds.error("Ação inválida. Use: `warn`, `timeout`, `kick` ou `ban`."),
                ephemeral=True,
            )
        try:
            votos = int(self.votes_input.value.strip())
            duracao = int((self.duration_input.value or "0").strip() or "0")
        except ValueError:
            return await interaction.response.send_message(
                embed=embeds.error("Votos e duração devem ser números inteiros."),
                ephemeral=True,
            )
        if votos < 2 and acao in ("ban", "kick"):
            return await interaction.response.send_message(
                embed=embeds.error("Expulsar ou banir exige pelo menos **2 votos**: com 1, uma pessoa decide sozinha."),
                ephemeral=True,
            )
        if not (1 <= votos <= 20):
            return await interaction.response.send_message(
                embed=embeds.error("A quantidade de votos deve ser entre **1** e **20**."),
                ephemeral=True,
            )
        if acao == "timeout" and not (1 <= duracao <= 40320):
            return await interaction.response.send_message(
                embed=embeds.error("Duração do timeout deve ser entre **1** e **40320** minutos."),
                ephemeral=True,
            )
        if acao != "timeout":
            duracao = 0

        label = self.label_input.value.strip()
        guild_id = str(interaction.guild.id)
        settings = await self.cog.db.get_guild_settings(guild_id)
        cfg = config_tribunal(settings)

        if len(cfg["reasons"]) >= 25:  # limite das listas do Discord
            return await interaction.response.send_message(
                embed=embeds.error("Limite de **25** motivos. Remova um antes de adicionar outro."),
                ephemeral=True,
            )

        base_id = _slug_id(label)
        ids_existentes = {r["id"] for r in cfg["reasons"]}
        novo_id = base_id
        contador = 2
        while novo_id in ids_existentes:
            novo_id = f"{base_id}_{contador}"
            contador += 1

        cfg["reasons"].append({
            "id": novo_id,
            "label": label,
            "action": acao,
            "duration": duracao,
            "votes": votos,
        })
        await self.cog.db.upsert_guild_settings(guild_id, {"tribunal_config": cfg})

        await interaction.response.send_message(
            embed=embeds.success(f"Motivo **{label}** adicionado (`{ACOES[acao]}` · **{votos}** votos)."),
            ephemeral=True,
        )
        await self.cog.refresh_panel(self.panel_message, interaction.guild)


class RemoveReasonView(ui.View):
    def __init__(
        self,
        cog: "TribunalPanelCog",
        reasons: list[dict],
        panel_message: "discord.Interaction | None",
    ):
        super().__init__(timeout=120)
        self.cog = cog
        self.panel_message = panel_message

        opcoes = [
            discord.SelectOption(
                label=f"{r['label']} ({r['votes']} votos)"[:100],
                value=r["id"],
            )
            for r in reasons[:25]
        ]
        select = ui.Select(placeholder="Escolha um motivo para remover...", options=opcoes)
        select.callback = self._on_select
        self.add_item(select)

    async def _on_select(self, interaction: discord.Interaction):
        await interaction.response.defer(ephemeral=True)
        if not interaction.guild:
            return
        escolhido = self.children[0].values[0]  # type: ignore[attr-defined]
        guild_id = str(interaction.guild.id)
        settings = await self.cog.db.get_guild_settings(guild_id)
        cfg = config_tribunal(settings)

        if len(cfg["reasons"]) <= 1:
            return await interaction.followup.send(
                embed=embeds.warn("Mantenha pelo menos **1** motivo configurado no tribunal."),
                ephemeral=True,
            )

        cfg["reasons"] = [r for r in cfg["reasons"] if r["id"] != escolhido]
        await self.cog.db.upsert_guild_settings(guild_id, {"tribunal_config": cfg})

        await interaction.followup.send(
            embed=embeds.success("Motivo removido com sucesso."),
            ephemeral=True,
        )
        await self.cog.refresh_panel(self.panel_message, interaction.guild)


def _pode_configurar(member) -> bool:
    """O tribunal fiscaliza a staff: só quem gerencia o servidor configura."""
    return isinstance(member, discord.Member) and (
        member.id == member.guild.owner_id
        or member.guild_permissions.administrator
        or member.guild_permissions.manage_guild
    )


class TribunalPanelView(ui.View):
    def __init__(self, cog: "TribunalPanelCog", cfg: dict, origem: discord.Interaction):
        super().__init__(timeout=600)
        self.cog = cog
        self.cfg = cfg
        # Interação do /tribunal: o painel é efêmero e só pode ser editado
        # pelo token dela (vale 15 min).
        self.origem = origem

        toggle_btn = ui.Button(
            label="Desativar Tribunal" if cfg["enabled"] else "Ativar Tribunal",
            emoji="⚖️",
            style=discord.ButtonStyle.danger if cfg["enabled"] else discord.ButtonStyle.success,
            row=0,
        )
        toggle_btn.callback = self._toggle
        self.add_item(toggle_btn)

        forum_btn = ui.Button(label="Fórum", emoji="📌", style=discord.ButtonStyle.secondary, row=0)
        forum_btn.callback = self._set_forum
        self.add_item(forum_btn)

        prazo_btn = ui.Button(label="Prazo (h)", emoji="<:y_tempo:1585488774459039787>", style=discord.ButtonStyle.secondary, row=0)
        prazo_btn.callback = self._set_prazo
        self.add_item(prazo_btn)

        staff_btn = ui.Button(label="Cargos Staff", emoji="<:y_mod:1585486258589802517>", style=discord.ButtonStyle.primary, row=1)
        staff_btn.callback = self._set_staff
        self.add_item(staff_btn)

        sup_btn = ui.Button(label="Cargos Superiores", emoji="<:y_owner:1585486263920754801>", style=discord.ButtonStyle.primary, row=1)
        sup_btn.callback = self._set_superiores
        self.add_item(sup_btn)

        add_reason_btn = ui.Button(label="+ Motivo", emoji="<:y_helper:1585486256023011338>", style=discord.ButtonStyle.success, row=2)
        add_reason_btn.callback = self._add_reason
        self.add_item(add_reason_btn)

        rem_reason_btn = ui.Button(label="- Motivo", emoji="➖", style=discord.ButtonStyle.danger, row=2)
        rem_reason_btn.callback = self._rem_reason
        self.add_item(rem_reason_btn)

        reset_reasons_btn = ui.Button(
            label="Padrão", emoji="🔄", style=discord.ButtonStyle.secondary, row=2,
        )
        reset_reasons_btn.callback = self._reset_reasons
        self.add_item(reset_reasons_btn)

    async def _toggle(self, interaction: discord.Interaction):
        await interaction.response.defer(ephemeral=True)
        if not interaction.guild:
            return
        guild_id = str(interaction.guild.id)
        settings = await self.cog.db.get_guild_settings(guild_id)
        cfg = config_tribunal(settings)
        cfg["enabled"] = not cfg["enabled"]
        await self.cog.db.upsert_guild_settings(guild_id, {"tribunal_config": cfg})

        estado = "ativado" if cfg["enabled"] else "desativado"
        await interaction.followup.send(
            embed=embeds.success(f"Tribunal **{estado}** com sucesso."),
            ephemeral=True,
        )
        await self.cog.refresh_panel(self.origem, interaction.guild)

    async def _set_forum(self, interaction: discord.Interaction):
        await interaction.response.send_message(
            embed=embeds.info("Escolha o canal de fórum onde os casos serão abertos:", title="📌 Fórum do Tribunal"),
            view=ForumSelectView(self.cog, self.origem),
            ephemeral=True,
        )

    async def _set_prazo(self, interaction: discord.Interaction):
        await interaction.response.send_modal(
            VoteHoursModal(self.cog, int(self.cfg.get("vote_hours") or 24), self.origem)
        )

    async def _set_staff(self, interaction: discord.Interaction):
        await interaction.response.send_message(
            embed=embeds.info("Selecione os cargos que podem abrir denúncias e votar:", title="<:y_mod:1585486258589802517> Cargos da Staff"),
            view=RolesSelectView(self.cog, "staff_role_ids", "Selecione cargos da staff...", self.origem),
            ephemeral=True,
        )

    async def _set_superiores(self, interaction: discord.Interaction):
        await interaction.response.send_message(
            embed=embeds.info(
                "Selecione os cargos superiores (podem punir direto mesmo com o tribunal ligado):",
                title="<:y_owner:1585486263920754801> Cargos Superiores",
            ),
            view=RolesSelectView(
                self.cog, "superior_role_ids", "Selecione cargos superiores...", self.origem
            ),
            ephemeral=True,
        )

    async def _add_reason(self, interaction: discord.Interaction):
        await interaction.response.send_modal(AddReasonModal(self.cog, self.origem))

    async def _rem_reason(self, interaction: discord.Interaction):
        if not interaction.guild:
            return
        settings = await self.cog.db.get_guild_settings(str(interaction.guild.id))
        cfg = config_tribunal(settings)
        await interaction.response.send_message(
            embed=embeds.info("Selecione o motivo que deseja remover:", title="➖ Remover Motivo"),
            view=RemoveReasonView(self.cog, cfg["reasons"], self.origem),
            ephemeral=True,
        )

    async def _reset_reasons(self, interaction: discord.Interaction):
        await interaction.response.defer(ephemeral=True)
        if not interaction.guild:
            return
        guild_id = str(interaction.guild.id)
        settings = await self.cog.db.get_guild_settings(guild_id)
        cfg = config_tribunal(settings)
        cfg["reasons"] = [dict(r) for r in MOTIVOS_PADRAO]
        await self.cog.db.upsert_guild_settings(guild_id, {"tribunal_config": cfg})

        await interaction.followup.send(
            embed=embeds.success("Motivos restaurados para o padrão."),
            ephemeral=True,
        )
        await self.cog.refresh_panel(self.origem, interaction.guild)


class TribunalPanelCog(commands.Cog):
    def __init__(self, bot):
        self.bot = bot
        self.db = bot.db

    async def build_embed(self, guild: discord.Guild, cfg: dict | None = None) -> discord.Embed:
        if cfg is None:
            settings = await self.db.get_guild_settings(str(guild.id))
            cfg = config_tribunal(settings)

        forum_str = f"<#{cfg['forum_channel_id']}>" if cfg.get("forum_channel_id") else "`Não definido`"
        staff_str = ", ".join(f"<@&{rid}>" for rid in cfg.get("staff_role_ids") or []) or "`Apenas admins/superiores`"
        sup_str = ", ".join(f"<@&{rid}>" for rid in cfg.get("superior_role_ids") or []) or "`Apenas admins/dono`"

        linhas_motivos = []
        for r in cfg.get("reasons") or []:
            acao_txt = ACOES.get(r["action"], r["action"])
            if r["action"] == "timeout":
                acao_txt += f" ({_fmt_duracao(int(r.get('duration') or 0))})"
            linhas_motivos.append(f"• **{r['label']}** — `{acao_txt}` · **{r['votes']}** voto(s)")

        emb = discord.Embed(
            title="⚖️ Tribunal",
            description="\n".join([
                f"{'🟢 Ligado' if cfg['enabled'] else '🔴 Desligado'} · fórum {forum_str} · prazo de **{cfg.get('vote_hours', 24)}h**",
                f"**Votam:** {staff_str[:1000]}",
                f"**Superiores:** {sup_str[:1000]}",
                f"\n**Motivos**\n{chr(10).join(linhas_motivos)[:1800] or 'Nenhum'}",
            ]),
            color=embeds.SUCCESS if cfg["enabled"] else embeds.NEUTRAL,
        )
        emb.set_footer(text="Poin · Tribunal")
        return emb

    async def refresh_panel(self, origem: discord.Interaction | None, guild: discord.Guild) -> None:
        if not origem:
            return
        try:
            settings = await self.db.get_guild_settings(str(guild.id))
            cfg = config_tribunal(settings)
            await origem.edit_original_response(
                embed=await self.build_embed(guild, cfg), view=TribunalPanelView(self, cfg, origem))
        except Exception as e:
            logger.exception("[tribunal_panel] falha ao atualizar painel guild=%s: %s", guild.id, e)

    @app_commands.command(
        name="tribunal",
        description=locale_str(
            "[Admin] Configura o sistema de tribunal e votação da staff.",
            en="[Admin] Configures the staff tribunal and voting system.",
        ),
    )
    @app_commands.guild_only()
    @app_commands.check(is_admin_or_poinmod)
    async def tribunal_cmd(self, interaction: discord.Interaction):
        if not interaction.guild:
            return await interaction.response.send_message(
                embed=embeds.error("Este comando só pode ser usado em servidores."),
                ephemeral=True,
            )

        if not _pode_configurar(interaction.user):
            return await interaction.response.send_message(
                embed=embeds.error(
                    "O tribunal fiscaliza a própria staff, então só quem tem **Administrador** "
                    "ou **Gerenciar Servidor** pode configurá-lo."),
                ephemeral=True,
            )
        settings = await self.db.get_guild_settings(str(interaction.guild.id))
        cfg = config_tribunal(settings)
        emb = await self.build_embed(interaction.guild, cfg)
        view = TribunalPanelView(self, cfg, interaction)
        await interaction.response.send_message(embed=emb, view=view, ephemeral=True)

    async def cog_app_command_error(self, interaction: discord.Interaction, error: app_commands.AppCommandError):
        original = getattr(error, "original", error)
        msg = "Ocorreu um erro ao executar o comando."
        if isinstance(original, (app_commands.CheckFailure, app_commands.MissingPermissions)):
            msg = "Você não tem permissão para usar este comando."
        elif isinstance(original, app_commands.CommandOnCooldown):
            msg = f"Aguarde {original.retry_after:.1f}s para usar novamente."
        else:
            logger.exception("[tribunal_panel] erro no comando: %s", original)

        try:
            if interaction.response.is_done():
                await interaction.followup.send(embed=embeds.error(msg), ephemeral=True)
            else:
                await interaction.response.send_message(embed=embeds.error(msg), ephemeral=True)
        except discord.HTTPException:
            pass


async def setup(bot):
    await bot.add_cog(TribunalPanelCog(bot))