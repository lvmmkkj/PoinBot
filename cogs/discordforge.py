# cogs/discordforge.py
"""Integração com DiscordForge — post de server_count com rate limit seguro.

O DiscordForge limita a **1 request por 5 minutos por bot**.
Este módulo garante:
  • Cooldown local de 310s (5m + 10s de margem contra clock skew).
  • Lock assíncrono pra evitar requests concorrentes.
  • Persistência do último post em disco (resiste a restarts).
  • Retry respeitando `Retry-After` (ou 400s de fallback) em caso de 429.
"""
from __future__ import annotations

import asyncio
import json
import logging
import os
import re
import time
from pathlib import Path

import aiohttp
import discord
from discord.ext import commands, tasks

logger = logging.getLogger(__name__)

API_BASE = "https://discordforge.org/api/v1"
COOLDOWN_SECONDS = 310
DEFAULT_RETRY_AFTER = 400

_STATE_FILE = Path("data") / "discordforge_state.json"


def _load_last_post() -> float:
    """Lê o último timestamp de post do disco. Retorna 0.0 se não existir."""
    try:
        if not _STATE_FILE.exists():
            return 0.0
        with _STATE_FILE.open("r", encoding="utf-8") as f:
            data = json.load(f)
        return float(data.get("last_post", 0.0))
    except Exception as e:
        logger.warning("[DiscordForge] Não conseguiu ler state file: %s", e)
        return 0.0


def _save_last_post(ts: float) -> None:
    """Salva o último timestamp de post no disco (best-effort)."""
    try:
        _STATE_FILE.parent.mkdir(parents=True, exist_ok=True)
        with _STATE_FILE.open("w", encoding="utf-8") as f:
            json.dump({"last_post": ts}, f)
    except Exception as e:
        logger.warning("[DiscordForge] Não conseguiu salvar state file: %s", e)


def _parse_retry_after(resp: aiohttp.ClientResponse, body: dict | None) -> float:
    """Extrai o Retry-After do header ou da mensagem JSON."""
    header = resp.headers.get("Retry-After")
    if header:
        try:
            return max(float(header), DEFAULT_RETRY_AFTER)
        except (TypeError, ValueError):
            pass

    if body:
        msg = str(body.get("message", "")).lower()
        if "req/" in msg:
            try:
                m = re.search(r"req\s*/\s*(\d+)\s*(min|seg|s|m)", msg)
                if m:
                    val = int(m.group(1))
                    unit = m.group(2)
                    seconds = val * 60 if unit.startswith("m") else val
                    return float(seconds + 30)
            except Exception:
                pass

    return float(DEFAULT_RETRY_AFTER)


class DiscordForgeCog(commands.Cog):
    def __init__(self, bot: commands.Bot):
        self.bot = bot
        self.api_key = os.getenv("DISCORDFORGE_API_KEY", "").strip()
        self.api_base = API_BASE

        self._last_post: float = _load_last_post()
        self._lock = asyncio.Lock()
        self._posted_this_session: bool = False

        if self.api_key:
            if self._last_post > 0:
                delta = int(time.time() - self._last_post)
                logger.info(
                    "[DiscordForge] Carregado. Último post há %ss "
                    "(cooldown: %ss).", delta, COOLDOWN_SECONDS,
                )
            self.stats_loop.start()
        else:
            logger.warning(
                "[DiscordForge] DISCORDFORGE_API_KEY não configurada. "
                "Integração desativada.",
            )

    def cog_unload(self):
        self.stats_loop.cancel()

    async def _post_stats(self, server_count: int, *, force: bool = False) -> None:
        if not self.api_key:
            return

        async with self._lock:
            now = time.time()
            elapsed = now - self._last_post

            if not force and elapsed < COOLDOWN_SECONDS:
                return

            try:
                async with aiohttp.ClientSession() as session:
                    async with session.post(
                        f"{self.api_base}/bots/stats",
                        headers={
                            "Content-Type": "application/json",
                            "Authorization": f"Bearer {self.api_key}",
                        },
                        json={"server_count": server_count},
                        timeout=aiohttp.ClientTimeout(total=15),
                    ) as resp:
                        if resp.status in (200, 204):
                            self._last_post = time.time()
                            self._posted_this_session = True
                            _save_last_post(self._last_post)
                            logger.info(
                                "[DiscordForge] Stats postados (server_count=%s).",
                                server_count,
                            )
                            return

                        if resp.status == 429:
                            body = None
                            try:
                                body = await resp.json()
                            except Exception:
                                pass

                            retry_after = _parse_retry_after(resp, body)
                            self._last_post = time.time() + (retry_after - COOLDOWN_SECONDS)
                            _save_last_post(self._last_post)

                            logger.warning(
                                "[DiscordForge] Rate limit (429). "
                                "Próximo post em %ss.", int(retry_after),
                            )
                            return

                        body = (await resp.text())[:300]
                        logger.error("[DiscordForge] HTTP %s: %s", resp.status, body)

            except asyncio.TimeoutError:
                logger.warning("[DiscordForge] Timeout ao postar stats (15s).")
            except Exception as e:
                logger.exception("[DiscordForge] Erro: %s", e)

    @tasks.loop(minutes=6.0)
    async def stats_loop(self):
        await self._post_stats(len(self.bot.guilds))

    @stats_loop.before_loop
    async def before_stats(self):
        await self.bot.wait_until_ready()

        if self._last_post > 0:
            elapsed = time.time() - self._last_post
            if elapsed < COOLDOWN_SECONDS:
                wait = COOLDOWN_SECONDS - elapsed + 5
                logger.info(
                    "[DiscordForge] Aguardando %ss antes de iniciar o loop "
                    "(cooldown residual do restart).", int(wait),
                )
                await asyncio.sleep(wait)

    @commands.Cog.listener()
    async def on_ready(self):
        if self._posted_this_session:
            return
        if not self.bot.is_ready():
            return
        await self._post_stats(len(self.bot.guilds))

    @commands.Cog.listener()
    async def on_guild_join(self, guild: discord.Guild):
        await self._post_stats(len(self.bot.guilds))

    @commands.Cog.listener()
    async def on_guild_remove(self, guild: discord.Guild):
        await self._post_stats(len(self.bot.guilds))


async def setup(bot: commands.Bot):
    await bot.add_cog(DiscordForgeCog(bot))