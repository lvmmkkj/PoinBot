import asyncio
import unittest
from datetime import datetime, timezone
from unittest.mock import AsyncMock, MagicMock

from bot.internal_api import revogar_premium
from cogs.owner import expiracao
from shared.economy_service import EconomyService


class Revisao2(unittest.TestCase):
    def test_duracao_do_premium(self):
        self.assertIsNone(expiracao("permanent"))
        dias = (datetime.fromisoformat(expiracao("30_days")) - datetime.now(timezone.utc)).days
        self.assertIn(dias, (29, 30))
        for ruim in ("30", "0_days", "abc"):
            with self.assertRaises(ValueError):
                expiracao(ruim)

    def test_estorno_tira_o_premium_do_pagamento(self):
        db = MagicMock()
        db._run = AsyncMock(return_value=MagicMock(data=[{"guild_id": "1"}]))
        db.remove_premium = AsyncMock()
        asyncio.run(revogar_premium(db, "99"))
        db.remove_premium.assert_awaited_once_with("1")

    def test_transferencia_usa_caminho_antigo_so_sem_a_funcao(self):
        erro = RuntimeError("x")
        erro.code = "PGRST202"
        svc = EconomyService.__new__(EconomyService)
        svc.supabase = MagicMock()
        svc.db = MagicMock()
        svc.db._run = AsyncMock(side_effect=erro)
        svc.add_balance = AsyncMock(side_effect=[50, 40])
        self.assertEqual(asyncio.run(svc.transfer("1", "2", "3", 10, 9, {})), (50, None))

        svc.db._run = AsyncMock(side_effect=RuntimeError("rede"))
        svc.add_balance = AsyncMock()
        saldo, msg = asyncio.run(svc.transfer("1", "2", "3", 10, 9, {}))
        self.assertIsNone(saldo)
        svc.add_balance.assert_not_awaited()


if __name__ == "__main__":
    unittest.main()
