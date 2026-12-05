# cogs/commands/leaderboard.py
"""Comando /ranking — Ranking de XP do servidor."""
from __future__ import annotations
import logging

import discord
from discord import app_commands, ui
from discord.ext import commands

from utils import components as comp, embeds

logger = logging.getLogger(__name__)



def _fmt_xp(xp: int) -> str:
    """Formata XP com separador de milhar pt-BR (1.234)."""
    return f"{xp:,}".replace(",", "X").replace(".", ",").replace("X", ".")


class LeaderboardCog(commands.Cog):
    def __init__(self, bot):
        self.bot = bot
        self.db = bot.db

    @app_commands.command(
        name="ranking",
        description="Exibe o ranking de XP do servidor (Top 10).",
    )
    @app_commands.guild_only()
    @app_commands.describe(tipo="Escolha o tipo de ranking (Chat, Voz, Semanal, Global)")
    @app_commands.choices(tipo=[
        app_commands.Choice(name="Chat (Geral)", value="chat"),
        app_commands.Choice(name="Voz (Premium)", value="voz"),
        app_commands.Choice(name="Semanal", value="semanal"),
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
            else:
                order_col = "weekly_exp"
                xp_label = "XP Semanal"
                display_label = "Semanal"
            select_cols = f"user_id, {order_col}"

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
            res = await self.db._run(lambda: query.execute())
            data = res.data or []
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
        c.add_item(comp.text(
            f"## 🏆 Ranking — {display_label}\n"
            f"Top 10 membros de **{interaction.guild.name}**."
        ))
        c.add_item(comp.separator())

        medalhas = {1: "🥇", 2: "🥈", 3: "🥉"}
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

            linha = f"`{_fmt_xp(xp)}` {xp_label}"

            if i <= 3:
                top_3_txt.append(f"{medalhas[i]} **{nome}** — {linha}")
            else:
                resto_txt.append(f"**#{i}** {nome} — {linha}")

        if top_3_txt:
            c.add_item(comp.text("### 🏅 Pódio\n" + "\n".join(top_3_txt)))

        if resto_txt:
            c.add_item(comp.separator())
            c.add_item(comp.text("### 📊 Outros colocados\n" + "\n".join(resto_txt)))

        view = ui.LayoutView(timeout=None)
        view.add_item(c)
        await interaction.followup.send(view=view)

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