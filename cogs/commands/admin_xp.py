# cogs/commands/admin_xp.py
"""Comandos admin de XP — agrupados em /xp."""
import discord
from discord import app_commands
from discord.ext import commands
import logging

from cogs.config.command_block import _Confirmacao
from cogs.leveling.rewards import entregar_cargos
from shared.constants import level_from_exp, xp_acumulado
from shared.importar_niveis import ErroImportacao, ler_arquivo, ler_mee6, planejar
from shared.supabase_client import buscar_tudo
from utils import embeds
from utils.checks import is_admin_or_poinmod

logger = logging.getLogger(__name__)



MAX_LEVEL = 4_000  # acima de ~4.600 o XP não cabe na coluna usada pelo banco


class ConfirmarImportacao(_Confirmacao):
    def __init__(self, cog: "AdminXP", author_id: int, niveis: dict[str, int]) -> None:
        super().__init__(author_id)
        self.cog, self.niveis = cog, niveis

    @discord.ui.button(label="Importar", emoji="<:y_caixa:1585488828825731133>", style=discord.ButtonStyle.success, row=0)
    async def confirmar(self, interaction: discord.Interaction, _: discord.ui.Button) -> None:
        self.stop()
        await interaction.response.edit_message(embed=embeds.info("Importando..."), view=None)
        try:
            # Relê o XP agora: alguém pode ter ganhado entre a prévia e o clique
            linhas = await self.cog.linhas_importacao(interaction.guild, self.niveis)
            for i in range(0, len(linhas), 500):
                await self.cog.db._run(
                    lambda parte=linhas[i:i + 500]: self.cog.bot.supabase.table("user_levels")
                    .upsert(parte, on_conflict="guild_id,user_id").execute()
                )
        except Exception as e:
            logger.exception("[xp importar] guild=%s: %s", interaction.guild_id, e)
            return await interaction.edit_original_response(embed=embeds.error(
                "A importação parou no meio. Pode repetir: quem já entrou não muda.",
            ))
        await interaction.edit_original_response(embed=embeds.success(
            f"**{len(linhas)}** membros importados. Os cargos de nível estão sendo entregues e podem demorar.",
        ))
        await self.cog.entregar_cargos_importados(interaction.guild, linhas)


class AdminXP(commands.Cog):
    def __init__(self, bot):
        self.bot = bot
        self.db = bot.db

    async def _salvar_xp(self, membro: discord.Member, dados: dict | None, exp: int, nivel: int) -> None:
        """Salva o ajuste da staff sem contar para a temporada e entrega os cargos se subiu."""
        dados = dados or {}
        gid = str(membro.guild.id)
        base = int(dados.get("season_base") or 0) + exp - int(dados.get("exp") or 0)
        await self.db.upsert_user_level(gid, str(membro.id), {"exp": exp, "level": nivel, "season_base": base})
        if nivel > int(dados.get("level") or 0):
            await entregar_cargos(self.db, membro.guild, membro, nivel, await self.db.get_guild_settings(gid))

    async def linhas_importacao(self, guild: discord.Guild, niveis: dict[str, int]) -> list[dict]:
        if not guild.chunked:
            await guild.chunk()
        gid = str(guild.id)
        atuais = await self.db._run(lambda: buscar_tudo(
            lambda: self.bot.supabase.table("user_levels").select("user_id, exp, season_base, prestige")
            .eq("guild_id", gid).order("id")
        ))
        return planejar(niveis, {r["user_id"]: r for r in atuais}, gid, {str(m.id) for m in guild.members if not m.bot})

    async def entregar_cargos_importados(self, guild: discord.Guild, linhas: list[dict]) -> None:
        gid = str(guild.id)
        recompensas = await self.db.get_level_rewards(gid)
        if not recompensas:
            return
        primeiro = min(int(r.get("level_required") or 0) for r in recompensas)
        settings = await self.db.get_guild_settings(gid)
        for linha in linhas:
            membro = guild.get_member(int(linha["user_id"]))
            if membro and linha["level"] >= primeiro:
                await entregar_cargos(self.db, guild, membro, linha["level"], settings)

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
            # O banco recalcula o nível pelo XP a cada ganho: sem ajustar o XP, o nível voltaria
            await self._salvar_xp(membro, await self.db.get_user_level(gid, uid), xp_acumulado(nivel), nivel)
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

            if acao == "adicionar":
                novo_xp = xp_atual + quantidade
            else:
                novo_xp = max(0, xp_atual - quantidade)

            # ─── Calcula novo nível via fórmula fechada ───
            novo_nivel = level_from_exp(novo_xp)

            await self._salvar_xp(membro, dados, novo_xp, novo_nivel)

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

    # ═══════════════════════════════════════════════════════
    # /xp importar
    # ═══════════════════════════════════════════════════════
    @group.command(name="importar", description="[Admin] Traz os níveis do MEE6 ou de um arquivo CSV/JSON.")
    @app_commands.guild_only()
    @app_commands.describe(arquivo="CSV ou JSON com user_id e level (vazio = ranking público do MEE6)")
    @app_commands.checks.cooldown(1, 60.0, key=lambda i: i.guild_id)
    @app_commands.check(is_admin_or_poinmod)
    async def importar(self, interaction: discord.Interaction, arquivo: discord.Attachment | None = None):
        await interaction.response.defer(ephemeral=True)
        ignoradas = 0
        try:
            if arquivo is None:
                niveis = await ler_mee6(interaction.guild_id)
            elif arquivo.size > 5_000_000:
                raise ErroImportacao("O arquivo pode ter no máximo 5 MB.")
            else:
                niveis, ignoradas = ler_arquivo(await arquivo.read())
        except ErroImportacao as e:
            return await interaction.followup.send(embed=embeds.error(str(e)), ephemeral=True)
        linhas = await self.linhas_importacao(interaction.guild, niveis)
        if not linhas:
            return await interaction.followup.send(embed=embeds.info(
                f"Li **{len(niveis)}** pessoas, mas ninguém do servidor tem nível maior lá do que aqui.",
            ), ephemeral=True)
        topo = sorted(linhas, key=lambda r: -r["exp"])[:5]
        texto = (
            f"Li **{len(niveis)}** pessoas e **{len(linhas)}** vão subir de nível no Poin.\n\n"
            + "\n".join(f"<@{r['user_id']}> → nível **{r['level']}**" for r in topo)
            + "\n\nNinguém perde XP. Quem saiu do servidor, já tem nível maior aqui ou subiu de prestígio fica de fora."
        )
        if ignoradas:
            texto += f"\n<:warning:1566274393787731978> {ignoradas} linha(s) do arquivo não foram entendidas."
        await interaction.followup.send(
            embed=embeds.warn(texto, title="<:y_caixa:1585488828825731133> Importar níveis?"),
            view=ConfirmarImportacao(self, interaction.user.id, niveis), ephemeral=True,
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