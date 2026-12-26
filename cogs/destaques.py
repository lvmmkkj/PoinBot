"""Mural de destaques: mensagens com muitas <:y_parceiro:1585486266441662474> vão para um canal e rendem XP ao autor."""
import asyncio
import logging
from weakref import WeakValueDictionary

import discord
from discord.ext import commands

from utils import embeds
from utils.emojis_app import texto_original

logger = logging.getLogger(__name__)

XP_DESTAQUE = 50
ESTRELA = "⭐"


def pode_mostrar(origem, mural) -> bool:
    """Não deixa o mural revelar mensagem de canal que parte de quem vê o mural não pode ver."""
    if isinstance(origem, discord.Thread):
        if origem.is_private():
            return False
        origem = origem.parent
    if origem is None or (origem.is_nsfw() and not mural.is_nsfw()):
        return False
    return not any(
        mural.permissions_for(c).view_channel and not origem.permissions_for(c).view_channel
        for c in mural.guild.roles
    )


class Destaques(commands.Cog):
    def __init__(self, bot):
        self.bot = bot
        self.db = bot.db
        self._travas: WeakValueDictionary[int, asyncio.Lock] = WeakValueDictionary()
        self._na_fila: set[int] = set()

    def _tabela(self):
        return self.bot.supabase.table("starboard_messages")

    @commands.Cog.listener()
    async def on_raw_reaction_add(self, payload: discord.RawReactionActionEvent):
        await self._reagiu(payload)

    @commands.Cog.listener()
    async def on_raw_reaction_remove(self, payload: discord.RawReactionActionEvent):
        await self._reagiu(payload)

    async def _reagiu(self, payload: discord.RawReactionActionEvent):
        if not payload.guild_id or str(payload.emoji) != ESTRELA or payload.message_id in self._na_fila:
            return
        try:
            cfg = await self.db.get_guild_settings(str(payload.guild_id))
            guild = self.bot.get_guild(payload.guild_id)
            mural_id = str(cfg.get("starboard_channel_id") or "")
            if not guild or not mural_id.isdigit() or payload.channel_id == int(mural_id):
                return
            mural, origem = guild.get_channel(int(mural_id)), guild.get_channel_or_thread(payload.channel_id)
            if mural is None or origem is None or not pode_mostrar(origem, mural):
                return
            # Junta várias estrelas seguidas em uma atualização só
            self._na_fila.add(payload.message_id)
            try:
                await asyncio.sleep(3)
            finally:
                self._na_fila.discard(payload.message_id)
            trava = self._travas.setdefault(payload.message_id, asyncio.Lock())
            async with trava:
                await self._atualizar(await origem.fetch_message(payload.message_id), mural, int(cfg.get("starboard_min") or 5))
        except (discord.NotFound, discord.Forbidden):
            pass
        except Exception as e:
            logger.warning("[destaques] guild=%s msg=%s: %s", payload.guild_id, payload.message_id, e)

    async def _atualizar(self, msg: discord.Message, mural: discord.TextChannel, minimo: int) -> None:
        if msg.author.bot:
            return
        reacao = next((r for r in msg.reactions if str(r.emoji) == ESTRELA), None)
        estrelas = 0
        if reacao:
            # Estrela do próprio autor e de bots não conta
            async for u in reacao.users(limit=None if reacao.count <= 200 else 200):
                estrelas += not u.bot and u.id != msg.author.id
            estrelas += max(0, reacao.count - 200)  # shortcut: acima de 200 não confere uma a uma
        mid = str(msg.id)
        res = await self.db._run(lambda: self._tabela().select("*").eq("message_id", mid).execute())
        texto = f"{ESTRELA} **{estrelas}** · {msg.channel.mention}"
        if res.data:
            salvo = res.data[0]
            canal = msg.guild.get_channel(int(salvo["board_channel_id"]))
            if canal and salvo["board_message_id"]:
                await canal.get_partial_message(int(salvo["board_message_id"])).edit(content=texto)
            return
        if estrelas < minimo:
            return

        e = embeds.base("", msg.content, color=0xF1C40F)
        e.set_author(name=msg.author.display_name, icon_url=msg.author.display_avatar.url)
        e.add_field(name="Original", value=f"[Ir para a mensagem]({msg.jump_url})")
        e.timestamp = msg.created_at
        imagem = next(
            (a for a in msg.attachments if (a.content_type or "").startswith("image/") and not a.is_spoiler()), None,
        )
        if imagem:
            e.set_image(url=imagem.url)
        # Grava antes de enviar: se o banco falhar, não publica nem paga em dobro depois
        await self.db._run(lambda: self._tabela().insert({
            "message_id": mid, "guild_id": str(msg.guild.id), "board_channel_id": str(mural.id),
        }).execute())
        try:
            with texto_original():  # mensagem de membro vai como foi escrita
                post = await mural.send(texto, embed=e, allowed_mentions=discord.AllowedMentions.none())
        except discord.HTTPException:
            await self.db._run(lambda: self._tabela().delete().eq("message_id", mid).execute())
            raise
        await self.db._run(
            lambda: self._tabela().update({"board_message_id": str(post.id)}).eq("message_id", mid).execute()
        )
        if not isinstance(msg.author, discord.Member):
            return  # saiu do servidor
        ganho = await self.db.increment_xp(str(msg.guild.id), str(msg.author.id), exp=XP_DESTAQUE, weekly_exp=XP_DESTAQUE)
        if ganho["leveled_up"]:
            self.bot.dispatch(
                "poin_level_up", msg.guild, msg.author, msg.channel, ganho["level"],
                await self.db.get_guild_settings(str(msg.guild.id)),
            )

    # ─── Quem apaga a mensagem também tira do mural ───
    @commands.Cog.listener()
    async def on_raw_message_delete(self, payload: discord.RawMessageDeleteEvent):
        await self._apagadas(payload.guild_id, {payload.message_id})

    @commands.Cog.listener()
    async def on_raw_bulk_message_delete(self, payload: discord.RawBulkMessageDeleteEvent):
        await self._apagadas(payload.guild_id, payload.message_ids)

    async def _apagadas(self, guild_id: int | None, ids: set[int]) -> None:
        if not guild_id:
            return
        try:
            if not (await self.db.get_guild_settings(str(guild_id))).get("starboard_channel_id"):
                return
            res = await self.db._run(
                lambda: self._tabela().select("board_channel_id, board_message_id")
                .in_("message_id", [str(i) for i in ids]).execute()
            )
            guild = self.bot.get_guild(guild_id)
            for r in res.data or []:
                canal = guild and guild.get_channel(int(r["board_channel_id"]))
                if canal and r["board_message_id"]:
                    try:
                        await canal.get_partial_message(int(r["board_message_id"])).delete()
                    except discord.HTTPException:
                        pass
        except Exception as e:
            logger.warning("[destaques] apagar guild=%s: %s", guild_id, e)


async def setup(bot):
    await bot.add_cog(Destaques(bot))
