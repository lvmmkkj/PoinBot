"""Rodar na raiz: python -m unittest tests.test_painel  (nada toca banco, Discord ou Mercado Pago)"""
import asyncio
import threading
import unittest
from types import SimpleNamespace as NS
from unittest.mock import AsyncMock, MagicMock, patch

import discord
import flask

import bot.internal_api as api
import bot.web as web
from bot import web_blog, web_dashboard
import bot.web_economia as web_economia
from cogs.config import logs
from cogs.leveling import voice
from shared import novidades
from shared.supabase_client import buscar_tudo

NIVEIS = {
    "csrf_token": "t", "form_type": "general", "announce_type": "embed",
    "announce_message": "oi {level}", "min_xp": "15", "max_xp": "25", "cooldown": "60",
}


class SemBanco(unittest.TestCase):
    def test_lista_colada_no_paragrafo_vira_lista(self):
        self.assertEqual(web_blog._separar_listas("Veja:\n- a\n- b\n\nfim"), "Veja:\n\n- a\n- b\n\nfim")

    def test_todo_arquivo_de_novidade_vira_post(self):
        for arquivo in novidades.PASTA.glob("*.txt"):
            self.assertIsNotNone(novidades.ler_post(arquivo), arquivo.name)

    def test_painel_nao_abre_com_config_vazia(self):
        bot = MagicMock()
        bot.supabase.table.side_effect = RuntimeError("fora do ar")
        with patch.object(web, "_get_bot", lambda: bot), self.assertRaises(RuntimeError):
            web._get_settings_cached("sem-banco")


