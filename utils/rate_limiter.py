"""Fila de envio por canal para evitar 429 do Discord."""
from __future__ import annotations

import asyncio
from datetime import timedelta
from typing import Any, Optional

import discord

from shared.cache import TTLCache


def _coerce_retry_after(value: Any, default: float = 5.0) -> float:
    """Normaliza retry_after pra float (aceita timedelta e int)."""
    if value is None:
        return default
    if isinstance(value, timedelta):
        return max(0.0, value.total_seconds())
    try:
        return max(0.0, float(value))
    except (TypeError, ValueError):
        return default


class ChannelRateLimiter:
    """Fila de envio por canal — evita 429 em picos de logs, level-up, etc.

    Discord permite ~5 mensagens por 5s por canal. Usamos 1.2s de delay
    entre envios ao mesmo canal. Em caso de 429 residual, respeita o
    retry_after e tenta de novo uma vez.
    """

    def __init__(self, delay_per_channel: float = 1.2) -> None:
        self.delay = delay_per_channel
        # ─── FIX: TTLCache evita memory leak em bot grande ───
        # TTL longo (1h) porque o bot pode levar tempo entre envios no mesmo canal
        self._locks: TTLCache = TTLCache(ttl=3600, max_size=20_000)
        self._last_send: TTLCache = TTLCache(ttl=3600, max_size=20_000)

    def set_delay(self, delay: float) -> None:
        """Ajusta o delay em runtime (útil pra testes ou auto-tune)."""
        self.delay = max(0.0, float(delay))

    def _get_lock(self, channel_id: int) -> asyncio.Lock:
        lock = self._locks.get(channel_id)
        if lock is None:
            lock = asyncio.Lock()
            self._locks.set(channel_id, lock)
        return lock

    async def _throttle(self, channel_id: int) -> None:
        """Espera o delay necessário ANTES de enviar."""
        agora = asyncio.get_running_loop().time()
        ultimo = self._last_send.get(channel_id, 0.0) or 0.0
        proximo = ultimo + self.delay
        esperar = max(0.0, proximo - agora)
        if esperar > 0:
            await asyncio.sleep(esperar)

    def _mark_sent(self, channel_id: int) -> None:
        self._last_send.set(channel_id, asyncio.get_running_loop().time())

    async def _run_send(
        self,
        channel: discord.abc.Messageable,
        content: str | None,
        *,
        embed: discord.Embed | None,
        view: discord.ui.View | None,
        file: discord.File | None,
        allowed_mentions: discord.AllowedMentions | None,
    ) -> Optional[discord.Message]:
        return await channel.send(
            content,
            embed=embed,
            view=view,
            file=file,
            allowed_mentions=allowed_mentions,
        )

    async def send(
        self,
        channel: discord.abc.Messageable,
        content: str | None = None,
        *,
        embed: discord.Embed | None = None,
        view: discord.ui.View | None = None,
        file: discord.File | None = None,
        allowed_mentions: discord.AllowedMentions | None = None,
    ) -> Optional[discord.Message]:
        lock = self._get_lock(channel.id)

        async with lock:
            await self._throttle(channel.id)

            try:
                msg = await self._run_send(
                    channel, content,
                    embed=embed, view=view, file=file,
                    allowed_mentions=allowed_mentions,
                )
                self._mark_sent(channel.id)
                return msg

            except discord.HTTPException as e:
                if getattr(e, "status", None) == 429:
                    # ─── FIX: retry_after pode ser timedelta ───
                    retry_after = _coerce_retry_after(getattr(e, "retry_after", None), 5.0)
                    print(
                        f"[RateLimit] 429 no canal {channel.id} — "
                        f"aguardando {retry_after:.2f}s"
                    )
                    await asyncio.sleep(retry_after)
                    self._mark_sent(channel.id)

                    if file is not None:  # o anexo já foi lido na primeira tentativa
                        file.reset()
                    try:
                        return await self._run_send(
                            channel, content,
                            embed=embed, view=view, file=file,
                            allowed_mentions=allowed_mentions,
                        )
                    except Exception as ex2:
                        print(f"[RateLimit] Falha no retry: {ex2}")
                        return None

                print(f"[RateLimit] Erro HTTP: {e}")
                return None

            except Exception as e:
                print(f"[RateLimit] Erro geral: {e}")
                return None

    async def send_by_id(
        self,
        client: discord.Client,
        channel_id: int,
        content: str | None = None,
        *,
        embed: discord.Embed | None = None,
        view: discord.ui.View | None = None,
        file: discord.File | None = None,
        allowed_mentions: discord.AllowedMentions | None = None,
    ) -> Optional[discord.Message]:
        """Envia pra um canal por ID (útil pra logs sem objeto channel).

        Faz fetch se não estiver em cache.
        """
        try:
            channel = client.get_channel(channel_id)
            if channel is None:
                channel = await client.fetch_channel(channel_id)
        except (discord.NotFound, discord.Forbidden, discord.HTTPException) as e:
            print(f"[RateLimit] Canal {channel_id} inacessível: {e}")
            return None

        if not isinstance(channel, discord.abc.Messageable):
            print(f"[RateLimit] Canal {channel_id} não é Messageable")
            return None

        return await self.send(
            channel, content,
            embed=embed, view=view, file=file,
            allowed_mentions=allowed_mentions,
        )


# Instância global
rate_limiter = ChannelRateLimiter(delay_per_channel=1.2)


__all__ = ["ChannelRateLimiter", "rate_limiter"]