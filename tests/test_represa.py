"""Rodar na raiz: python -m unittest tests.test_represa"""
import unittest
from types import SimpleNamespace as NS
from unittest.mock import AsyncMock, MagicMock, patch

from cogs import represa
from cogs.leveling.core import LevelingCore


class Represa(unittest.IsolatedAsyncioTestCase):
    def test_meta_e_barra(self):
        self.assertEqual([represa.meta(n) for n in range(4)], [5000, 10000, 20000, 35000])
        self.assertEqual([represa.barra(t, 5000).count("🪵") for t in (0, 2500, 4999, 9000)], [0, 5, 9, 10])

    async def test_aviso_de_vitoria_e_de_derrota(self):
        canal = AsyncMock()
        bot = MagicMock()
        bot.get_guild.return_value.get_channel.return_value = canal
        bot.get_cog.return_value.service._track_coins = AsyncMock()
        bot.db.get_guild_settings = AsyncMock(return_value={"announce_mode": "canal", "announce_channel": "5"})
        cog = represa.Represa(bot)
        base = {"guild_id": "1", "goal": 5000, "prize": 200}
        await cog.on_poin_represa({**base, "done": True, "level": 1, "total": 6000, "paid": 3})
        bot.get_cog.return_value.service._track_coins.assert_awaited_once_with("1", 600)
        self.assertIn("1º andar", canal.send.call_args.kwargs["embed"].title)
        await cog.on_poin_represa({**base, "done": False, "level": 0, "total": 10, "paid": 0})
        self.assertIn("não encheu", canal.send.call_args.kwargs["embed"].title)

    async def test_semana_fecha_e_avisa_cada_represa(self):
        bot = MagicMock()
        linha = {"guild_id": "1", "done": True}
        cog = NS(bot=bot, db=NS(_run=AsyncMock(return_value=NS(data=[linha]))))
        limpa = MagicMock()
        # test_comandos descarrega as extensões: patch pelo nome do módulo acertaria outra cópia
        with patch.dict(LevelingCore.reset_weekly_task.coro.__globals__, {"_invalidate_guild": limpa}):
            await LevelingCore.reset_weekly_task.coro(cog)
        limpa.assert_called_once_with("1")  # o andar mudou no banco
        bot.dispatch.assert_called_once_with("poin_represa", linha)


if __name__ == "__main__":
    unittest.main()
