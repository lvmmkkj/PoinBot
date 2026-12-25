# cogs/afk.py
"""Sistema AFK com cache em memória e interface V2."""
import asyncio
import logging
import time

import discord
from discord import app_commands, ui
from discord.ext import commands

from cogs.fun import _barrado_pelo_automod, _limpar
from shared.cache import afk_cache, TTLCache
from utils import components as comp, embeds

logger = logging.getLogger(__name__)

_not_afk_cache: TTLCache = TTLCache(ttl=30, max_size=50_000)
_user_locks: TTLCache = TTLCache(ttl=60, max_size=10_000)
_aviso_cooldown: TTLCache = TTLCache(ttl=30, max_size=20_000)


def _get_lock(user_id: str) -> asyncio.Lock:
    lock = _user_locks.get(user_id)
    if lock is None:
        lock = asyncio.Lock()
        _user_locks.set(user_id, lock)
    return lock


def formatar_tempo(segundos: int) -> str:
    segundos = max(0, int(segundos))
    h, resto = divmod(segundos, 3600)
    m, s = divmod(resto, 60)
    partes = []
    if h:
        partes.append(f"{h}h")
    if m or h:
        partes.append(f"{m}m")
    partes.append(f"{s}s")
    return " ".join(partes)


class AFKCog(commands.Cog):
    def __init__(self, bot):
        self.bot = bot
        self.db = bot.db

    @app_commands.command(name="afk", description="[Todos] Entra ou sai do modo AFK.")
    @app_commands.describe(
        motivo="Motivo do AFK",
        todos_os_servidores="Aplicar em todos os servidores do bot",
    )
    async def afk(
        self, interaction: discord.Interaction,
        motivo: str = "Ausente", todos_os_servidores: bool = False,
    ):
        user_id = str(interaction.user.id)
        if interaction.guild is None and not todos_os_servidores:
            return await interaction.response.send_message(
                embed=embeds.error(
                    "Você só pode usar este comando em servidores, "
                    "a menos que marque `todos_os_servidores:True`."
                ),
                ephemeral=True,
            )

        motivo = (motivo or "Ausente").strip()[:500] or "Ausente"
        # o bot repete o motivo no chat: vale o filtro de palavras do AutoMod
        if await _barrado_pelo_automod(interaction, motivo):
            return

        await interaction.response.defer(ephemeral=True)

        guild_id = "global" if todos_os_servidores else (
            str(interaction.guild.id) if interaction.guild else None
        )
        if not guild_id:
            return await interaction.followup.send(
                embed=embeds.error("Não foi possível identificar o servidor."),
                ephemeral=True,
            )

        try:
            registros = await self.db.get_afk(user_id)
        except Exception as e:
            logger.exception("[AFK] get_afk falhou user=%s: %s", user_id, e)
            return await interaction.followup.send(
                embed=embeds.error("Ocorreu um erro ao verificar seu status AFK."),
            )

        if registros:
            mais_antigo = min(
                registros, key=lambda r: r.get("timestamp", 0),
            )
            for reg in registros:
                try:
                    await self.db.remove_afk(user_id, reg["guild_id"])
                    afk_cache.invalidate(f"afk:{user_id}:{reg['guild_id']}")
                except Exception:
                    pass
            afk_cache.invalidate(f"afk:{user_id}:global")
            if interaction.guild:
                afk_cache.invalidate(f"afk:{user_id}:{interaction.guild.id}")
            _not_afk_cache.invalidate_prefix(f"{user_id}:")

            tempo = int(time.time() - mais_antigo.get("timestamp", time.time()))

            c = comp.container(accent=embeds.SUCCESS)
            c.add_item(comp.section(
                f"## 👋 Bem-vindo de volta!\n"
                f"Você ficou ausente por **{formatar_tempo(tempo)}**.",
                accessory=comp.thumb(interaction.user.display_avatar.url),
            ))
            view = ui.LayoutView()
            view.add_item(c)
            return await interaction.followup.send(view=view)

        ts = time.time()
        try:
            await self.db.set_afk(user_id, guild_id, motivo, ts)
        except Exception as e:
            logger.exception("[AFK] set_afk falhou user=%s: %s", user_id, e)
            return await interaction.followup.send(
                embed=embeds.error("Ocorreu um erro ao ativar o AFK."),
            )

        afk_cache.set(
            f"afk:{user_id}:{guild_id}",
            {"guild_id": guild_id, "motivo": motivo, "timestamp": ts},
        )
        _not_afk_cache.invalidate_prefix(f"{user_id}:")

        escopo = (
            "em **todos** os servidores" if todos_os_servidores
            else "neste servidor"
        )

        c = comp.container(accent=embeds.WARN)
        c.add_item(comp.section(
            f"## 💤 Modo Ausente Ativado\n"
            f"Você foi marcado como ausente {escopo}.\n\n"
            f"**Motivo:** {motivo}",
            accessory=comp.thumb(interaction.user.display_avatar.url),
        ))
        view = ui.LayoutView()
        view.add_item(c)
        await interaction.followup.send(view=view)

    # ═══════════════════════════════════════════════════════
    # Listeners
    # ═══════════════════════════════════════════════════════
    @staticmethod
    def _nk(user_id: str, guild_id: str) -> str:
        """Chave do cache negativo ("não está AFK") — por usuário E servidor."""
        return f"{user_id}:{guild_id}"

    async def _buscar_afk(self, user_id: str, guild_id: str) -> list[dict] | None:
        """Retorna os registros AFK relevantes (local + global) ou None."""
        if _not_afk_cache.get(self._nk(user_id, guild_id)):
            return None

        relevantes = [
            d for d in (
                afk_cache.get(f"afk:{user_id}:{guild_id}"),
                afk_cache.get(f"afk:{user_id}:global"),
            ) if d
        ]
        if relevantes:
            return relevantes

        try:
            registros = await self.db.get_afk(user_id)
        except Exception as e:
            logger.warning("[AFK] erro get_afk user=%s: %s", user_id, e)
            return None

        relevantes = [r for r in registros if r.get("guild_id") in (guild_id, "global")]
        if not relevantes:
            _not_afk_cache.set(self._nk(user_id, guild_id), True)
            return None
        for r in relevantes:
            afk_cache.set(f"afk:{user_id}:{r['guild_id']}", r)
        return relevantes

    @commands.Cog.listener()
    async def on_message(self, message: discord.Message):
        if message.author.bot or not message.guild:
            return
        user_id = str(message.author.id)
        guild_id = str(message.guild.id)

        lock = _get_lock(user_id)
        async with lock:
            await self._remover_afk_por_mensagem(message, user_id, guild_id)

        avisados = 0
        for mencionado in message.mentions:
            if mencionado.bot or mencionado.id == message.author.id:
                continue
            if avisados >= 3:  # evita paredão de avisos em mensagens com muitas menções
                break
            if await self._avisar_afk(mencionado, message, guild_id):
                avisados += 1

    async def _remover_afk_por_mensagem(
        self, message, user_id: str, guild_id: str,
    ) -> bool:
        registros = await self._buscar_afk(user_id, guild_id)
        if not registros:
            return False

        for reg in registros:
            gid = reg.get("guild_id")
            try:
                await self.db.remove_afk(user_id, gid)
            except Exception as e:
                logger.warning("[AFK] erro remove_afk user=%s guild=%s: %s", user_id, gid, e)
            afk_cache.invalidate(f"afk:{user_id}:{gid}")

        # Global removido → usuário não está mais AFK em nenhum servidor
        if any(r.get("guild_id") == "global" for r in registros):
            _not_afk_cache.invalidate_prefix(f"{user_id}:")
        _not_afk_cache.set(self._nk(user_id, guild_id), True)

        inicio = min(float(r.get("timestamp") or time.time()) for r in registros)
        tempo = int(time.time() - inicio)
        try:
            await message.channel.send(
                embed=embeds.success(
                    f"👋 Bem-vindo de volta, {message.author.mention}! "
                    f"Ficou ausente por **{formatar_tempo(tempo)}**."
                ),
                delete_after=15,
            )
        except (discord.Forbidden, discord.HTTPException, AttributeError):
            pass
        return True

    async def _avisar_afk(self, mencionado, message, guild_id: str) -> bool:
        user_id = str(mencionado.id)

        # Anti-flood: no máximo 1 aviso por usuário AFK a cada 30s por canal
        chave_cd = f"afkwarn:{message.channel.id}:{user_id}"
        if _aviso_cooldown.get(chave_cd):
            return False

        registros = await self._buscar_afk(user_id, guild_id)
        if not registros:
            return False
        dados = registros[0]

        _aviso_cooldown.set(chave_cd, True)
        tempo = int(time.time() - float(dados.get("timestamp") or time.time()))
        # sem link (nem mascarado) na voz do bot; vale também para registros antigos
        motivo = _limpar(dados.get("motivo") or "Ausente", 500)
        try:
            await message.channel.send(
                embed=embeds.info(
                    f"💤 **{discord.utils.escape_markdown(mencionado.display_name)}** "
                    f"está ausente no momento.\n"
                    f"**Motivo:** {motivo}\n"
                    f"**Há:** {formatar_tempo(tempo)}"
                ),
                delete_after=10,
            )
        except (discord.Forbidden, discord.HTTPException, AttributeError):
            return False
        return True

    async def cog_app_command_error(self, interaction, error):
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
            return await _avisar("Sem permissão.")
        # Erros inesperados: o handler global (bot/errors.py) loga e reporta.
        await _avisar("Ocorreu um erro inesperado. Tente novamente em instantes.")


async def setup(bot):
    await bot.add_cog(AFKCog(bot))