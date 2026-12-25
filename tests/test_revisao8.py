"""Tribunal para em 25 motivos; voto do Forge com bot fora pede reenvio em vez de sumir."""
import asyncio
import hashlib
import hmac
import os
from unittest.mock import AsyncMock, MagicMock

from cogs.moderation.tribunal_panel import AddReasonModal


async def motivos():
    cog = MagicMock()
    cog.db.get_guild_settings = AsyncMock(return_value={"tribunal_config": {
        "reasons": [{"id": str(i), "label": "x", "action": "warn", "duration": 0, "votes": 1} for i in range(25)]}})
    cog.db.upsert_guild_settings = AsyncMock()
    modal = AddReasonModal(cog, None)
    for campo, valor in (("label_input", "novo"), ("action_input", "warn"), ("votes_input", "2"), ("duration_input", "")):
        getattr(modal, campo)._value = valor
    await modal.on_submit(AsyncMock())
    cog.db.upsert_guild_settings.assert_not_awaited()


def forge():
    try:
        from bot.internal_api import create_flask_app
    except ModuleNotFoundError as e:
        return print("forge: pulado,", e)
    os.environ.update(FLASK_SECRET_KEY="x" * 40, FORGE_WEBHOOK_SECRET="s")
    bot = MagicMock(_loop=None, loop=None)
    corpo = b'{"type":"vote.created","id":"1","data":{"user":{"id":"2"}}}'
    assinatura = "sha256=" + hmac.new(b"s", corpo, hashlib.sha256).hexdigest()
    cliente = create_flask_app(bot).test_client()
    for _ in range(2):
        r = cliente.post("/forge/webhook", data=corpo, headers={"X-Forge-Signature": assinatura})
        assert r.status_code == 503, r.status_code


asyncio.run(motivos())
forge()
print("ok")
