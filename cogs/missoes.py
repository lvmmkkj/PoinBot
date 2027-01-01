"""Missões: 3 por dia e 2 por semana, sorteadas por membro e pagas sozinhas ao completar."""
import asyncio
import logging
import random
from datetime import date, datetime, timedelta, timezone

import discord
from discord import app_commands
from discord.ext import commands

from shared import mensagens as msgs
from shared.economy_service import EconomyService, multiplicador
from utils import embeds

logger = logging.getLogger(__name__)

# id: (emoji, descrição, meta)
MISSOES = {
    "mensagens": ("<:y_suporte:1585486277640200262>", "Envie 20 mensagens que valem XP", 20),
    "respostas": ("↩️", "Responda 5 mensagens de outras pessoas", 5),
    "jogos": ("<:y_yin_client:1585486280542920816>", "Vença 2 mini-games (`/jogo`)", 2),
    "trabalho": ("💼", "Use `/trabalhar` 2 vezes", 2),
    "voz": ("🎙️", "Fique 30 minutos em call", 30),
}
POR_DIA = 3
XP_POR_MISSAO = 50
# As semanais usam "s_" no id e valem 5x (moedas e XP)
SEMANAIS = {
    "s_mensagens": ("<:y_suporte:1585486277640200262>", "Envie 150 mensagens que valem XP", 150),
    "s_respostas": ("↩️", "Responda 40 mensagens de outras pessoas", 40),
    "s_jogos": ("<:y_yin_client:1585486280542920816>", "Vença 12 mini-games (`/jogo`)", 12),
    "s_trabalho": ("💼", "Use `/trabalhar` 10 vezes", 10),
    "s_voz": ("🎙️", "Fique 4 horas em call", 240),
}
TODAS = {**MISSOES, **SEMANAIS}
POR_SEMANA = 2
PESO_SEMANAL = 5
BRT = timezone(timedelta(hours=-3))  # Brasília, sem horário de verão desde 2019


def hoje() -> date:
    return datetime.now(BRT).date()


def segunda() -> date:
    """Primeiro dia da semana atual."""
    return hoje() - timedelta(days=hoje().weekday())


def missoes_da_semana(gid: str, uid: str, inicio: date, voz: bool, espera_trabalho: int) -> list[str]:
    ids = missoes_do_dia(gid, uid, inicio, voz, espera_trabalho, semente="semana:")
    return [f"s_{m}" for m in ids[:POR_SEMANA]]


