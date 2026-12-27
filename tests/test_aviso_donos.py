"""DM para o dono; com a DM fechada, cai num canal marcando ele."""
import asyncio
import os
import sys
import unittest
from unittest.mock import AsyncMock, MagicMock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import discord

from cogs.owner import entregar_aviso


class Aviso(unittest.TestCase):
    def test_dm_e_canal(self):
        guild = MagicMock(owner_id=7)
        guild.owner.send = AsyncMock()
        self.assertEqual(asyncio.run(entregar_aviso(guild, "oi")), "dm")
        guild.owner.send = AsyncMock(side_effect=discord.HTTPException(MagicMock(status=403), "fechada"))
        guild.system_channel.send = AsyncMock()
        self.assertEqual(asyncio.run(entregar_aviso(guild, "oi")), "canal")
        self.assertTrue(guild.system_channel.send.call_args.args[0].startswith("<@7>"))


if __name__ == "__main__":
    unittest.main()
