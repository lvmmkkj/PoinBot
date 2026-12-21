"""Missões diárias: 3 por membro, sorteadas por dia, pagas sozinhas ao completar."""
import asyncio
import logging
import random
from datetime import date, datetime, timedelta, timezone

import discord
from discord import app_commands
from discord.ext import commands

from shared.economy_service import EconomyService, multiplicador
from utils import embeds

logger = logging.getLogger(__name__)

# id: (emoji, descrição, meta)
MISSOES = {
    "mensagens": ("💬", "Envie 20 mensagens que valem XP", 20),
    "respostas": ("↩️", "Responda 5 mensagens de outras pessoas", 5),
    "jogos": ("🎮", "Vença 2 mini-games (`/jogo`)", 2),
    "trabalho": ("💼", "Use `/trabalhar` 2 vezes", 2),
    "voz": ("🎙️", "Fique 30 minutos em call", 30),
}
POR_DIA = 3
XP_POR_MISSAO = 50
BRT = timezone(timedelta(hours=-3))  # Brasília, sem horário de verão desde 2019


def hoje() -> date:
    return datetime.now(BRT).date()


def missoes_do_dia(gid: str, uid: str, dia: date, voz: bool, espera_trabalho: int) -> list[str]:
    """Sorteio fixo por membro e dia, então não precisa ser salvo."""
    # shortcut: mudar voz/trabalho no meio do dia refaz o sorteio; salvar no banco se isso incomodar
    fora = set()
    if not voz:
        fora.add("voz")
    if espera_trabalho > 8:  # não daria para trabalhar 2x no mesmo dia
        fora.add("trabalho")
    return random.Random(f"{dia}:{gid}:{uid}").sample([m for m in MISSOES if m not in fora], POR_DIA)


