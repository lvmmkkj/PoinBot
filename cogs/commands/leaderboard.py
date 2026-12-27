# cogs/commands/leaderboard.py
"""Comando /ranking — Ranking de XP do servidor."""
from __future__ import annotations
import logging
from datetime import datetime

import discord
from discord import app_commands, ui
from discord.ext import commands, tasks

from cogs.missoes import BRT, hoje
from shared.ranking import lideres_ativos
from shared.protecoes import permissoes_graves
from utils import components as comp, embeds

logger = logging.getLogger(__name__)



def _fmt_xp(xp: int) -> str:
    """Formata XP com separador de milhar pt-BR (1.234)."""
    return f"{xp:,}".replace(",", "X").replace(".", ",").replace("X", ".")


MEDALHAS = {1: "🥇", 2: "🥈", 3: "🥉"}


def _nome_temporada(season: str) -> str:
    ano, mes = season.split("-")
    return f"{mes}/{ano}"


def _linhas_campeoes(vencedores: list[dict]) -> str:
    return "\n".join(
        f"{MEDALHAS[v['position']]} <@{v['user_id']}> — `{_fmt_xp(int(v['xp']))}` XP" for v in vencedores
    )


class LeaderboardCog(commands.Cog):
    def __init__(self, bot):
        self.bot = bot
        self.db = bot.db
        self.virar_temporada.start()

    def cog_unload(self):
        self.virar_temporada.cancel()

    # ─── Temporadas (uma por mês) ───
    @tasks.loop(hours=1)
    async def virar_temporada(self):
        """No mês novo, o banco guarda o top 3 de cada servidor e zera a temporada, uma vez só."""
        try:
            res = await self.db._run(
                lambda: self.bot.supabase.rpc("season_rollover", {"p_season": f"{hoje():%Y-%m}"}).execute()
            )
        except Exception as e:
            logger.exception("[temporada] virada: %s", e)
            return
        por_servidor: dict[str, list[dict]] = {}
        for v in res.data or []:
            por_servidor.setdefault(v["guild_id"], []).append(v)
        for gid, vencedores in por_servidor.items():
            try:
                await self._premiar_campeoes(gid, vencedores)
            except Exception as e:
                logger.warning("[temporada] prêmio guild=%s: %s", gid, e)
            try:
                await self._anunciar_campeoes(gid, vencedores)
            except Exception as e:
                logger.warning("[temporada] anúncio guild=%s: %s", gid, e)

    @virar_temporada.before_loop
    async def _antes(self):
        await self.bot.wait_until_ready()

    async def _premiar_campeoes(self, gid: str, vencedores: list[dict]) -> None:
        """Emblema no /conquistas e, se o servidor escolheu, o cargo de campeão passa para o novo top 3."""
        ids = {int(v["user_id"]) for v in vencedores}
        if conquistas := self.bot.get_cog("Conquistas"):
            for uid in ids:
                await conquistas.verificar(gid, str(uid), {"podio": 1})
        guild = self.bot.get_guild(int(gid))
        cargo_id = str((await self.db.get_guild_settings(gid)).get("season_role_id") or "")
        cargo = guild.get_role(int(cargo_id)) if guild and cargo_id.isdigit() else None
        if cargo is None:
            return
        for membro in {*cargo.members, *filter(None, map(guild.get_member, ids))}:
            try:
                if membro.id not in ids:
                    await membro.remove_roles(cargo, reason="Nova temporada")
                elif cargo not in membro.roles and not permissoes_graves(cargo):
                    await membro.add_roles(cargo, reason="Top 3 da temporada")
            except discord.HTTPException as e:
                logger.warning("[temporada] cargo guild=%s user=%s: %s", gid, membro.id, e)

    async def _anunciar_campeoes(self, gid: str, vencedores: list[dict]) -> None:
        """Só anuncia onde o servidor escolheu um canal de level up."""
        cfg = await self.db.get_guild_settings(gid)
        guild = self.bot.get_guild(int(gid))
        canal_id = str(cfg.get("announce_channel") or "")
        if not guild or cfg.get("announce_mode") != "canal" or not canal_id.isdigit():
            return
        if canal := guild.get_channel(int(canal_id)):
            await canal.send(
                embed=embeds.success(
                    _linhas_campeoes(vencedores) + "\n\nUma nova temporada começou! Veja em `/ranking tipo:Temporada`.",
                    title=f"🏁 Campeões da temporada {_nome_temporada(vencedores[0]['season'])}",
                ),
                allowed_mentions=discord.AllowedMentions.none(),
            )

    async def _texto_temporada(self, gid: str) -> str:
        """Quando acaba e quem venceu a última."""
        d = hoje()
        fim = datetime(d.year + d.month // 12, d.month % 12 + 1, 1, tzinfo=BRT)
        texto = f"XP ganho neste mês. Termina <t:{int(fim.timestamp())}:R>."
        try:
            res = await self.db._run(
                lambda: self.bot.supabase.table("season_winners").select("season, position, user_id, xp")
                .eq("guild_id", gid).order("season", desc=True).order("position").limit(3).execute()
            )
            ultimos = [v for v in res.data or [] if v["season"] == res.data[0]["season"]]
            if ultimos:
                texto += f"\n\n**Campeões de {_nome_temporada(ultimos[0]['season'])}**\n{_linhas_campeoes(ultimos)}"
        except Exception as e:
            logger.warning("[temporada] campeões guild=%s: %s", gid, e)
        return texto

    @app_commands.command(
        name="ranking",
        description="[Todos] Exibe o ranking de XP do servidor (Top 10).",
    )
    @app_commands.guild_only()
    @app_commands.describe(tipo="Escolha o tipo de ranking (Chat, Voz, Semanal, Temporada, Global)")
    @app_commands.choices(tipo=[
        app_commands.Choice(name="Chat (Geral)", value="chat"),
        app_commands.Choice(name="Voz (Premium)", value="voz"),
        app_commands.Choice(name="Semanal", value="semanal"),
        app_commands.Choice(name="Temporada (mês)", value="temporada"),
        app_commands.Choice(name="Global (Site)", value="global"),
    ])
    async def lideres(
        self, interaction: discord.Interaction,
        tipo: app_commands.Choice[str] = None,
    ):
        if not interaction.guild:
            return
        await interaction.response.defer()

        escolha = tipo.value if tipo else "chat"
        gid = str(interaction.guild.id)

        # ─── Configura fonte/tabela ───
        if escolha == "global":
            table = "global_ranking"
            order_col = "total_xp"
            select_cols = "user_id, total_xp"
            xp_label = "XP Global"
            display_label = "Global (Site)"
        else:
            table = "user_levels"
            if escolha == "chat":
                order_col = "exp"
                xp_label = "XP Chat"
                display_label = "Chat (Geral)"
            elif escolha == "voz":
                order_col = "voice_exp"
                xp_label = "XP Voz"
                display_label = "Voz (Premium)"
            elif escolha == "temporada":
                order_col = "season_exp"
                xp_label = "XP na temporada"
                display_label = f"Temporada {_nome_temporada(f'{hoje():%Y-%m}')}"
            else:
                order_col = "weekly_exp"
                xp_label = "XP Semanal"
                display_label = "Semanal"
            select_cols = f"user_id, prestige, {order_col}"

        # ─── Query ───
        try:
            query = (
                self.bot.supabase.table(table)
                .select(select_cols)
                .order(order_col, desc=True)
                .limit(10)
            )
            if table == "user_levels":
                query = query.eq("guild_id", gid)
            if escolha == "temporada":
                query = query.gt(order_col, 0)
            if escolha == "global":
                pares = await self.db._run(lambda: lideres_ativos(self.bot.supabase, self.bot, 10))
                data = [r for r, _ in pares]
            else:
                data = (await self.db._run(lambda: query.execute())).data or []
        except Exception as e:
            logger.error(f"Cog: Leaderboard | Cmd: /ranking | Guild: {gid}", exc_info=e)
            return await interaction.followup.send(
                embed=embeds.error("Erro ao carregar o ranking."),
                ephemeral=True,
            )

        if not data:
            return await interaction.followup.send(
                embed=embeds.info("Nenhum usuário no ranking ainda."),
                ephemeral=True,
            )

        # ─── Monta LayoutView ───
        c = comp.container(accent=0xF1C40F)
        c.add_item(comp.gallery(embeds.banner("ranking")))
        c.add_item(comp.text(
            f"## <:y_trofeu:1585488801344528384> Ranking — {display_label}\n"
            f"Top 10 membros de **{interaction.guild.name}**."
        ))
        if escolha == "temporada":
            c.add_item(comp.text(await self._texto_temporada(gid)))
        c.add_item(comp.separator())

        top_3_txt = []
        resto_txt = []

        for i, row in enumerate(data, start=1):
            uid = str(row["user_id"])
            xp = int(row[order_col] or 0)

            # ─── Nome (member > fetch_user > fallback) ───
            nome = "Usuário"
            member = interaction.guild.get_member(int(uid))
            if member:
                nome = member.display_name
            else:
                try:
                    user = await self.bot.fetch_user(int(uid))
                    nome = user.name
                except Exception:
                    pass

            nome = discord.utils.escape_markdown(nome)
            if row.get("prestige"):
                nome += f" ⭐{row['prestige']}"
            linha = f"`{_fmt_xp(xp)}` {xp_label}"

            if i <= 3:
                top_3_txt.append(f"{MEDALHAS[i]} **{nome}** — {linha}")
            else:
                resto_txt.append(f"**#{i}** {nome} — {linha}")

        if top_3_txt:
            c.add_item(comp.text("### 🏅 Pódio\n" + "\n".join(top_3_txt)))

        if resto_txt:
            c.add_item(comp.separator())
            c.add_item(comp.text("### <:y_grafico:1585488787985797170> Outros colocados\n" + "\n".join(resto_txt)))

        view = ui.LayoutView(timeout=None)
        view.add_item(c)
        await interaction.followup.send(view=view, allowed_mentions=discord.AllowedMentions.none())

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
        logger.error(f"Cog: Leaderboard | Cmd: /{cmd} | Autor: {interaction.user.id}", exc_info=original)


async def setup(bot):
    await bot.add_cog(LeaderboardCog(bot))