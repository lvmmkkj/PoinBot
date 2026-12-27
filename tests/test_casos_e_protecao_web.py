"""Proteção pelo site, aviso de pausa do AutoMod e testar-entrada só para o dev."""
import os
import sys
import unittest
from unittest.mock import AsyncMock, MagicMock, patch

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
os.environ.setdefault("FLASK_SECRET_KEY", "teste")

import flask  # noqa: E402

import bot.web  # noqa: E402,F401  (registra o painel)
from bot import web_dashboard as painel  # noqa: E402
from cogs.config.logs import LoggingCog  # noqa: E402
from cogs.moderation.automod import AutoMod  # noqa: E402
from shared.travas import RENOMEADOS  # noqa: E402


class Testes(unittest.IsolatedAsyncioTestCase):
    def _bot(self, protecao):
        b = MagicMock()
        tabela = b.supabase.table.return_value
        tabela.select.return_value.eq.return_value.execute.return_value.data = [{"protecao": protecao}]
        return b, tabela

    def test_antinuke_so_o_dono_e_preserva_o_resto(self):
        b, tabela = self._bot({"denuncias": {"canal": "1"}, "antinuke": {"confiaveis": ["9"]}})
        form = {"acao": "antinuke", "on": "1", "canal": "5", "limite": "3"}
        with patch.object(painel, "_get_bot", return_value=b), patch.object(painel, "_exigir_canal"):
            with patch.object(painel, "_eh_dono", return_value=False):
                with self.assertRaises(painel.ErroFormulario):
                    painel._salvar_protecao("1", form)
            tabela.upsert.assert_not_called()
            with patch.object(painel, "_eh_dono", return_value=True):
                painel._salvar_protecao("1", form)
        gravado = tabela.upsert.call_args.args[0]["protecao"]
        self.assertEqual(gravado["antinuke"], {"confiaveis": ["9"], "on": True, "canal": "5", "limite": 3})
        self.assertEqual(gravado["denuncias"], {"canal": "1"})

    def test_salvar_pela_rota_redireciona(self):
        app = flask.Flask(__name__)
        app.secret_key = "t"
        with app.test_request_context(method="POST", data={"acao": "denuncias"}), \
                patch.object(painel, "_dashboard_ctx", return_value=({}, None)), \
                patch.object(painel, "_get_bot", return_value=MagicMock()), \
                patch.object(painel, "_check_csrf", return_value=True), \
                patch.object(painel, "_salvar_protecao", return_value=[]):
            resposta = painel.dashboard_moderation("1")
        self.assertEqual(resposta.status_code, 302)

    def test_denuncias_recusa_emoji_comum(self):
        b, tabela = self._bot({})
        with patch.object(painel, "_get_bot", return_value=b), patch.object(painel, "_exigir_canal"), \
                patch.object(painel, "_exigir_admin"):
            with self.assertRaises(painel.ErroFormulario):
                painel._salvar_protecao("1", {"acao": "denuncias", "on": "1", "canal": "5", "emoji": "👍"})
        tabela.upsert.assert_not_called()

    async def test_aviso_de_pausa_uma_vez(self):
        cog = AutoMod(MagicMock())
        canal = MagicMock(send=AsyncMock())
        membro = MagicMock()
        membro.guild.id = 1
        membro.guild.get_channel.return_value = canal
        await cog._avisar_pausa(membro, {"log_channel_id": "5"})
        await cog._avisar_pausa(membro, {"log_channel_id": "5"})
        canal.send.assert_awaited_once()

    async def test_log_diz_quem_apagou_pela_denuncia(self):
        cog = LoggingCog.__new__(LoggingCog)
        cog.bot, cog._enviar = MagicMock(), AsyncMock()
        cog._embed_apagada, cog._txt_apagada = MagicMock(), MagicMock(return_value="t")
        mod = MagicMock(mention="<@7>")
        mod.name = "mod"
        msg = MagicMock(id=10, content="x", attachments=[], mentions=[], mention_everyone=False)
        msg.author.bot = False
        cog.marcar_apagada(10, mod)
        await cog.on_message_delete(msg)
        self.assertEqual(cog._embed_apagada.call_args.kwargs["por"], "@mod (<@7>), por uma denúncia")

    def test_apagar_que_falhou_nao_culpa_o_moderador(self):
        cog = LoggingCog.__new__(LoggingCog)
        cog.marcar_apagada(10, MagicMock())
        cog.desmarcar_apagada(10)
        self.assertNotIn(10, cog._apagada_por)

    def test_testar_entrada_no_grupo_dev(self):
        self.assertEqual(RENOMEADOS["testar-entrada"], "dev testar-entrada")


if __name__ == "__main__":
    unittest.main()
