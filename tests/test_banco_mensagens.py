"""Mensagens editáveis, DM desligável, resposta efêmera/apagável e canal armadilha."""
import asyncio
import unittest
from unittest.mock import AsyncMock, MagicMock

import discord

from cogs.moderation.armadilha import ArmadilhaCog
from cogs.moderation.moderation import ModeracaoCog
from shared import mensagens as msgs
from shared.travas import desligados


def _db(**settings):
    db = MagicMock()
    db.get_guild_settings = AsyncMock(return_value=settings)
    return db


class Mensagens(unittest.TestCase):
    def test_variaveis_e_modo(self):
        self.assertEqual(msgs.preencher("{usuario} {x} {caso}", {"usuario": "a"}), "a {x} —")
        self.assertEqual(msgs.resposta({"resposta": "apagar", "segundos": 9999}), ("apagar", 300))
        self.assertEqual(msgs.resposta(None), ("publica", 10))

    def test_dm_desligada_e_personalizada(self):
        async def rodar():
            membro, guild = AsyncMock(mention="@m"), MagicMock(id=1)
            guild.name = "S"
            cog = ModeracaoCog(MagicMock(db=_db(mensagens={"acoes": {"BAN": {"dm_on": False}}})))
            self.assertIsNone(await cog._avisar_dm(membro, guild, "t", "m", acao="BAN"))
            membro.send.assert_not_called()
            cog.db = _db(mensagens={"acoes": {"BAN": {"dm_texto": "tchau de {servidor}: {motivo}"}}})
            self.assertTrue(await cog._avisar_dm(membro, guild, "t", "spam", acao="BAN"))
            self.assertEqual(membro.send.call_args.kwargs["embed"].description, "tchau de S: spam")
        asyncio.run(rodar())

    def test_armadilha_pune_membro_e_poupa_equipe(self):
        async def rodar():
            bot = MagicMock(db=_db(armadilha={"on": True, "canal": "5", "acao": "ban"}))
            bot.get_cog.return_value = None
            for equipe in (False, True):
                membro = MagicMock(spec=discord.Member, id=2, bot=False, top_role=1)
                membro.guild_permissions = discord.Permissions(manage_messages=equipe)
                membro.ban = AsyncMock()
                msg = MagicMock(author=membro, webhook_id=None, type=discord.MessageType.default)
                msg.guild.owner_id, msg.guild.me.top_role, msg.channel.id = 99, 10, 5
                msg.delete = AsyncMock()
                await ArmadilhaCog(bot).on_message(msg)
                self.assertEqual(membro.ban.await_count, 0 if equipe else 1)
        asyncio.run(rodar())

    def test_desligado_pelo_dev(self):
        async def rodar():
            db = MagicMock()
            db.get_guild_settings = AsyncMock(side_effect=lambda g: {"dev_off": ["roubar"] if g == "0" else ["armadilha"]})
            self.assertEqual(await desligados(db, 7), {"roubar", "armadilha"})
        asyncio.run(rodar())


if __name__ == "__main__":
    unittest.main()
