"""Rodar na raiz: python -m unittest tests.test_poin_novos"""
import asyncio
import json
import unittest
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace as NS
from unittest.mock import AsyncMock, MagicMock, patch

import flask

import bot.web as web
from bot import web_boas_vindas, web_poin
from cogs.automacoes import AutomacoesCog
from shared import reputacao


def _regra(**k):
    return {"id": "a", "on": True, "quando": "mensagem", "se": [], "entao": [{"tipo": "dar_cargo", "valor": "5"}], **k}


class Automacoes(unittest.TestCase):
    def setUp(self):
        self.bot = MagicMock()
        self.cog = AutomacoesCog(self.bot)
        self.cog._fazer = AsyncMock()
        self.cog._reservar = AsyncMock(return_value="ok")
        self.membro = MagicMock(bot=False, id=1)
        self.membro.guild.id = 9
        self.membro.roles = []

    def rodar(self, regras, premium=False):
        self.bot.db.get_guild_settings = AsyncMock(return_value={"automacoes": regras})
        self.bot.db.is_premium = AsyncMock(return_value=premium)
        asyncio.run(self.cog._rodar("mensagem", self.membro, msg=NS(content="Oi PIX"), canal=NS(id=3)))
        return self.cog._fazer.await_count

    def test_condicoes_e_espera(self):
        self.assertEqual(self.rodar([_regra(se=[{"tipo": "contem", "valor": "nada"}])]), 0)
        self.assertEqual(self.rodar([_regra(se=[{"tipo": "inventada", "valor": "1"}])]), 0)
        certa = [_regra(se=[{"tipo": "contem", "valor": "pix"}, {"tipo": "canal", "valor": "3"}])]
        self.assertEqual(self.rodar(certa), 1)
        self.assertEqual(self.rodar(certa), 1)  # de novo em seguida: espera

    def test_teto_do_dia_tira_so_o_premio(self):
        self.cog._reservar.return_value = "sem_premio"
        acoes = [{"tipo": "moedas", "valor": "100"}, {"tipo": "dar_cargo", "valor": "5"}]
        self.assertEqual(self.rodar([_regra(entao=acoes)]), 1)

    def test_espera_guardada_no_banco_vale_apos_reiniciar(self):
        self.cog._reservar.return_value = "espera"
        self.assertEqual(self.rodar([_regra()]), 0)

    def test_limite_por_minuto_no_servidor(self):
        regra = _regra(entao=[{"tipo": "dm", "texto": "oi"}])
        for i in range(15):
            self.membro.id = i
            self.rodar([regra])
        self.assertEqual(self.cog._fazer.await_count, 10)

    def test_cargo_dado_por_automacao_nao_dispara_outra(self):
        self.cog._rodar = AsyncMock()
        self.cog._meus.set((9, 1, 5), True)
        self.membro.roles = [NS(id=5)]
        antes = MagicMock(roles=[], premium_since=None)
        self.membro.premium_since = None
        asyncio.run(self.cog.on_member_update(antes, self.membro))
        self.cog._rodar.assert_not_awaited()

    def test_chance_e_gatilho_de_nivel(self):
        with patch("cogs.automacoes.random.randint", return_value=50):
            self.assertEqual(self.rodar([_regra(se=[{"tipo": "chance", "valor": "10"}])]), 0)
            self.assertEqual(self.rodar([_regra(se=[{"tipo": "chance", "valor": "50"}])]), 1)
        self.cog._rodar = AsyncMock()
        self.cog._meus.set((9, 1, "nivel"), True)  # nível vindo de automação
        asyncio.run(self.cog.on_poin_nivel(self.membro, None, 3))
        self.cog._rodar.assert_not_awaited()

    def test_sem_premium_so_as_tres_primeiras_valem(self):
        self.assertEqual(self.rodar([_regra(id=str(i)) for i in range(5)]), 3)

    def test_cargo_com_poder_nao_e_entregue(self):
        cargo = MagicMock()
        self.membro.guild.get_role.return_value = cargo
        self.membro.add_roles = AsyncMock()
        # os globals da função, e não o caminho: test_comandos descarrega os cogs
        with patch.dict(AutomacoesCog._fazer.__globals__, {"permissoes_graves": lambda c: ["Administrador"]}):
            asyncio.run(AutomacoesCog._fazer(self.cog, {"tipo": "dar_cargo", "valor": "5"}, self.membro, None, None, {}))
        self.membro.add_roles.assert_not_awaited()


