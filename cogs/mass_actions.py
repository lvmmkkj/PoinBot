# cogs/mass_actions.py
import logging

import discord
from discord import app_commands
from discord.ext import commands

from shared.mass_actions import MassActionService
from utils import embeds

logger = logging.getLogger(__name__)

MAX_TARGETS = 100
MAX_MUTE_MINUTES = 40320  # 28 dias


def _parse_ids(raw: str) -> list[int]:
    """Parseia IDs separados por vírgula. Ignora entradas inválidas."""
    if not raw:
        return []
    out: list[int] = []
    seen: set[int] = set()
    for part in raw.split(","):
        part = part.strip()
        if not part.isdigit():
            continue
        uid = int(part)
        if uid <= 0 or uid in seen:
            continue
        seen.add(uid)
        out.append(uid)
        if len(out) >= MAX_TARGETS:
            break
    return out


def _filter_targets(
    guild: discord.Guild, ids: list[int],
    actor: discord.Member, bot: discord.Member,
) -> tuple[list[discord.Member], list[int]]:
    """Filtra membros válidos: ignora o bot, o autor, e quem tem cargo maior/igual."""
    targets: list[discord.Member] = []
    ignored: list[int] = []

    for uid in ids:
        member = guild.get_member(uid)
        if member is None:
            ignored.append(uid)
            continue
        if member.id == bot.id:
            ignored.append(uid)
            continue
        if member.id == actor.id:
            ignored.append(uid)
            continue
        if actor != guild.owner and member.top_role >= actor.top_role:
            ignored.append(uid)
            continue
        targets.append(member)

    return targets, ignored


class ConfirmMassActionView(discord.ui.View):
    def __init__(
        self, action: str, targets: list, reason: str,
        duration: int | None = None, role: discord.Role | None = None,
        author_id: int = 0,
    ):
        super().__init__(timeout=60)
        self.action = action
        self.targets = targets
        self.reason = reason
        self.duration = duration
        self.role = role
        self.author_id = author_id
        self._used = False

    async def interaction_check(self, interaction: discord.Interaction) -> bool:
        if interaction.user.id != self.author_id:
            await interaction.response.send_message(
                embed=embeds.error("Este painel não pertence a você."),
                ephemeral=True,
            )
            return False
        return True

    @discord.ui.button(label="Confirmar", style=discord.ButtonStyle.danger)
    async def confirm(self, interaction: discord.Interaction, button: discord.ui.Button):
        if self._used:
            return await interaction.response.send_message(
                embed=embeds.warn("Esta operação já foi iniciada."),
                ephemeral=True,
            )
        self._used = True

        for child in self.children:
            child.disabled = True

        await interaction.response.edit_message(
            embed=embeds.warn("⏳ Iniciando...", title="Executando"),
            view=self,
        )
        try:
            service = MassActionService(interaction.client)
            await service.run_job(
                interaction, self.action, self.targets, self.reason,
                self.duration, self.role,
            )
        except Exception as e:
            logger.exception(
                "Cog: MassActions | Confirm | %s | %s | %s",
                self.action, interaction.user.id, e,
            )
            try:
                await interaction.followup.send(
                    embed=embeds.error("Falha na operação. Tente novamente em instantes."),
                    ephemeral=True,
                )
            except Exception:
                pass
        self.stop()

    @discord.ui.button(label="Cancelar", style=discord.ButtonStyle.secondary)
    async def cancel(self, interaction: discord.Interaction, button: discord.ui.Button):
        if self._used:
            return

        for child in self.children:
            child.disabled = True

        await interaction.response.edit_message(
            embed=embeds.info("❌ Operação cancelada.", title="Cancelado"),
            view=self,
        )
        self.stop()


