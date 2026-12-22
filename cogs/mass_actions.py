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
            embed=embeds.warn("Iniciando...", title="Executando"),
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
            embed=embeds.info("Operação cancelada.", title="Cancelado"),
            view=self,
        )
        self.stop()


class MassActions(commands.Cog):
    def __init__(self, bot):
        self.bot = bot

    @app_commands.command(name="massa", description="[Mod] Aplica uma ação em vários membros de uma vez.")
    @app_commands.guild_only()
    @app_commands.describe(
        acao="O que fazer com os membros",
        membros="IDs dos membros, separados por vírgula",
        motivo="Motivo (banir, expulsar e silenciar)",
        minutos="Duração do castigo, de 1 a 40320 (só para silenciar)",
        cargo="Cargo (só para dar ou tirar cargo)",
    )
    @app_commands.choices(acao=[
        app_commands.Choice(name="Banir", value="ban"),
        app_commands.Choice(name="Expulsar", value="kick"),
        app_commands.Choice(name="Silenciar", value="mute"),
        app_commands.Choice(name="Dar cargo", value="role_add"),
        app_commands.Choice(name="Tirar cargo", value="role_remove"),
    ])
    @app_commands.default_permissions(moderate_members=True)
    async def massa(
        self, interaction: discord.Interaction,
        acao: app_commands.Choice[str], membros: str,
        motivo: app_commands.Range[str, 1, 400] = "Não especificado",
        minutos: app_commands.Range[int, 1, MAX_MUTE_MINUTES] | None = None,
        cargo: discord.Role | None = None,
    ):
        assert interaction.guild is not None and isinstance(interaction.user, discord.Member)
        guild, autor = interaction.guild, interaction.user
        tipo = acao.value

        async def erro(texto: str):
            await interaction.response.send_message(embed=embeds.error(texto), ephemeral=True)

        perm = {"ban": "ban_members", "kick": "kick_members", "mute": "moderate_members"}.get(tipo, "manage_roles")
        if not getattr(autor.guild_permissions, perm):
            return await erro("Você não tem permissão para essa ação.")
        if not getattr(guild.me.guild_permissions, perm):
            return await erro("Eu não tenho permissão para essa ação.")

        if tipo in ("ban", "kick", "mute"):
            tribunal = self.bot.get_cog("TribunalCog")
            if tribunal and not await tribunal.pode_punir_direto(autor):
                return await erro("O tribunal está ativo: punições passam por votação. Use **/denunciar**.")

        if tipo == "mute" and not minutos:
            return await erro("Informe **minutos** para silenciar.")
        if tipo.startswith("role_"):
            if cargo is None:
                return await erro("Escolha o **cargo**.")
            if cargo >= guild.me.top_role:
                return await erro("Esse cargo está acima do meu. Mova meu cargo para cima.")
            if autor != guild.owner and cargo >= autor.top_role:
                return await erro("Você não pode gerenciar um cargo maior ou igual ao seu.")

        ids = _parse_ids(membros)
        if not ids:
            return await erro("Nenhum ID válido informado.")

        if tipo.startswith("role_"):
            targets, ignored = [], []
            for uid in ids:
                m = guild.get_member(uid)
                if m is None or m.id == guild.me.id:
                    ignored.append(uid)
                else:
                    targets.append(m)
        else:
            targets, ignored = _filter_targets(guild, ids, autor, guild.me)
        if not targets:
            return await erro("Nenhum membro válido (fora do servidor, você mesmo, o bot ou cargo maior/igual ao seu).")

        verbo = {
            "ban": "banir", "kick": "expulsar", "mute": f"silenciar por {minutos} min",
            "role_add": f"dar o cargo {cargo.mention if cargo else ''} a",
            "role_remove": f"tirar o cargo {cargo.mention if cargo else ''} de",
        }[tipo]
        texto = f"Você vai **{verbo}** **{len(targets)}** membro(s)."
        if not tipo.startswith("role_"):
            texto += f"\n**Motivo:** {motivo}"
        if ignored:
            texto += f"\n-# {len(ignored)} ID(s) ignorado(s)."

        await interaction.response.send_message(
            embed=embeds.warn(texto, title="Confirmar ação em massa"),
            view=ConfirmMassActionView(
                tipo, targets, motivo if not tipo.startswith("role_") else "Cargo em massa",
                duration=minutos, role=cargo, author_id=autor.id,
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