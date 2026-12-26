"""Bug e sugestão vão cada um para o seu canal; a webhook é só reserva."""
import asyncio
import os
from unittest.mock import AsyncMock, MagicMock, patch

from cogs.utility import dm


async def main():
    os.environ.update(SUGGESTION_CHANNEL_ID="11", BUG_LOG_CHANNEL_ID="22")
    bot = MagicMock(owner_id=None)
    bot.get_channel.side_effect = lambda i: i
    envio, web = AsyncMock(return_value=True), AsyncMock(return_value=True)
    with patch.object(dm.rate_limiter, "send", envio), patch.object(dm, "enviar_webhook", web):
        assert await dm.entregar_equipe(bot, MagicMock(), tipo="bug")
        assert await dm.entregar_equipe(bot, MagicMock(), tipo="sugestao")
        assert [c.args[0] for c in envio.await_args_list] == [22, 11]
        assert web.await_count == 0
        envio.return_value = None  # canal falhou: usa a webhook
        assert await dm.entregar_equipe(bot, MagicMock(), tipo="bug")
        assert web.await_count == 1
    del os.environ["SUGGESTION_CHANNEL_ID"]
    assert dm._canal_destino() == 22
    print("ok")


asyncio.run(main())
