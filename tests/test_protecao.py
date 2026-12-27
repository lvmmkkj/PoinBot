import os
import sys
import unittest
from unittest.mock import AsyncMock, MagicMock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from cogs.moderation.protecao import Protecao  # noqa: E402


class AntiNuke(unittest.IsolatedAsyncioTestCase):
    async def test_age_so_no_limite_e_poupa_confiaveis(self):
        bot = MagicMock()
        bot.user.id = 1
        bot.db.get_guild_settings = AsyncMock(return_value={"protecao": {"antinuke": {"on": True, "limite": 3, "confiaveis": ["9"]}}})
        cog = Protecao(bot)
        cog._conter = AsyncMock()

        def entrada(uid, acao="channel_delete"):
            e = MagicMock(user_id=uid)
            e.guild.id, e.guild.owner_id, e.action.name = 100, 2, acao
            return e

        for uid in (1, 2, 9):  # o próprio bot, o dono e o confiável
            for _ in range(5):
                await cog.on_audit_log_entry_create(entrada(uid))
        for _ in range(5):
            await cog.on_audit_log_entry_create(entrada(7, "channel_create"))
        cog._conter.assert_not_awaited()
        for _ in range(5):
            await cog.on_audit_log_entry_create(entrada(7))
        cog._conter.assert_awaited_once()


if __name__ == "__main__":
    unittest.main()
