"""Rodar na raiz: python -m unittest tests.test_xp_economia"""
import unittest
from types import SimpleNamespace as NS
from unittest.mock import AsyncMock, MagicMock

from shared.constants import level_from_exp, xp_acumulado, xp_for_level, xp_no_nivel
from shared.economy_service import EconomyService, frase_trabalho, multiplicador, taxa_pagamento, valor_trabalho


class XP(unittest.TestCase):
    def test_nivel_vira_no_xp_exato(self):
        for n in (*range(1, 300), 4000):
            self.assertEqual((level_from_exp(xp_acumulado(n) - 1), level_from_exp(xp_acumulado(n))), (n - 1, n))
            self.assertEqual(xp_acumulado(n) - xp_acumulado(n - 1), xp_for_level(n - 1))
        self.assertEqual(level_from_exp(-5), 0)
        self.assertEqual(xp_no_nivel(xp_acumulado(3) + 10, 3), (10, xp_for_level(3)))


class Economia(unittest.IsolatedAsyncioTestCase):
    def test_regras(self):
        membro = NS(roles=[NS(id=1), NS(id=2)])
        self.assertEqual(multiplicador({"role_multipliers": {"1": 2, "2": 1.5, "3": 9}}, membro), 2)  # não soma
        self.assertEqual(multiplicador({"role_multipliers": {"1": 999}}, membro), 10)
        self.assertEqual(multiplicador({"role_multipliers": {"1": "x"}}, membro), 1)
        self.assertEqual([taxa_pagamento({"pay_fee_pct": v}) for v in (0, 5, 90, -3, None)], [0, 5, 50, 0, 5])
        self.assertTrue(all(5 <= valor_trabalho({"work_min": 9, "work_max": 5}) <= 9 for _ in range(50)))
        self.assertEqual(valor_trabalho({"work_amount": 80}), 80)
        self.assertIn("80", frase_trabalho({"work_messages": ["sem variável"]}, "80"))

    async def test_resgate_e_falha_do_banco(self):
        bot = MagicMock()
        bot.db._run = AsyncMock(side_effect=lambda f: f())
        s = EconomyService(bot)
        s.get_config = AsyncMock(return_value={"daily_amount": 100, "role_multipliers": {"1": 1.5}})
        s._track_coins = AsyncMock()
        bot.supabase.rpc.return_value.execute.return_value = NS(data={"ok": True, "amount": 150})
        self.assertEqual((await s.claim("1", "2", "daily", NS(roles=[NS(id=1)])))["mult"], 1.5)
        self.assertEqual(bot.supabase.rpc.call_args.args[1]["p_amount"], 150)
        self.assertFalse((await s.claim("1", "2", "outro"))["ok"])
        bot.supabase.rpc.side_effect = RuntimeError("Saldo insuficiente")
        with self.assertLogs("shared.economy_service", "ERROR"):
            self.assertIsNone(await s.add_balance("1", "2", -50))
            self.assertFalse((await s.claim("1", "2", "work"))["ok"])


if __name__ == "__main__":
    unittest.main()
