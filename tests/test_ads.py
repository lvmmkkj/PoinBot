"""Rodar na raiz: python -m unittest tests.test_ads"""
import os
import unittest
from unittest.mock import MagicMock, patch

import flask

import bot.web as web

CLIENT = "ca-pub-1234567890123456"


class Anuncios(unittest.TestCase):
    def setUp(self):
        app = flask.Flask("x", template_folder=os.path.abspath("templates"))
        app.secret_key = "k"
        app.discord_bot = MagicMock()
        app.register_blueprint(web.web_bp)
        self.c = app.test_client()

    def csp(self, url):
        return self.c.get(url).headers["Content-Security-Policy"]

    def test_desligado_por_padrao(self):
        with patch.dict(os.environ, {"ADSENSE_CLIENT": "", "ADSENSE_SLOT": ""}):
            self.assertEqual(self.c.get("/ads.txt").status_code, 404)
            self.assertIn("frame-src 'none'", self.csp("/dashboard/9/nada"))

    def test_ligado_so_afrouxa_paginas_com_anuncio(self):
        with patch.dict(os.environ, {"ADSENSE_CLIENT": CLIENT, "ADSENSE_SLOT": "123"}):
            self.assertEqual(self.c.get("/ads.txt").get_data(as_text=True),
                             "google.com, pub-1234567890123456, DIRECT, f08c47fec0942fa0\n")
            self.assertIn("frame-src https:", self.csp("/dashboard/9/nada"))
            self.assertIn("frame-src 'none'", self.csp("/ads.txt"))
            for com in ("/", "/blog", "/blog/x", "/docs/premium", "/faq"):
                self.assertTrue(web._COM_ANUNCIO.fullmatch(com), com)
            for sem in ("/premium", "/termos", "/admin/blog", "/auth/discord", "/perfil/1"):
                self.assertFalse(web._COM_ANUNCIO.fullmatch(sem), sem)


if __name__ == "__main__":
    unittest.main()
