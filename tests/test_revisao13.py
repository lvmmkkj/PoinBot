"""Revisão 13: /desilenciar respeita a hierarquia; /remover-infracao responde depois do defer."""
import asyncio
from unittest.mock import AsyncMock, MagicMock

import discord

from cogs.moderation.moderation import ModeracaoCog


def _interacao(cargo_autor: int):
    i = MagicMock()
    i.guild.id, i.guild.owner_id, i.guild.me.top_role = 1, 99, 10
    i.user = MagicMock(spec=discord.Member, id=2, top_role=cargo_autor)
    i.response.send_message, i.response.defer, i.followup.send = AsyncMock(), AsyncMock(), AsyncMock()
    return i


async def main():
    bot = MagicMock()
    bot.user.id = 50
    cog = ModeracaoCog(bot)
    cog._registrar_em_background = MagicMock()

    for cargo_autor, liberado in ((3, False), (8, True)):
        membro = MagicMock(id=3, top_role=5)
        membro.timeout = AsyncMock()
        membro.display_avatar.url = "https://x.test/a.png"
        membro.mention = "<@3>"
        await ModeracaoCog.untimeout.callback(cog, _interacao(cargo_autor), membro, "teste")
        assert membro.timeout.await_count == int(liberado), cargo_autor

    cog.db._run = AsyncMock(return_value=MagicMock(data=[]))
    i = _interacao(8)
    await ModeracaoCog.rm_infraction.callback(cog, i, 7)
    assert i.response.defer.await_count == 1 and i.followup.send.await_count == 1
    assert i.response.send_message.await_count == 0
    print("ok")


asyncio.run(main())
