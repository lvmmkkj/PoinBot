"""Envio por webhook do Discord. As URLs ficam só no .env (nunca no código)."""
from __future__ import annotations

import logging
import os

import aiohttp
import discord

logger = logging.getLogger(__name__)

# Webhooks apagadas no Discord: não tenta de novo até reiniciar
_mortas: set[str] = set()


async def enviar_webhook(variavel: str, **kwargs) -> bool:
    """Envia para a webhook da variável de ambiente. False se não houver ou falhar."""
    url = (os.getenv(variavel) or "").strip()
    if not url or url in _mortas:
        return False
    kwargs.setdefault("allowed_mentions", discord.AllowedMentions.none())
    try:
        async with aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=10)) as sessao:
            await discord.Webhook.from_url(url, session=sessao).send(**kwargs)
        return True
    except discord.NotFound:
        _mortas.add(url)
        logger.warning("[webhook] %s foi apagada no Discord; usando o canal reserva", variavel)
        return False
    except Exception as e:  # a URL contém o token: registra só o tipo do erro
        logger.warning("[webhook] falha em %s: %s", variavel, type(e).__name__)
        return False
