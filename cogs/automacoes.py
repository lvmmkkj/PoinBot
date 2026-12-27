"""Automações "quando → se → então", montadas no site e executadas aqui."""
from __future__ import annotations

import asyncio
import logging
import random
import time
from datetime import datetime, timezone

import discord
from discord.ext import commands

from cogs.leveling.rewards import _format_template, processar_level_up
from shared import reputacao
from shared.cache import TTLCache
from shared.economy_service import EconomyService
from shared.protecoes import permissoes_graves
from utils.rate_limiter import rate_limiter

logger = logging.getLogger(__name__)

QUANDO = {"mensagem": "Alguém manda uma mensagem", "reacao": "Alguém reage a uma mensagem",
          "entrou": "Alguém entra no servidor", "cargo": "Alguém ganha um cargo",
          "boost": "Alguém impulsiona o servidor",
          "nivel": "Alguém sobe de nível", "voz": "Alguém entra em uma call"}
SE = {"canal": "o canal é", "contem": "a mensagem contém", "emoji": "o emoji é", "nivel": "o nível é pelo menos",
      "rep": "a reputação é pelo menos", "tem_cargo": "tem o cargo", "sem_cargo": "não tem o cargo",
      "conta_dias": "a conta tem pelo menos (dias)", "membro_dias": "está no servidor há (dias)",
      "chance": "com sorte de (%)"}
ENTAO = {"dar_cargo": "Dar o cargo", "tirar_cargo": "Tirar o cargo", "enviar": "Enviar no canal", "dm": "Mandar DM",
         "responder": "Responder a mensagem", "reagir": "Reagir com", "xp": "Dar XP", "moedas": "Dar moedas"}
GRATIS, PREMIUM = 3, 20
MAX_PREMIO = 1000
TETO_DIARIO = 5000  # XP e moedas (cada um) que um membro ganha de automações por dia
POR_MINUTO, DMS_POR_MINUTO = 30, 10  # por servidor


