"""Retrospectiva (datas, desconto do ano anterior, imagem) e /api/status."""
import os
import unittest
from datetime import date
from unittest import mock

from PIL import Image

os.environ.setdefault("FLASK_SECRET_KEY", "x" * 40)

from bot import web  # noqa: E402
from bot.internal_api import create_flask_app  # noqa: E402
from cogs import retrospectiva as r  # noqa: E402


class Retro(unittest.TestCase):
    def test_quando_abre(self):
        self.assertEqual(r.ano_aberto(date(2026, 12, 1)), 2026)
        self.assertEqual(r.ano_aberto(date(2027, 1, 31)), 2026)
        self.assertIsNone(r.ano_aberto(date(2027, 2, 1)))

    def test_desconta_o_ano_anterior(self):
        base = {"message_count": 100, "voice_seconds": 50, "wins": 3, "exp": 900, "prestige": 0}
        atual = {"message_count": 150, "voice_seconds": 40, "wins": 5, "exp": 1000, "prestige": 0}
        d = r.descontar(atual, base)
        self.assertEqual((d["message_count"], d["voice_seconds"], d["wins"], d["exp"]), (50, 0, 2, 100))
        self.assertEqual(r.descontar({**atual, "prestige": 1, "exp": 300}, base)["exp"], 300)  # recomeçou do zero
        self.assertEqual(r.descontar(atual, None)["exp"], 1000)

    def test_imagem(self):
        for d in ({}, {"exp": 10**9, "message_count": 10**8, "posicao": 12345, "membros": 99999, "voice_seconds": 10**8}):
            img = Image.open(r.desenhar(2026, "W" * 60, "Servidor " * 20, d, b"lixo"))
            self.assertEqual(img.size, (r.W, r.H))


class Status(unittest.TestCase):
    def test_so_bots_publicos_e_sem_erro_interno(self):
        apps = [{"id": "poinbot", "nome": "x", "online": True, "ram": "1MB/2MB", "ram_pct": 50, "cpu": "1%", "inicio": None, "desde": "1h"},
                {"id": "outro", "nome": "segredo", "online": True, "ram": "1", "ram_pct": 1, "cpu": "1", "inicio": None, "desde": "1h"}]
        bot = mock.MagicMock()
        with mock.patch.object(web, "_discloud_apps", return_value=apps), \
                mock.patch.dict(web._DISCLOUD_CACHE, {"erro": "HTTPError token"}):
            resp = create_flask_app(bot).test_client().get("/api/status")
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(resp.headers["Access-Control-Allow-Origin"], "https://yngs.dev")
        self.assertNotIn("segredo", resp.text)
        self.assertNotIn("HTTPError", resp.text)
        self.assertEqual([b["online"] for b in resp.json["bots"]], [True, None, None])
        self.assertTrue(resp.json["desatualizado"])


if __name__ == "__main__":
    unittest.main()


def test_nome_sem_quadradinho():
    from cogs.retrospectiva import _fonte, _legivel

    fonte = _fonte("Fredoka-Medium.ttf", 38)
    assert _legivel("「🎮」 Respawn-Point? 🎮", fonte) == "Respawn-Point?"
    assert _legivel("𝓡𝓮𝓼𝓹𝓪𝔀𝓷 ações", fonte) == "Respawn ações"
    assert _legivel("🎮👾", fonte) == ""