class Reputacao(unittest.TestCase):
    def test_espera_de_24h(self):
        sb = MagicMock()
        fim = sb.table.return_value.select.return_value.eq.return_value.eq.return_value.order.return_value.limit.return_value
        for horas, bloqueado in ((1, True), (25, False)):
            quando = (datetime.now(timezone.utc) - timedelta(hours=horas)).isoformat()
            fim.execute.return_value.data = [{"criado_em": quando}]
            self.assertEqual(reputacao.pode_em(sb, "9", "1") is not None, bloqueado)


class Selo(unittest.TestCase):
    def test_vira_o_nome_do_modulo_depois_de_30_dias(self):
        hoje = datetime.now().date()
        self.assertEqual(web.selo("Automações", str(hoje - timedelta(days=29))), "Novo")
        self.assertEqual(web.selo("Automações", str(hoje - timedelta(days=30))), "Automações")


class Rotas(unittest.TestCase):
    def setUp(self):
        self.bot = MagicMock()
        guild = self.bot.get_guild.return_value
        guild.text_channels, guild.roles = [NS(id=3)], [NS(id=5)]
        self.premium = False
        app = flask.Flask("x")
        app.secret_key = "k"
        app.discord_bot = self.bot
        app.register_blueprint(web.web_bp)
        self.admin = MagicMock()
        for modulo in (web_poin, web_boas_vindas):
            for nome, valor in (("_dashboard_ctx", lambda *a, **k: ({"premium_info": {"status": self.premium}}, None)),
                                ("_get_settings_cached", lambda i: {}), ("_exigir_canal", MagicMock()),
                                ("_exigir_cargo_permitido", MagicMock())):
                p = patch.object(modulo, nome, valor)
                p.start()
                self.addCleanup(p.stop)
        p = patch.object(web_poin, "_exigir_admin", self.admin)
        p.start()
        self.addCleanup(p.stop)
        self.c = app.test_client()
        with self.c.session_transaction() as s:
            s["csrf_token"], s["discord_user"] = "t", {"id": "1"}

    def post(self, pagina, dados):
        upsert = self.bot.supabase.table.return_value.upsert
        upsert.reset_mock()
        self.assertEqual(self.c.post(f"/dashboard/9/{pagina}", data={"csrf_token": "t", **dados}).status_code, 302)
        with self.c.session_transaction() as s:
            msg = s.pop("_flashes")[-1][1]
        return (upsert.call_args.args[0] if upsert.called else None), msg

    def test_automacoes_salva_e_limita_no_gratis(self):
        uma = {"quando": "mensagem", "entao": [{"tipo": "dar_cargo", "valor": "5"}]}
        self.assertTrue(self.post("automacoes", {"automacoes_json": json.dumps([uma])})[0])
        self.assertIsNone(self.post("automacoes", {"automacoes_json": json.dumps([uma] * 4)})[0])
        fora = {**uma, "entao": [{"tipo": "xp", "valor": "999999"}]}
        self.assertIsNone(self.post("automacoes", {"automacoes_json": json.dumps([fora])})[0])

    def test_personalizar_e_premium_mas_restaurar_nao(self):
        edit = self.bot.get_guild.return_value.me.edit = AsyncMock()
        with patch.object(web_poin, "_run_async", lambda c: asyncio.run(c)):
            self.assertIn("Premium", self.post("personalizar", {"nome": "x"})[1])
            edit.assert_not_awaited()
            self.post("personalizar", {"acao": "restaurar"})
        self.assertIsNone(edit.await_args.kwargs["avatar"])

    def test_boas_vindas_recusa_mensagem_grande_e_fundo_sem_premium(self):
        campos = {f"entrada_campo_{k}[]": [v] * 6 for k, v in (("nome", "n" * 256), ("valor", "v" * 1024), ("lado", "0"))}
        self.assertIsNone(self.post("boas-vindas", {"entrada_estilo": "embed", **campos})[0])
        self.assertIn("Premium", self.post("boas-vindas", {"fundo": "https://x/a.png"})[1])
        self.assertTrue(self.post("boas-vindas", {})[0])


if __name__ == "__main__":
    unittest.main()