class AutomacoesCog(commands.Cog):
    def __init__(self, bot: commands.Bot) -> None:
        self.bot = bot
        # a memória só poupa o banco; quem manda na espera e no teto é a RPC automacao_reservar
        self._recentes = TTLCache(ttl=60, max_size=50_000)
        self._curtas = TTLCache(ttl=10, max_size=50_000)
        self._ritmo = TTLCache(ttl=120, max_size=50_000)
        self._meus = TTLCache(ttl=30, max_size=10_000)  # cargos que as automações acabaram de dar

    def _cabe(self, guild_id: int, tipo: str, limite: int) -> bool:
        chave = (guild_id, tipo, int(time.monotonic() // 60))
        usados = self._ritmo.get(chave) or 0
        if usados >= limite:
            return False
        self._ritmo.set(chave, usados + 1)
        return True

    async def _reservar(self, membro, regra_id: str, espera: int, xp: int, moedas: int) -> str:
        dados = {"p_guild_id": str(membro.guild.id), "p_user_id": str(membro.id), "p_regra": regra_id,
                 "p_espera": espera, "p_xp": xp, "p_moedas": moedas, "p_teto": TETO_DIARIO}
        res = await asyncio.to_thread(lambda: self.bot.supabase.rpc("automacao_reservar", dados).execute())
        return res.data

    async def _rodar(self, quando: str, membro: discord.Member, *, canal=None, msg=None, emoji: str = "",
                     cargos_novos: set[int] | None = None, nivel: int = 0) -> None:
        if membro.bot:
            return
        try:
            cfg = await self.bot.db.get_guild_settings(str(membro.guild.id))
            regras = [r for r in cfg.get("automacoes") or [] if r.get("on") and r.get("quando") == quando]
            if not regras:
                return
            if len(cfg.get("automacoes")) > GRATIS and not await self.bot.db.is_premium(str(membro.guild.id)):
                regras = [r for r in regras if r in cfg["automacoes"][:GRATIS]]
        except Exception as e:
            logger.warning("[automacoes] sem configuração guild=%s: %s", membro.guild.id, e)
            return
        for regra in regras:
            try:
                if quando == "cargo" and str(regra.get("cargo")) not in {str(i) for i in cargos_novos or ()}:
                    continue
                # prêmio espera 60s por pessoa; o resto, 10s (evita spam e vai e volta de cargo)
                acoes = (regra.get("entao") or [])[:5]
                xp, moedas = (sum(min(int(a["valor"]), MAX_PREMIO) for a in acoes if a["tipo"] == t)
                              for t in ("xp", "moedas"))
                # prêmio espera 60s por pessoa; o resto, 10s
                memoria, espera = (self._recentes, 60) if xp or moedas else (self._curtas, 10)
                chave = (membro.guild.id, regra.get("id"), membro.id)
                if memoria.get(chave) or not await self._passa(regra, membro, canal, msg, emoji):
                    continue
                memoria.set(chave, True)
                if not self._cabe(membro.guild.id, "regra", POR_MINUTO):
                    continue
                # sem resposta do banco a regra não roda
                reserva = await self._reservar(membro, str(regra.get("id")), espera, xp, moedas)
                if reserva == "espera":
                    continue
                for acao in acoes:
                    if reserva != "ok" and acao["tipo"] in ("xp", "moedas"):
                        continue  # teto do dia
                    if acao["tipo"] == "dm" and not self._cabe(membro.guild.id, "dm", DMS_POR_MINUTO):
                        continue
                    await self._fazer(acao, membro, canal, msg, cfg, nivel)
            except Exception as e:
                logger.warning("[automacoes] regra %s guild=%s: %s", regra.get("id"), membro.guild.id, e)

    async def _passa(self, regra: dict, membro, canal, msg, emoji: str) -> bool:
        agora = datetime.now(timezone.utc)
        # as que não consultam o banco vêm primeiro
        for c in sorted(regra.get("se") or [], key=lambda c: c["tipo"] in ("nivel", "rep")):
            tipo, v = c["tipo"], str(c.get("valor") or "")
            if tipo == "canal":
                ok = canal is not None and v in (str(canal.id), str(getattr(canal, "parent_id", "")))
            elif tipo == "contem":
                ok = msg is not None and v.lower() in msg.content.lower()
            elif tipo == "emoji":
                ok = v == emoji
            elif tipo in ("tem_cargo", "sem_cargo"):
                ok = any(str(r.id) == v for r in membro.roles) == (tipo == "tem_cargo")
            elif tipo == "conta_dias":
                ok = (agora - membro.created_at).days >= int(v)
            elif tipo == "membro_dias":
                ok = membro.joined_at is not None and (agora - membro.joined_at).days >= int(v)
            elif tipo == "chance":
                ok = random.randint(1, 100) <= int(v)
            elif tipo == "nivel":
                linha = await self.bot.db.get_user_level(str(membro.guild.id), str(membro.id))
                ok = int((linha or {}).get("level") or 0) >= int(v)
            elif tipo == "rep":
                ok = await asyncio.to_thread(reputacao.total, self.bot.supabase, membro.guild.id, membro.id) >= int(v)
            else:
                ok = False  # condição desconhecida nunca libera a regra
            if not ok:
                return False
        return True

    async def _fazer(self, acao: dict, membro, canal, msg, cfg: dict, nivel: int = 0) -> None:
        tipo, v, guild = acao["tipo"], str(acao.get("valor") or ""), membro.guild
        texto = _format_template(str(acao.get("texto") or ""), membro, guild, nivel)[:2000]
        so_ele = discord.AllowedMentions(everyone=False, roles=False, users=[membro])
        if tipo in ("dar_cargo", "tirar_cargo"):
            cargo = guild.get_role(int(v))
            # o cargo pode ter ganhado poder depois de salvo
            if cargo is None or permissoes_graves(cargo) or cargo >= guild.me.top_role:
                return
            if tipo == "dar_cargo" and cargo not in membro.roles:
                self._meus.set((guild.id, membro.id, cargo.id), True)  # antes: o evento chega rápido
                await membro.add_roles(cargo, reason="Automação do Poin")
            elif tipo == "tirar_cargo" and cargo in membro.roles:
                await membro.remove_roles(cargo, reason="Automação do Poin")
        elif tipo == "enviar":
            destino = guild.get_channel(int(v))
            if destino and texto:
                await rate_limiter.send(destino, content=texto, allowed_mentions=so_ele)
        elif tipo == "dm" and texto:
            try:
                await membro.send(texto, allowed_mentions=so_ele)
            except discord.Forbidden:
                pass  # DM fechada
        elif tipo == "responder" and msg is not None and texto:
            await msg.reply(texto, allowed_mentions=so_ele, mention_author=False)
        elif tipo == "reagir" and msg is not None and v:
            await msg.add_reaction(v)
        elif tipo == "moedas":
            await EconomyService(self.bot).add_balance(
                str(membro.id), str(guild.id), min(int(v), MAX_PREMIO), tipo="automacao")
        elif tipo == "xp":
            xp = min(int(v), MAX_PREMIO)
            r = await self.bot.db.increment_xp(str(guild.id), str(membro.id), exp=xp, weekly_exp=xp)
            onde = canal or guild.system_channel
            if r.get("leveled_up") and onde:
                self._meus.set((guild.id, membro.id, "nivel"), True)  # não dispara "subiu de nível"
                await processar_level_up(self.bot, self.bot.db, guild, membro, onde, r["level"], cfg)

    @commands.Cog.listener()
    async def on_message(self, message: discord.Message):
        if message.guild and isinstance(message.author, discord.Member) and not message.webhook_id:
            await self._rodar("mensagem", message.author, canal=message.channel, msg=message)

    @commands.Cog.listener()
    async def on_raw_reaction_add(self, payload: discord.RawReactionActionEvent):
        if not payload.member or payload.member.bot:
            return
        canal = payload.member.guild.get_channel_or_thread(payload.channel_id)
        if canal is None:
            return
        await self._rodar("reacao", payload.member, canal=canal, emoji=str(payload.emoji),
                          msg=canal.get_partial_message(payload.message_id))

    @commands.Cog.listener()
    async def on_member_join(self, member: discord.Member):
        await self._rodar("entrou", member)

    @commands.Cog.listener()
    async def on_poin_nivel(self, member: discord.Member, canal, nivel: int):
        if not self._meus.get((member.guild.id, member.id, "nivel")):
            await self._rodar("nivel", member, canal=canal, nivel=nivel)

    @commands.Cog.listener()
    async def on_voice_state_update(self, member: discord.Member, antes, depois):
        if antes.channel is None and depois.channel is not None:
            await self._rodar("voz", member, canal=depois.channel)

    @commands.Cog.listener()
    async def on_member_update(self, antes: discord.Member, depois: discord.Member):
        if antes.premium_since is None and depois.premium_since is not None:
            await self._rodar("boost", depois)
        # cargo dado por automação não dispara outra: duas regras não entram em ciclo
        novos = {r.id for r in depois.roles} - {r.id for r in antes.roles}
        novos = {i for i in novos if not self._meus.get((depois.guild.id, depois.id, i))}
        if novos:
            await self._rodar("cargo", depois, cargos_novos=novos)


async def setup(bot: commands.Bot):
    await bot.add_cog(AutomacoesCog(bot))