def missoes_do_dia(gid: str, uid: str, dia: date, voz: bool, espera_trabalho: int, semente: str = "") -> list[str]:
    """Sorteio fixo por membro e dia, então não precisa ser salvo."""
    # shortcut: mudar voz/trabalho no meio do dia refaz o sorteio; salvar no banco se isso incomodar
    fora = set()
    if not voz:
        fora.add("voz")
    if espera_trabalho > 8:  # não daria para trabalhar 2x no mesmo dia
        fora.add("trabalho")
    return random.Random(f"{semente}{dia}:{gid}:{uid}").sample([m for m in MISSOES if m not in fora], POR_DIA)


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
        voz, espera = bool(settings.get("voice_enabled")), int(cfg.get("work_cooldown_hours") or 4)
        return missoes_do_dia(gid, uid, hoje(), voz, espera) + missoes_da_semana(gid, uid, segunda(), voz, espera)

    async def _virar_dia(self) -> None:
        self._dia = hoje()
        self._feitas.clear()
        limite = (self._dia - timedelta(days=30)).isoformat()
        await self.db._run(
            lambda: self.bot.supabase.table("user_missions").delete().lt("day", limite).execute()
        )

    async def _avancar(self, membro: discord.Member, canal, missao: str, qtd: int = 1) -> None:
        """Soma o progresso na missão do dia e na semanal do mesmo tipo."""
        await self._avancar_uma(membro, canal, missao, qtd)
        await self._avancar_uma(membro, canal, f"s_{missao}", qtd)

    async def _avancar_uma(self, membro: discord.Member, canal, missao: str, qtd: int) -> None:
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
            semanal = missao in SEMANAIS
            moedas = int(moedas * multiplicador(cfg, membro)) * (PESO_SEMANAL if semanal else 1)
            dia = segunda() if semanal else hoje()
            res = await self.db._run(lambda: self.bot.supabase.rpc("mission_progress", {
                "p_guild_id": gid, "p_user_id": uid, "p_day": dia.isoformat(),
                "p_mission_id": missao, "p_amount": qtd,
                "p_goal": TODAS[missao][2], "p_coins": moedas,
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
        xp = XP_POR_MISSAO * (PESO_SEMANAL if missao in SEMANAIS else 1)
        if canal is not None:
            emoji, texto, _ = TODAS[missao]
            proprio = await msgs.texto(
                self.bot.db, gid, "missao", usuario=membro.mention, missao=texto,
                moedas=f"{moedas:,}", xp=xp, servidor=membro.guild.name,
            )
            try:
                await canal.send(
                    content=membro.mention,
                    embed=embeds.success(
                        proprio or f"{emoji} {texto}\n**+{moedas:,}** {cfg.get('currency_symbol', '<:y_moeda:1585488807715803316>')} · **+{xp} XP**",
                        title="🎯 Missão semanal concluída!" if missao in SEMANAIS else "🎯 Missão concluída!",
                    ),
                    allowed_mentions=discord.AllowedMentions(users=[membro]),
                )
            except discord.HTTPException:
                pass
        ganho = await self.db.increment_xp(gid, uid, exp=xp, weekly_exp=xp)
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
    @app_commands.command(name="missoes", description="[Todos] Veja suas missões do dia e da semana e o progresso de cada uma.")
    @app_commands.guild_only()
    async def missoes(self, interaction: discord.Interaction):
        await interaction.response.defer(ephemeral=True)
        gid, uid = str(interaction.guild_id), str(interaction.user.id)
        try:
            cfg = await self.service.get_config(gid)
            moedas = int(cfg.get("mission_coins") or 0)
            if moedas <= 0:
                return await interaction.followup.send(
                    embed=embeds.warn("As missões estão desligadas neste servidor.\nQuem administra pode ligar no painel do site, em **Economia**."), ephemeral=True,
                )
            moedas = int(moedas * multiplicador(cfg, interaction.user))
            res = await self.db._run(
                lambda: self.bot.supabase.table("user_missions").select("day, mission_id, progress, paid")
                .eq("guild_id", gid).eq("user_id", uid).in_("day", [hoje().isoformat(), segunda().isoformat()]).execute()
            )
            # Na segunda-feira o dia e a semana começam juntos; nos outros dias, as diárias de segunda não valem
            feito = {
                r["mission_id"]: r for r in res.data or []
                if str(r["day"]) == (segunda() if r["mission_id"] in SEMANAIS else hoje()).isoformat()
            }
            linhas, semanais = [], []
            for m in await self._do_dia(gid, uid, cfg):
                emoji, texto, meta = TODAS[m]
                r = feito.get(m) or {}
                (semanais if m in SEMANAIS else linhas).append(
                    f"<:positive:1566274397466009691> ~~{texto}~~" if r.get("paid") else f"{emoji} {texto} `{r.get('progress', 0)}/{meta}`"
                )
        except Exception as e:
            logger.exception("[missoes] /missoes user=%s: %s", uid, e)
            return await interaction.followup.send(
                embed=embeds.error("Não foi possível concluir agora. Tente novamente em instantes."), ephemeral=True,
            )
        vira = datetime.combine(hoje() + timedelta(days=1), datetime.min.time(), BRT)
        vira_semana = datetime.combine(segunda() + timedelta(days=7), datetime.min.time(), BRT)
        await interaction.followup.send(embed=embeds.info(
            "**Hoje**\n" + "\n".join(linhas) + "\n\n**Esta semana** (valem 5x)\n" + "\n".join(semanais)
            + f"\n\n<:y_presente:1585488794344493178> Cada missão do dia vale **{moedas:,}** {cfg.get('currency_symbol', '<:y_moeda:1585488807715803316>')} e **{XP_POR_MISSAO} XP**, pagos na hora."
            + f"\n🔄 Novas missões do dia <t:{int(vira.timestamp())}:R> e da semana <t:{int(vira_semana.timestamp())}:R>.",
            title="🎯 Suas missões",
        ), ephemeral=True)


async def setup(bot):
    await bot.add_cog(Missoes(bot))