class Painel(unittest.TestCase):
    def setUp(self):
        self.bot = MagicMock()
        app = flask.Flask("x")
        app.secret_key = "k"
        app.discord_bot = self.bot
        app.register_blueprint(web.web_bp)
        self.erro_cargo = "cargo acima do seu"
        for alvo, nome, valor in (
            (web, "_dashboard_ctx", lambda *a, **k: ({"premium_info": {"status": True}}, None)),
            (web, "_get_settings_cached", lambda i: {"join_role_id": "77"}),
            (web_dashboard, "_dashboard_ctx", lambda *a, **k: ({"premium_info": {"status": True}}, None)),
            (web_dashboard, "_get_settings_cached", lambda i: {"join_role_id": "77"}),
            (web_economia, "_erro_cargo_loja", lambda g, r: self.erro_cargo),
        ):
            p = patch.object(alvo, nome, valor)
            p.start()
            self.addCleanup(p.stop)
        self.c = app.test_client()
        with self.c.session_transaction() as s:
            s["csrf_token"], s["discord_user"] = "t", {"id": "1"}

    def post(self, pagina, dados):
        """Retorna (o que foi salvo ou None, mensagem mostrada)."""
        upsert = self.bot.supabase.table.return_value.upsert
        upsert.reset_mock()
        self.assertEqual(self.c.post(f"/dashboard/9/{pagina}", data=dados).status_code, 302)
        with self.c.session_transaction() as s:
            msg = s.pop("_flashes")[-1][1]
        return (upsert.call_args.args[0] if upsert.called else None), msg

    def test_cargo_so_com_permissao(self):
        recompensa = {"csrf_token": "t", "form_type": "reward_create", "level_required": "10", "role_id": "5"}
        self.assertEqual(self.post("levels", recompensa), (None, self.erro_cargo))
        self.assertIsNone(self.post("levels", {**NIVEIS, "join_role_id": "5"})[0])
        self.assertIsNotNone(self.post("levels", {**NIVEIS, "join_role_id": "77"})[0])  # já estava salvo
        self.erro_cargo = None
        self.assertEqual(self.post("levels", recompensa)[0]["level_required"], 10)

    def test_temporada_prestigio_e_destaques(self):
        extra = {**NIVEIS, "season_role_id": "", "prestige_level": "50", "starboard_channel_id": "8", "starboard_min": "3"}
        canal = MagicMock(spec=discord.TextChannel)
        canal.name = "geral"
        canal.permissions_for.return_value = NS(view_channel=True, send_messages=True, embed_links=False)
        guild = self.bot.get_guild.return_value
        guild.get_channel.return_value = None
        self.assertIsNone(self.post("levels", extra)[0])  # canal de outro servidor
        guild.get_channel.return_value = canal
        self.assertIn("#geral", self.post("levels", extra)[1])  # sem permissão
        canal.permissions_for.return_value.embed_links = True
        salvo = self.post("levels", extra)[0]
        self.assertEqual((salvo["season_role_id"], salvo["prestige_level"], salvo["starboard_channel_id"], salvo["starboard_min"]), (None, 50, "8", 3))
        self.assertEqual(self.post("levels", {**extra, "season_role_id": "5"}), (None, self.erro_cargo))
        self.assertIsNone(self.post("levels", {**extra, "starboard_min": "1"})[0])
        self.assertNotIn("prestige_level", self.post("levels", NIVEIS)[0])  # página antiga não apaga

    def test_limites_dos_niveis(self):
        salvo, _ = self.post("levels", NIVEIS)
        self.assertEqual((salvo["min_xp"], salvo["announce_footer_text"]), (15, ""))
        for ruim in ({"max_xp": "9999"}, {"min_xp": "30"}, {"cooldown": "x"}, {"announce_image": "ftp://x"},
                     {"field_name[]": "A", "field_value[]": ""}):
            salvo, msg = self.post("levels", {**NIVEIS, **ruim})
            self.assertIsNone(salvo, ruim)
            self.assertNotIn("Tente novamente", msg)

    def test_csv_das_punicoes_nao_vira_formula(self):
        texto = web_dashboard._csv_punicoes([{"numero": 1, "reason": "=1+1", "user_id": "5"}], lambda uid: "ana")
        self.assertIn(";ana;5;", texto)
        self.assertIn("'=1+1", texto)

    def test_premium_recusa_multiplicador_absurdo(self):
        for v in ("nan", "inf", "999", "abc"):
            self.assertIsNone(self.post("premium", {"csrf_token": "t", "xp_multiplier": v})[0], v)
        self.assertEqual(self.post("premium", {"csrf_token": "t", "xp_multiplier": "1,5"})[0]["xp_multiplier"], 1.5)

    def test_logs_mostram_e_preservam_o_que_o_discord_gravou(self):
        # /setup grava grupos e o painel do Discord grava números
        cfg = {"log_channels": {"mod": 5, "messages": "6", "msg_edit": 7}}
        atuais = web_dashboard._logs_atuais(cfg)
        self.assertEqual((atuais["mod"], atuais["msg_delete"], atuais["msg_edit"], atuais["mem_ban"]), ("5", "6", "7", ""))
        with patch.object(web_dashboard, "_get_settings_cached", lambda i: cfg):
            form = {"csrf_token": "t", "form_type": "logs", **{f"log_{k}": v for k, v in atuais.items()}}
            salvo, _ = self.post("settings", form)
            self.assertEqual({k: v for k, v in salvo["log_channels"].items() if v},
                             {"mod": "5", "msg_delete": "6", "msg_edit": "7", "msg_bulk": "6", "msg_poll": "6"})
            self.assertEqual(web_dashboard._logs_atuais({"log_channels": {"server": 8}})["srv_role_create"], "8")
            self.bot.get_guild.return_value.get_channel.return_value = None  # canal de outro servidor
            self.assertIsNone(self.post("settings", {**form, "log_voice_join": "99"})[0])

    def test_cargo_de_staff_so_admin_muda(self):
        guild = self.bot.get_guild.return_value
        guild.owner_id = 1
        membro = guild.get_member.return_value
        for admin in (False, True):
            membro.guild_permissions.administrator = admin
            salvo, _ = self.post("settings", {"csrf_token": "t", "form_type": "staff", "poinmod_role_id": "5"})
            self.assertEqual(bool(salvo), admin)

    def test_tribunal_diz_o_que_esta_errado(self):
        base = {"csrf_token": "t", "enabled": "on", "vote_hours": "24"}
        self.assertIn("fórum", self.post("tribunal", base)[1])
        self.assertIn("Prazo", self.post("tribunal", {**base, "forum_channel_id": "3", "vote_hours": "9999"})[1])
        self.assertTrue(self.post("tribunal", {**base, "forum_channel_id": "3"})[0])

    def test_sem_banco_o_perfil_nao_e_salvo_por_cima(self):
        tabela = self.bot.supabase.table.return_value
        tabela.select.return_value.eq.return_value.eq.return_value.execute.side_effect = [
            NS(data=[{"badge_name": "Premium"}]), RuntimeError("fora do ar")]
        self.c.post("/meu-perfil", data={"csrf_token": "t", "bio": "oi"})
        with self.c.session_transaction() as s:
            self.assertIn("Não foi possível", s["_flashes"][-1][1])
        tabela.upsert.assert_not_called()

    def test_blog_link_fixo_e_texto_preservado(self):
        self.assertEqual(web_blog._gerar_slug("Atualização de Março!"), "atualizacao-de-marco")
        tabela = self.bot.supabase.table.return_value
        tabela.select.return_value.eq.return_value.execute.return_value = NS(data=[{"id": 1, "author_id": "1"}])
        post = {"csrf_token": "t", "title": "Novo título", "content": "texto"}
        with patch.object(web_blog, "_is_owner", lambda: True), patch.object(web, "_is_owner", lambda: True), \
                patch.object(web_blog, "_get_bot", web._get_bot), \
                patch.object(web_blog, "render_template", lambda nome, **k: f"{k['erro']}|{k['post']['content']}"):
            self.assertEqual(self.c.post("/admin/blog/editar/1", data=post).status_code, 302)
            self.assertNotIn("slug", tabela.update.call_args.args[0])
            for ruim in ({"csrf_token": "x"}, {"title": "!!"}, {"cover_url": "javascript:1"}):
                r = self.c.post("/admin/blog/novo", data={**post, **ruim})
                self.assertEqual((r.status_code, r.get_data(as_text=True).split("|")[1]), (400, "texto"))
            tabela.insert.assert_not_called()

    def test_erro_do_banco_nao_vaza(self):
        self.bot.supabase.table.return_value.upsert.side_effect = RuntimeError("segredo")
        self.assertNotIn("segredo", self.post("levels", NIVEIS)[1])


