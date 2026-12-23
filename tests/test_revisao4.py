"""/advertir respeita a hierarquia de cargos."""
import unittest
import unittest.mock
from types import SimpleNamespace as NS

import discord

from cogs.moderation.moderation import ModeracaoCog


class Hierarquia(unittest.TestCase):
    def test_advertir(self):
        cog = ModeracaoCog(NS(db=None, user=NS(id=99)))
        guild = NS(owner_id=1, me=NS(top_role=5))
        def checar(alvo_id, cargo, bot_age=False):
            inter = NS(guild=guild, user=mod)
            return cog._checar_alvo(inter, NS(id=alvo_id, top_role=cargo), "advertir", bot_age=bot_age)

        mod = unittest.mock.MagicMock(spec=discord.Member)
        mod.id, mod.top_role = 2, 3

        self.assertIsNotNone(checar(1, 0))  # dono
        self.assertIsNotNone(checar(3, 3))  # mesmo cargo
        self.assertIsNotNone(checar(3, 4))  # cargo maior
        self.assertIsNone(checar(3, 2))
        mod.top_role = 10
        self.assertIsNone(checar(3, 7))  # acima do bot: advertir pode
        self.assertIsNotNone(checar(3, 7, bot_age=True))


if __name__ == "__main__":
    unittest.main()
