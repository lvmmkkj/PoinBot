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
    cliente = create_flask_app(bot).test_client()

    def enviar(corpo, assinatura=None):
        assinatura = assinatura or "sha256=" + hmac.new(b"s", corpo, hashlib.sha256).hexdigest()
        return cliente.post("/forge/webhook", data=corpo, headers={"X-Forge-Signature": assinatura}).status_code

    # Formato real do Webhooks v2: data.voter_id
    voto = b'{"type":"vote.created","id":"evt_1","data":{"voter_id":"2","streak":1}}'
    for _ in range(2):
        assert enviar(voto) == 503
    assert enviar(voto, "sha256=errada") == 401
    assert enviar(voto, "sha256=\xe9") == 401
    assert enviar(b'[]') == 400
    assert enviar(b'{"type":"vote.created","id":"evt_2","data":{}}') == 400
    assert enviar(b'{"type":"vote.created","id":"evt_3","test":true,"data":{"voter_id":"2"}}') == 204

    # Com o bot no ar: premia o voter_id uma vez, mesmo com reenvio
    from unittest.mock import patch
    bot._loop = MagicMock()
    bot._loop.is_closed.return_value = False
    with patch("bot.internal_api.asyncio.run_coroutine_threadsafe") as agenda:
        assert enviar(voto) == 204 and enviar(voto) == 204
    assert agenda.call_count == 1
    coro = agenda.call_args.args[0]
    assert coro.cr_frame.f_locals["user_id"] == "2"
    coro.close()


asyncio.run(motivos())
forge()
print("ok")
