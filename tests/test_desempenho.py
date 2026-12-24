import os
import threading
import time
import unittest
from unittest import mock

os.environ.setdefault("FLASK_SECRET_KEY", "x" * 40)

from bot import web  # noqa: E402
from bot.internal_api import create_flask_app  # noqa: E402


class Desempenho(unittest.TestCase):
    def setUp(self):
        self.app = create_flask_app(mock.MagicMock())

    def test_estatico_sem_cookie(self):
        r = self.app.test_client().get("/static/img/otters/wave.png")
        self.assertEqual(r.status_code, 200)
        self.assertNotIn("Set-Cookie", r.headers)
        self.assertNotIn("Cookie", r.headers.get("Vary", ""))
        r.close()

    def test_ranking_vencido_responde_na_hora_e_atualiza_atras(self):
        feito = threading.Event()
        web._ranking_cache.update(ts=0.0, pagina={"top_users": [], "top_servers": [],
                                                  "total_servers": 7, "total_users": 7})

        def lento(bot):
            time.sleep(0.3)
            feito.set()

        with mock.patch.object(web, "_montar_ranking", side_effect=lento), \
                mock.patch.object(web, "render_template", return_value="ok"):
            inicio = time.time()
            r = self.app.test_client().get("/ranking")
            self.assertEqual(r.status_code, 200)
            self.assertLess(time.time() - inicio, 0.25)
            self.assertTrue(feito.wait(2))
        web._ranking_cache.update(ts=0.0, pagina=None)


if __name__ == "__main__":
    unittest.main()
