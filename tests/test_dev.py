"""Rodar na raiz: python -m unittest tests.test_dev"""
import asyncio
import unittest
from types import SimpleNamespace as NS
from unittest.mock import AsyncMock, MagicMock

from cogs.owner import OwnerSlash, novo_valor


class Editar(unittest.TestCase):
    def test_adicionar_remover_definir_sem_ficar_negativo(self):
        self.assertEqual([novo_valor(10, a, 25) for a in ("add", "rm", "set")], [35, 0, 25])

    def test_zerar_sem_confirmar_nao_toca_no_banco(self):
        bot, inter = MagicMock(), MagicMock()
        inter.response.send_message = AsyncMock()
        asyncio.run(OwnerSlash.zerar.callback(OwnerSlash(bot), inter, MagicMock(), NS(value="tudo", name="TUDO"), False))
        self.assertEqual(bot.supabase.method_calls + bot.db.method_calls, [])


class Simular(unittest.TestCase):
    def rodar(self, valor):
        bot = MagicMock()
        boas, auto = MagicMock(on_member_join=AsyncMock(), on_member_remove=AsyncMock()), MagicMock(_rodar=AsyncMock())
        bot.get_cog = {"BoasVindasCog": boas, "AutomacoesCog": auto}.get
        inter = MagicMock()
        inter.response.defer = inter.followup.send = AsyncMock()
        asyncio.run(OwnerSlash.simular.callback(OwnerSlash(bot), inter, NS(value=valor, name=valor), None))
        return boas, auto

    def test_cada_evento_chama_so_o_que_deve(self):
        boas, auto = self.rodar("entrou")
        boas.on_member_join.assert_awaited_once()
        auto._rodar.assert_awaited_once()
        boas, auto = self.rodar("saida")
        boas.on_member_remove.assert_awaited_once()
        auto._rodar.assert_not_awaited()
        self.assertEqual(self.rodar("nivel")[1]._rodar.await_args.kwargs["nivel"], 10)


if __name__ == "__main__":
    unittest.main()