class PagamentoMP(unittest.TestCase):
    def aviso(self, http, ativo=False, falha_banco=False):
        loop = asyncio.new_event_loop()
        threading.Thread(target=loop.run_forever, daemon=True).start()
        self.addCleanup(loop.call_soon_threadsafe, loop.stop)
        bot = MagicMock(_loop=loop)
        bot.db._run = AsyncMock(side_effect=RuntimeError if falha_banco else None)
        bot.db.get_premium_status = AsyncMock(return_value={"status": ativo})
        bot.fetch_user = AsyncMock()
        pagamento = {"status": "approved", "transaction_amount": 15, "metadata": {"guild_id": "9", "user_id": "1"}}
        resp = MagicMock(status=http, json=AsyncMock(return_value=pagamento))
        sessao = MagicMock()
        sessao.__aenter__ = AsyncMock(return_value=sessao)
        sessao.get.return_value.__aenter__ = AsyncMock(return_value=resp)
        with patch.object(api, "_validar_assinatura_mp", lambda: True), \
             patch("aiohttp.ClientSession", return_value=sessao), \
             patch.dict("os.environ", {"MP_ACCESS_TOKEN": "x", "FLASK_SECRET_KEY": "k" * 40}):
            c = api.create_flask_app(bot).test_client()
            r = c.post("/webhook/mercadopago", json={"type": "payment", "data": {"id": "1"}})
        return r.status_code, bot.db._run.await_count

    def test_respostas(self):
        self.assertEqual(self.aviso(200), (200, 3))              # registra, ativa e dá a badge
        self.assertEqual(self.aviso(200, ativo=True), (200, 1))  # já ativo: só registra
        self.assertEqual(self.aviso(200, falha_banco=True)[0], 500)
        self.assertEqual(self.aviso(503)[0], 502)
        self.assertEqual(self.aviso(404)[0], 200)


class Bot(unittest.TestCase):
    def test_voz_paga_xp_inteiro_e_conta_o_minuto(self):
        voz = NS(self_mute=False, self_deaf=False, mute=False, deaf=False)
        m = NS(id=1, bot=False, voice=voz, roles=[])
        guild = NS(id=987, afk_channel=None, voice_channels=[NS(id=2, members=[m])], stage_channels=[])
        cfg = {"987": {"voice_multiplier": 1.5, "voice_min_users": "1", "voice_cooldown": "60"}}

        def minuto(agora):
            rows, presentes = [], []
            voice.VoiceXP._collect_guild_rows(None, guild, cfg, agora, rows, presentes, {}, {})
            return rows, len(presentes)

        rows, presentes = minuto(1000)
        self.assertIs(type(rows[0]["exp"]), int)
        self.assertEqual(presentes, 1)
        self.assertEqual(minuto(1010), ([], 1))           # em cooldown: sem XP, mas o minuto conta
        self.assertEqual(len(minuto(1059)[0]), 1)         # o loop adiantou 1s: não perde o minuto

    def test_buscar_tudo_passa_de_mil(self):
        dados = list(range(2500))

        class Consulta:
            def range(self, a, b):
                self.lote = dados[a:b + 1]
                return self

            def execute(self):
                return NS(data=self.lote)

        self.assertEqual(buscar_tudo(Consulta), dados)

    def test_kick_antigo_nao_conta(self):
        agora = discord.utils.utcnow()
        kick = discord.AuditLogAction.kick
        self.assertTrue(logs._recente(NS(action=kick, created_at=agora)))
        self.assertFalse(logs._recente(NS(action=kick, created_at=agora.replace(year=agora.year - 1))))


if __name__ == "__main__":
    unittest.main()
