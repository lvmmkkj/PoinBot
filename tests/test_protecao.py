import os
import sys
import unittest
from unittest.mock import AsyncMock, MagicMock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from cogs.moderation.protecao import Protecao  # noqa: E402
from shared.mensagens import comuns, preencher, texto  # noqa: E402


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


class BotaoTribunal(unittest.IsolatedAsyncioTestCase):
    async def test_so_aparece_com_o_tribunal_ligado(self):
        bot = MagicMock()
        cog = Protecao(bot)
        for ligado in (True, False):
            bot.get_cog.return_value._cfg = AsyncMock(return_value={"enabled": ligado})
            view = await cog._botoes_denuncia(1, 2, 3, 4)
            ids = [i.custom_id for i in view.children]
            self.assertEqual("denuncia:tribunal:2:3:4" in ids, ligado)
            self.assertIn("denuncia:advertir:2:3:4", ids)


class TextosEditaveis(unittest.IsolatedAsyncioTestCase):
    async def test_preenche_uma_vez_e_vazio_usa_o_padrao(self):
        db = MagicMock()
        db.get_guild_settings = AsyncMock(return_value={"mensagens": {"textos": {"sorteio": "{ganhadores}: {premio} {x}"}}})
        self.assertEqual(await texto(db, 1, "sorteio", ganhadores="{premio}", premio="Nitro"), "{premio}: Nitro {x}")
        self.assertIsNone(await texto(db, 1, "loja"))


class VariaveisComuns(unittest.TestCase):
    def test_id_em_toda_mensagem(self):
        m = MagicMock(id=42, mention="<@42>", created_at=None, joined_at=None)
        v = comuns(m, MagicMock(id=7, member_count=3))
        self.assertEqual(preencher("{usuario} {id} {servidor_id} {caso}", v), "<@42> 42 7 —")


if __name__ == "__main__":
    unittest.main()
