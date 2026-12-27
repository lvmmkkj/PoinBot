# cogs/moderation/armadilha.py
"""Canal armadilha (honeypot): quem escreve nele é punido. Configurado no painel, aba Mensagens."""
from __future__ import annotations

import logging
from datetime import timedelta

import discord
from discord.ext import commands

from shared import mensagens as msgs
from shared.protecoes import e_da_equipe
from shared.travas import desligados
from utils import embeds

logger = logging.getLogger(__name__)


async def publicar_aviso(canal: discord.TextChannel, cfg: dict) -> None:
    await canal.send(embed=embeds.warn(
        cfg.get("aviso") or msgs.AVISO_PADRAO, title=cfg.get("titulo") or "🪤 Canal armadilha",
    ))


class ArmadilhaCog(commands.Cog):
    def __init__(self, bot):
        self.bot = bot
        self._em_andamento: set[tuple[int, int]] = set()  # spam em rajada: pune uma vez só

    @commands.Cog.listener()
    async def on_message(self, message: discord.Message):
        membro = message.author
        if (not message.guild or membro.bot or message.webhook_id or not isinstance(membro, discord.Member)
                or message.type not in (discord.MessageType.default, discord.MessageType.reply)):
            return
        cfg = await msgs.carregar(self.bot.db, message.guild.id, "armadilha")
        if not cfg.get("on") or str(message.channel.id) != str(cfg.get("canal")):
            return
        if membro.id == message.guild.owner_id or e_da_equipe(membro):
            return
        if "armadilha" in await desligados(self.bot.db, message.guild.id):
            return
        chave = (message.guild.id, membro.id)
        if chave in self._em_andamento:
            return
        self._em_andamento.add(chave)
        try:
            await self._punir(message, membro, cfg)
        finally:
            self._em_andamento.discard(chave)

    async def _punir(self, message: discord.Message, membro: discord.Member, cfg: dict) -> None:
        guild = message.guild
        acao = cfg.get("acao") if cfg.get("acao") in msgs.ACOES_ARMADILHA else "softban"
        motivo = "Escreveu no canal armadilha"
        try:
            await message.delete()
        except discord.HTTPException:
            pass
        if membro.top_role >= guild.me.top_role:
            return logger.warning("[armadilha] cargo acima do bot guild=%s user=%s", guild.id, membro.id)

        if cfg.get("dm_texto"):  # antes de banir: depois não há servidor em comum
            texto = msgs.preencher(cfg["dm_texto"], {
                "usuario": membro.mention, "usuario_nome": str(membro), "servidor": guild.name, "motivo": motivo,
            }, 4000)
            try:
                await membro.send(embed=embeds.warn(texto, title=cfg.get("titulo") or "🪤 Canal armadilha"))
            except discord.HTTPException:
                pass

        log_cog = self.bot.get_cog("LoggingCog")
        tipo = {"softban": "KICK", "kick": "KICK", "ban": "BAN", "timeout": "TIMEOUT"}[acao]
        if log_cog:
            log_cog.marcar_comando(guild.id, membro.id, tipo)
        try:
            if acao == "ban":
                await membro.ban(reason=motivo, delete_message_seconds=3600)
            elif acao == "softban":
                if log_cog:
                    log_cog.marcar_comando(guild.id, membro.id, "BAN")
                    log_cog.marcar_comando(guild.id, membro.id, "UNBAN")
                await membro.ban(reason=motivo, delete_message_seconds=3600)
                await guild.unban(membro, reason="Canal armadilha: só limpar as mensagens")
            elif acao == "kick":
                await membro.kick(reason=motivo)
            else:
                await membro.timeout(timedelta(days=7), reason=motivo)
        except discord.HTTPException as e:
            return logger.warning("[armadilha] não consegui punir guild=%s user=%s: %s", guild.id, membro.id, e)

        if moderacao := self.bot.get_cog("ModeracaoCog"):
            await moderacao._registrar_infracao(
                str(guild.id), str(membro.id), str(self.bot.user.id), tipo, motivo,
            )


async def setup(bot):
    await bot.add_cog(ArmadilhaCog(bot))
