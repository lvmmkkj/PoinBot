"""Webhook apagada no Discord: avisa uma vez e não tenta de novo."""
import asyncio
import os
from unittest.mock import AsyncMock, MagicMock, patch

import discord

from shared.webhook import enviar_webhook


async def main():
    os.environ["X_WEBHOOK_URL"] = "https://discord.com/api/webhooks/1/abc"
    enviar = AsyncMock(side_effect=discord.NotFound(MagicMock(status=404, reason=""), "Unknown Webhook"))
    with patch("discord.Webhook.from_url", return_value=MagicMock(send=enviar)):
        assert not await enviar_webhook("X_WEBHOOK_URL", content="a")
        assert not await enviar_webhook("X_WEBHOOK_URL", content="b")
        assert enviar.await_count == 1
        # URL nova volta a ser usada; falha passageira não desativa
        os.environ["X_WEBHOOK_URL"] += "d"
        enviar.side_effect = [RuntimeError("rede"), None]
        assert not await enviar_webhook("X_WEBHOOK_URL", content="c")
        assert await enviar_webhook("X_WEBHOOK_URL", content="d")
    print("ok")


asyncio.run(main())
