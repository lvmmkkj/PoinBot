"""Rodar na raiz: python -m unittest tests.test_loja"""
import unittest
from types import SimpleNamespace as NS
from unittest.mock import AsyncMock, MagicMock, patch

from bot import web, web_economia
from cogs import shop_telas


class Loja(unittest.IsolatedAsyncioTestCase):
    def test_vitrine_esconde_na_duvida(self):
        publico = NS(id=1, features=["COMMUNITY"], vanity_url_code=None)
        self.assertTrue(web._na_vitrine(publico, set()))
        self.assertFalse(web._na_vitrine(publico, {"1"}))
        self.assertFalse(web._na_vitrine(publico, None))

    def test_paginas_e_categoria(self):
        itens = [{"id": i, "category": "a" if i < 3 else None} for i in range(60)]
        pagina, n, total = shop_telas.pagina_de(itens, 9)
        self.assertEqual((len(pagina), n, total), (10, 2, 3))
        self.assertEqual(len(shop_telas.pagina_de(itens, 2, "a")[0]), 3)

    def test_vitrine_monta_com_paginas(self):
        itens = [{"id": i, "name": f"I{i}", "price": 10, "category": "c"} for i in range(30)]
        inter = MagicMock()
        inter.guild.icon = None
        inter.user.display_avatar.url = "https://x.test/a.png"
        _, ids = shop_telas.VitrineLoja(MagicMock(), inter, itens, 0, "$").montar()
        self.assertEqual(len(ids), 25)

    def test_o_que_da_para_mexer(self):
        base = {"shop_items": {"name": "x"}}
        self.assertTrue(shop_telas.da_para_mexer(base))
        self.assertFalse(shop_telas.da_para_mexer({**base, "used_at": "2026-01-01"}))
        self.assertFalse(shop_telas.da_para_mexer({**base, "role_id": "1"}))

    def test_campos_premium_so_com_premium(self):
        form = {"name": "Caixa", "price": "100", "usable": "1", "use_coins": "10",
                "use_coins_max": "50", "category": "Sorte", "sell_price": "40", "listed": "1"}
        with patch.object(web_economia, "_guild_obj", return_value=None):
            gratis, _ = web_economia._dados_item_loja(form, "1")
            pago, erro = web_economia._dados_item_loja(form, "1", premium=True)
            caro, motivo = web_economia._dados_item_loja({**form, "sell_price": "101"}, "1")
        self.assertIsNone(gratis["category"])
        self.assertIsNone(gratis["use_coins_max"])
        self.assertEqual((pago["category"], pago["use_coins_max"], erro), ("Sorte", 50, None))
        self.assertIsNone(caro)
        self.assertIn("revenda", motivo)

    def test_moedas_infinitas(self):
        form = {"name": "Caixa", "price": "100", "usable": "1", "use_coins": "100", "listed": "1"}
        with patch.object(web_economia, "_guild_obj", return_value=None):
            self.assertIn("mais moedas", web_economia._dados_item_loja(form, "1")[1])
            self.assertIsNone(web_economia._dados_item_loja({**form, "per_user_limit": "1"}, "1")[1])

    async def test_oferta_cobra_a_taxa_do_pagar(self):
        cog = NS(econ=NS(get_config=AsyncMock(return_value={"pay_fee_pct": 10})),
                 service=NS(trade_item=AsyncMock(return_value={"ok": True})))
        vendedor, comprador = NS(id=1, mention="<@1>"), NS(id=2, mention="<@2>")
        oferta = shop_telas.Oferta(cog, {"id": 7, "shop_items": {"name": "x"}}, vendedor, comprador, 100)
        inter = MagicMock(guild_id=3)
        inter.response.defer = AsyncMock()
        inter.edit_original_response = AsyncMock()
        await oferta.aceitar(inter)
        inter.response.defer.assert_awaited_once()
        inter.edit_original_response.assert_awaited_once()
        cog.service.trade_item.assert_awaited_once_with(1, 2, 3, 7, 100, 90)

    def test_sem_premium_o_maximo_antigo_nao_trava_as_moedas(self):
        atual = {"use_coins_max": 50}
        form = {"name": "Caixa", "price": "100", "usable": "1", "per_user_limit": "1"}
        with patch.object(web_economia, "_guild_obj", return_value=None):
            sem, erro = web_economia._dados_item_loja(form, "1", atual)
            maior, erro2 = web_economia._dados_item_loja({**form, "use_coins": "60"}, "1", atual)
        self.assertEqual((sem["use_coins_max"], erro), (None, None))
        self.assertEqual((maior["use_coins_max"], erro2), (60, None))

    async def test_usar_item_com_xp_falhando_avisa(self):
        res = {"ok": True, "xp": 5, "coins": 0}
        cog = NS(service=NS(use_item=AsyncMock(return_value=res)),
                 db=NS(increment_xp=AsyncMock(side_effect=RuntimeError)), _avisar_staff=AsyncMock())
        msg = await shop_telas.usar_item(cog, MagicMock(), {"id": 1, "shop_items": {}})
        self.assertIn("creditar o XP", msg)

    async def test_usar_item_sem_poder_dar_o_cargo_nao_gasta(self):
        cog, inter = NS(service=NS(use_item=AsyncMock())), MagicMock()
        inter.guild.get_role.return_value = None
        msg = await shop_telas.usar_item(cog, inter, {"id": 1, "shop_items": {"use_role_id": "5"}})
        self.assertIn("continua com você", msg)
        cog.service.use_item.assert_not_awaited()


if __name__ == "__main__":
    unittest.main()
