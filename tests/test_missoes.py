"""Rodar na raiz: python -m unittest tests.test_missoes"""
import unittest
from datetime import date
from types import SimpleNamespace as NS
from unittest.mock import AsyncMock, MagicMock

from cogs.missoes import MISSOES, Missoes, missoes_do_dia

DIA = date(2026, 12, 21)


class Sorteio(unittest.TestCase):
    def test_fixo_no_dia_e_so_missoes_possiveis(self):
        for uid in map(str, range(200)):
            a = missoes_do_dia("1", uid, DIA, False, 24)
            self.assertEqual(a, missoes_do_dia("1", uid, DIA, False, 24))
            self.assertEqual(set(a), {"mensagens", "respostas", "jogos"})
            self.assertEqual(len(set(missoes_do_dia("1", uid, DIA, True, 4))), 3)
        self.assertGreater(len({tuple(missoes_do_dia("1", str(u), DIA, True, 4)) for u in range(50)}), 5)


class Progresso(unittest.IsolatedAsyncioTestCase):
    def cog(self, resposta, moedas=50, todas=True):
        bot = MagicMock()
        cog = Missoes(bot)
        bot.db._run = AsyncMock(side_effect=lambda f: f())
        bot.db.increment_xp = AsyncMock(return_value={"leveled_up": False, "level": 1})
        bot.supabase.rpc.return_value.execute.return_value = NS(data=resposta)
        cog.service.get_config = AsyncMock(return_value={"mission_coins": moedas})
        cog.service._track_coins = AsyncMock()
        cog._do_dia = AsyncMock(return_value=list(MISSOES) if todas else [])
        return cog, bot

    async def test_paga_uma_vez_e_para_de_consultar(self):
        cog, bot = self.cog({"done": True, "completed_now": True})
        membro, canal = MagicMock(roles=[]), AsyncMock()
        await cog._avancar(membro, canal, "jogos")
        await cog._avancar(membro, canal, "jogos")
        self.assertEqual((bot.supabase.rpc.call_count, bot.db.increment_xp.await_count, canal.send.await_count), (1, 1, 1))

    async def test_desligada_ou_fora_do_dia_nao_conta(self):
        for kw in ({"moedas": 0}, {"todas": False}):
            cog, bot = self.cog({}, **kw)
            await cog._avancar(MagicMock(roles=[]), None, "jogos")
            bot.supabase.rpc.assert_not_called()

    async def test_call_envia_de_5_em_5(self):
        cog, _ = self.cog({})
        cog._avancar = AsyncMock()
        membro = MagicMock()
        for _ in range(12):
            await cog.on_poin_voice_tick([{"guild_id": "1", "user_id": "2"}], {("1", "2"): membro})
        self.assertEqual([c.args[3] for c in cog._avancar.await_args_list], [5, 5])


if __name__ == "__main__":
    unittest.main()