class Missoes(commands.Cog):
    def __init__(self, bot):
        self.bot = bot
        self.db = bot.db
        self.service = EconomyService(bot)
        self._dia: date | None = None
        self._feitas: set[tuple[str, str, str]] = set()  # evita ir ao banco depois de completar
        self._voz: dict[tuple[str, str], int] = {}       # minutos em call ainda não enviados

    async def cog_unload(self):
        # Reinício do bot: salva os minutos de call que ainda não foram ao banco
        pendente, self._voz = self._voz, {}
        tarefas = []
        for (gid, uid), minutos in pendente.items():
            guild = self.bot.get_guild(int(gid))
            if membro := guild and guild.get_member(int(uid)):
                tarefas.append(self._avancar(membro, None, "voz", minutos))
        await asyncio.gather(*tarefas)

    async def _do_dia(self, gid: str, uid: str, cfg: dict) -> list[str]:
        settings = await self.db.get_guild_settings(gid)
        return missoes_do_dia(
            gid, uid, hoje(), bool(settings.get("voice_enabled")), int(cfg.get("work_cooldown_hours") or 4),
        )

    async def _virar_dia(self) -> None:
        self._dia = hoje()
        self._feitas.clear()
        limite = (self._dia - timedelta(days=30)).isoformat()
        await self.db._run(
            lambda: self.bot.supabase.table("user_missions").delete().lt("day", limite).execute()
        )

    async def _avancar(self, membro: discord.Member, canal, missao: str, qtd: int = 1) -> None:
        gid, uid = str(membro.guild.id), str(membro.id)
        try:
            if self._dia != hoje():
                await self._virar_dia()
            if (gid, uid, missao) in self._feitas:
                return
            cfg = await self.service.get_config(gid)
            moedas = int(cfg.get("mission_coins") or 0)
            if moedas <= 0 or missao not in await self._do_dia(gid, uid, cfg):
                return
            moedas = int(moedas * multiplicador(cfg, membro))
            res = await self.db._run(lambda: self.bot.supabase.rpc("mission_progress", {
                "p_guild_id": gid, "p_user_id": uid, "p_day": hoje().isoformat(),
                "p_mission_id": missao, "p_amount": qtd,
                "p_goal": MISSOES[missao][2], "p_coins": moedas,
            }).execute())
            if res.data["done"]:
                self._feitas.add((gid, uid, missao))
            if res.data["completed_now"]:
                await self._premiar(membro, canal, missao, moedas, cfg)
        except Exception as e:
            logger.warning("[missoes] %s user=%s guild=%s: %s", missao, uid, gid, e)

    async def _premiar(self, membro, canal, missao: str, moedas: int, cfg: dict) -> None:
        """As moedas já foram pagas pelo banco; aqui entram o XP e o aviso."""
        gid, uid = str(membro.guild.id), str(membro.id)
        await self.service._track_coins(gid, moedas)
        if canal is not None:
            emoji, texto, _ = MISSOES[missao]
            try:
                await canal.send(
                    content=membro.mention,
                    embed=embeds.success(
                        f"{emoji} {texto}\n**+{moedas:,}** {cfg.get('currency_symbol', '🪙')} · **+{XP_POR_MISSAO} XP**",
                        title="🎯 Missão concluída!",
                    ),
                    allowed_mentions=discord.AllowedMentions(users=[membro]),
                )
            except discord.HTTPException:
                pass
        ganho = await self.db.increment_xp(gid, uid, exp=XP_POR_MISSAO, weekly_exp=XP_POR_MISSAO)
        if ganho["leveled_up"]:
            self.bot.dispatch(
                "poin_level_up", membro.guild, membro, canal, ganho["level"],
                await self.db.get_guild_settings(gid),
            )

    # ─── Gatilhos ───
    @commands.Cog.listener()
    async def on_poin_stats(self, message: discord.Message, row: dict):
        await self._avancar(message.author, message.channel, "mensagens")
        original = message.reference.resolved if message.reference else None
        if isinstance(original, discord.Message) and not original.author.bot and original.author != message.author:
            await self._avancar(message.author, message.channel, "respostas")

    @commands.Cog.listener()
    async def on_poin_minigame_win(self, guild, membro, canal, wins: int):
        await self._avancar(membro, canal, "jogos")

    @commands.Cog.listener()
    async def on_poin_work(self, membro, canal):
        await self._avancar(membro, canal, "trabalho")

    @commands.Cog.listener()
    async def on_poin_voice_tick(self, rows: list[dict], members_map: dict):
        for row in rows:
            chave = (str(row["guild_id"]), str(row["user_id"]))
            self._voz[chave] = self._voz.get(chave, 0) + 1
            membro = members_map.get(chave)
            if self._voz[chave] >= 5 and membro:  # vai ao banco a cada 5 min, não a cada minuto
                await self._avancar(membro, membro.voice and membro.voice.channel, "voz", self._voz.pop(chave))

    # ─── Comando ───
    @app_commands.command(name="missoes", description="Veja as suas 3 missões de hoje e o progresso de cada uma.")
    @app_commands.guild_only()
    async def missoes(self, interaction: discord.Interaction):
        await interaction.response.defer(ephemeral=True)
        gid, uid = str(interaction.guild_id), str(interaction.user.id)
        try:
            cfg = await self.service.get_config(gid)
            moedas = int(cfg.get("mission_coins") or 0)
            if moedas <= 0:
                return await interaction.followup.send(
                    embed=embeds.warn("As missões diárias estão desligadas neste servidor.\nQuem administra pode ligar no painel do site, em **Economia**."), ephemeral=True,
                )
            moedas = int(moedas * multiplicador(cfg, interaction.user))
            res = await self.db._run(
                lambda: self.bot.supabase.table("user_missions").select("mission_id, progress, paid")
                .eq("guild_id", gid).eq("user_id", uid).eq("day", hoje().isoformat()).execute()
            )
            feito = {r["mission_id"]: r for r in res.data or []}
            linhas = []
            for m in await self._do_dia(gid, uid, cfg):
                emoji, texto, meta = MISSOES[m]
                r = feito.get(m) or {}
                linhas.append(
                    f"✅ ~~{texto}~~" if r.get("paid") else f"{emoji} {texto} `{r.get('progress', 0)}/{meta}`"
                )
        except Exception as e:
            logger.exception("[missoes] /missoes user=%s: %s", uid, e)
            return await interaction.followup.send(
                embed=embeds.error("Não foi possível concluir agora. Tente novamente em instantes."), ephemeral=True,
            )
        vira = datetime.combine(hoje() + timedelta(days=1), datetime.min.time(), BRT)
        await interaction.followup.send(embed=embeds.info(
            "\n".join(linhas)
            + f"\n\n🎁 Cada uma vale **{moedas:,}** {cfg.get('currency_symbol', '🪙')} e **{XP_POR_MISSAO} XP**, pagos na hora."
            + f"\n🔄 Novas missões <t:{int(vira.timestamp())}:R>.",
            title="🎯 Missões de hoje",
        ), ephemeral=True)


async def setup(bot):
    await bot.add_cog(Missoes(bot))