class MassActions(commands.Cog):
    def __init__(self, bot):
        self.bot = bot

    massa = app_commands.Group(
        name="massa",
        description="Ações de moderação em vários membros de uma vez.",
        guild_only=True,
    )

    @massa.command(
        name="banir",
        description="Bane múltiplos usuários. (IDs separados por vírgula)",
    )
    @app_commands.guild_only()
    @app_commands.describe(membros="IDs dos membros", motivo="Motivo do banimento")
    @app_commands.checks.has_permissions(ban_members=True)
    async def massban(
        self, interaction: discord.Interaction,
        membros: str, motivo: str = "Não especificado",
    ):
        assert interaction.guild is not None

        ids = _parse_ids(membros)
        if not ids:
            return await interaction.response.send_message(
                embed=embeds.error("Nenhum ID válido fornecido."), ephemeral=True,
            )

        targets, ignored = _filter_targets(
            interaction.guild, ids, interaction.user, interaction.guild.me,
        )
        if not targets:
            return await interaction.response.send_message(
                embed=embeds.error(
                    "Nenhum membro válido (o bot não pode punir a si mesmo, "
                    "o autor, ou membros com cargo maior/igual)."
                ),
                ephemeral=True,
            )

        aviso = ""
        if ignored:
            aviso = f"\n\n*⚠️ {len(ignored)} ID(s) ignorado(s) (inválidos, hierarquia, etc).*"

        emb = embeds.warn(
            f"Você está prestes a banir **{len(targets)}** membros.\n\n"
            f"**Motivo:** {motivo}{aviso}",
            title="⚠️ Confirmação de Banimento em Massa",
        )
        await interaction.response.send_message(
            embed=emb,
            view=ConfirmMassActionView(
                "ban", targets, motivo, author_id=interaction.user.id,
            ),
            ephemeral=True,
        )

    @massa.command(
        name="expulsar",
        description="Expulsa múltiplos usuários. (IDs separados por vírgula)",
    )
    @app_commands.guild_only()
    @app_commands.describe(membros="IDs dos membros", motivo="Motivo da expulsão")
    @app_commands.checks.has_permissions(kick_members=True)
    async def masskick(
        self, interaction: discord.Interaction,
        membros: str, motivo: str = "Não especificado",
    ):
        assert interaction.guild is not None

        ids = _parse_ids(membros)
        if not ids:
            return await interaction.response.send_message(
                embed=embeds.error("Nenhum ID válido fornecido."), ephemeral=True,
            )

        targets, ignored = _filter_targets(
            interaction.guild, ids, interaction.user, interaction.guild.me,
        )
        if not targets:
            return await interaction.response.send_message(
                embed=embeds.error("Nenhum membro válido."), ephemeral=True,
            )

        aviso = ""
        if ignored:
            aviso = f"\n\n*⚠️ {len(ignored)} ID(s) ignorado(s).*"

        emb = embeds.warn(
            f"Você está prestes a expulsar **{len(targets)}** membros.\n\n"
            f"**Motivo:** {motivo}{aviso}",
            title="⚠️ Confirmação de Expulsão em Massa",
        )
        await interaction.response.send_message(
            embed=emb,
            view=ConfirmMassActionView(
                "kick", targets, motivo, author_id=interaction.user.id,
            ),
            ephemeral=True,
        )

    @massa.command(
        name="silenciar",
        description="Silencia múltiplos usuários. (IDs separados por vírgula)",
    )
    @app_commands.guild_only()
    @app_commands.describe(
        membros="IDs dos membros", minutos="Duração do castigo (1-40320)",
        motivo="Motivo",
    )
    @app_commands.checks.has_permissions(moderate_members=True)
    async def massmute(
        self, interaction: discord.Interaction,
        membros: str, minutos: int, motivo: str = "Não especificado",
    ):
        assert interaction.guild is not None

        if not (1 <= minutos <= MAX_MUTE_MINUTES):
            return await interaction.response.send_message(
                embed=embeds.error(
                    f"A duração deve estar entre **1** e **{MAX_MUTE_MINUTES}** minutos."
                ),
                ephemeral=True,
            )

        ids = _parse_ids(membros)
        if not ids:
            return await interaction.response.send_message(
                embed=embeds.error("Nenhum ID válido fornecido."), ephemeral=True,
            )

        targets, ignored = _filter_targets(
            interaction.guild, ids, interaction.user, interaction.guild.me,
        )
        if not targets:
            return await interaction.response.send_message(
                embed=embeds.error("Nenhum membro válido."), ephemeral=True,
            )

        aviso = ""
        if ignored:
            aviso = f"\n\n*⚠️ {len(ignored)} ID(s) ignorado(s).*"

        emb = embeds.warn(
            f"Você está prestes a silenciar **{len(targets)}** membros "
            f"por **{minutos}** minutos.\n\n**Motivo:** {motivo}{aviso}",
            title="⚠️ Confirmação de Silenciamento em Massa",
        )
        await interaction.response.send_message(
            embed=emb,
            view=ConfirmMassActionView(
                "mute", targets, motivo, duration=minutos,
                author_id=interaction.user.id,
            ),
            ephemeral=True,
        )

    @massa.command(
        name="cargo",
        description="Adiciona ou remove um cargo de múltiplos usuários.",
    )
    @app_commands.guild_only()
    @app_commands.describe(
        acao="Adicionar ou Remover", cargo="Cargo alvo",
        membros="IDs dos membros",
    )
    @app_commands.choices(acao=[
        app_commands.Choice(name="Adicionar", value="add"),
        app_commands.Choice(name="Remover", value="remove"),
    ])
    @app_commands.checks.has_permissions(manage_roles=True)
    async def massrole(
        self, interaction: discord.Interaction,
        acao: app_commands.Choice[str],
        cargo: discord.Role, membros: str,
    ):
        assert interaction.guild is not None

        if cargo >= interaction.guild.me.top_role:
            return await interaction.response.send_message(
                embed=embeds.error(
                    "O cargo escolhido é maior que o meu na hierarquia. "
                    "Mova meu cargo para cima."
                ),
                ephemeral=True,
            )

        if (
            interaction.user != interaction.guild.owner
            and cargo >= interaction.user.top_role
        ):
            return await interaction.response.send_message(
                embed=embeds.error(
                    "Você não pode gerenciar um cargo maior ou igual ao seu."
                ),
                ephemeral=True,
            )

        ids = _parse_ids(membros)
        if not ids:
            return await interaction.response.send_message(
                embed=embeds.error("Nenhum ID válido fornecido."), ephemeral=True,
            )

        targets = []
        ignored = []
        for uid in ids:
            member = interaction.guild.get_member(uid)
            if member is None or member.id == interaction.guild.me.id:
                ignored.append(uid)
                continue
            targets.append(member)

        if not targets:
            return await interaction.response.send_message(
                embed=embeds.error("Nenhum membro válido."), ephemeral=True,
            )

        is_add = acao.value == "add"
        action_str = "role_add" if is_add else "role_remove"
        acao_txt = "adicionar" if is_add else "remover"

        aviso = ""
        if ignored:
            aviso = f"\n\n*⚠️ {len(ignored)} ID(s) ignorado(s).*"

        emb = embeds.base(
            "⚠️ Confirmação de Cargo em Massa",
            f"Você está prestes a **{acao_txt}** o cargo {cargo.mention} "
            f"de **{len(targets)}** membros.{aviso}",
            color=embeds.PRIMARY,
        )
        await interaction.response.send_message(
            embed=emb,
            view=ConfirmMassActionView(
                action_str, targets, "Mass Role", role=cargo,
                author_id=interaction.user.id,
            ),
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

        if isinstance(original, (app_commands.MissingPermissions, app_commands.CheckFailure)):
            return await _avisar("Você não tem permissão para usar isso.")

        if isinstance(original, app_commands.CommandOnCooldown):
            return await _avisar(f"Comando em cooldown. Tente em {original.retry_after:.1f}s.")

        await _avisar("Ocorreu um erro. A equipe já foi notificada.")
        cmd_name = interaction.command.name if interaction.command else "?"
        logger.exception(
            "Cog: MassActions | Cmd: /%s | %s", cmd_name, original,
        )


async def setup(bot):
    await bot.add_cog(MassActions(bot))