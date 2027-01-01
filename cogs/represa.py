"""Represa da Lontra: o XP que todo mundo ganha na semana vira tora. Encheu a meta, a represa
sobe um andar e quem ajudou ganha moedas; não encheu, a correnteza leva um andar."""
import logging
from datetime import datetime, timedelta, timezone

import discord
from discord import app_commands
from discord.ext import commands

from shared import mensagens as msgs
from shared.supabase_client import buscar_tudo
from utils import embeds

logger = logging.getLogger(__name__)

MIN_AJUDA = 100  # XP na semana para receber o prêmio; igual ao da função close_week no banco


def meta(andar: int) -> int:
    """XP para subir o próximo andar: 5.000, 10.000, 20.000, 35.000... Igual à close_week."""
    return 2500 * (andar * andar + andar + 2)


def inicio_semana() -> datetime:
    """Segunda-feira, 00:00 UTC, o mesmo corte do ranking semanal."""
    agora = datetime.now(timezone.utc)
    return (agora - timedelta(days=agora.weekday())).replace(hour=0, minute=0, second=0, microsecond=0)


def _n(valor: int) -> str:
    return f"{valor:,}".replace(",", ".")


def barra(total: int, alvo: int) -> str:
    cheias = min(10, total * 10 // alvo)
    return "🪵" * cheias + "🌊" * (10 - cheias)


class Represa(commands.Cog):
    def __init__(self, bot):
        self.bot = bot
        self.db = bot.db

    @app_commands.command(name="represa", description="[Todos] A represa que o servidor inteiro constrói junto na semana.")
    @app_commands.guild_only()
    @app_commands.checks.cooldown(1, 10.0)
    async def represa(self, interaction: discord.Interaction):
        gid, uid = str(interaction.guild_id), str(interaction.user.id)
        cfg = await self.db.get_guild_settings(gid)
        premio = int(cfg.get("dam_prize") or 0)
        if not premio:
            return await interaction.response.send_message(embed=embeds.info(
                "A represa está desligada neste servidor. Um admin pode ligar com `/config represa`.",
            ), ephemeral=True)
        await interaction.response.defer()
        linhas = await self.db._run(lambda: buscar_tudo(
            lambda: self.bot.supabase.table("user_levels").select("user_id, weekly_exp")
            .eq("guild_id", gid).gt("weekly_exp", 0).order("weekly_exp", desc=True).order("user_id")
        ))
        andar, total = int(cfg.get("dam_level") or 0), sum(int(r["weekly_exp"]) for r in linhas)
        alvo = meta(andar)
        meu = next((int(r["weekly_exp"]) for r in linhas if r["user_id"] == uid), 0)
        fim = int((inicio_semana() + timedelta(days=7)).timestamp())
        situacao = "**Meta batida!** O andar sobe no fim da semana." if total >= alvo \
            else f"Faltam **{_n(alvo - total)}** de XP."
        minha = f"Você já ajudou com **{_n(meu)}** de XP." if meu >= MIN_AJUDA \
            else f"Você tem **{_n(meu)}** de XP na semana. Com **{MIN_AJUDA}** já entra no prêmio."
        emb = discord.Embed(
            title=f"🦫 Represa da Lontra · {andar}º andar", color=0xF08742,
            description=(
                f"{barra(total, alvo)}\n**{_n(total)}** de **{_n(alvo)}** de XP\n{situacao}\n\n{minha}\n"
                f"Prêmio: **{_n(premio)}** moedas para cada um que ajudar. Termina <t:{fim}:R>."
            ),
        )
        if linhas:
            emb.add_field(name="🪵 Quem mais ajudou", inline=False, value="\n".join(
                f"{m} <@{r['user_id']}> — `{_n(int(r['weekly_exp']))}` XP" for m, r in zip("🥇🥈🥉", linhas)
            ))
        emb.set_image(url=embeds.banner("represa"))
        emb.set_footer(text="Todo XP de chat, jogos e missões vira tora. Se a meta não encher, a represa perde um andar.")
        await interaction.followup.send(embed=emb, allowed_mentions=discord.AllowedMentions.none())

    @commands.Cog.listener()
    async def on_poin_represa(self, r: dict):
        """Uma represa fechada pela close_week: o banco já pagou, aqui só entra o aviso."""
        gid = str(r["guild_id"])
        if r["done"]:
            economia = self.bot.get_cog("EconomyCog")
            if economia:
                await economia.service._track_coins(gid, r["paid"] * r["prize"])
        cfg = await self.db.get_guild_settings(gid)
        guild = self.bot.get_guild(int(gid))
        canal_id = str(cfg.get("announce_channel") or "")
        if not guild or cfg.get("announce_mode") != "canal" or not canal_id.isdigit():
            return  # como na temporada: só onde o servidor escolheu um canal
        canal = guild.get_channel(int(canal_id))
        if canal is None:
            return
        fez = f"Vocês juntaram **{_n(r['total'])}** de **{_n(r['goal'])}** de XP."
        emb = embeds.success(
            f"{fez}\n**{_n(r['paid'])}** pessoas ajudaram e ganharam **{_n(r['prize'])}** moedas cada."
            f"\n\nPróxima meta: **{_n(meta(r['level']))}** de XP.",
            title=f"🦫 A represa chegou ao {r['level']}º andar!",
        ) if r["done"] else embeds.warn(
            f"{fez}\nA correnteza levou um pedaço e ela está no **{r['level']}º andar**."
            f"\n\nMeta desta semana: **{_n(meta(r['level']))}** de XP.",
            title="🌊 A represa não encheu",
        )
        proprio = await msgs.texto(
            self.bot.db, gid, "represa_cheia" if r["done"] else "represa_vazia",
            **msgs.comuns(guild=guild), total=_n(r["total"]), meta=_n(r["goal"]), andar=r["level"],
            **({"pessoas": _n(r["paid"]), "moedas": _n(r["prize"])} if r["done"] else {}),
        )
        if proprio:
            emb.description = proprio
        try:
            await canal.send(embed=emb)
        except discord.HTTPException as e:
            logger.warning("[represa] aviso guild=%s: %s", gid, e)


async def setup(bot):
    await bot.add_cog(Represa(bot))
