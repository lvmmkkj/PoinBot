import unittest
from unittest.mock import MagicMock, patch

from flask import Flask

from bot import web_blog
from bot.web import web_bp
from cogs.minigames import TETO_DIARIO, _sob_o_teto, _xp_hoje


class Revisao3(unittest.TestCase):
    def test_teto_diario_dos_mini_games(self):
        xp, chave = _sob_o_teto("g", "u", 25)
        self.assertEqual(xp, 25)
        _xp_hoje.set(chave, TETO_DIARIO - 10)
        self.assertEqual(_sob_o_teto("g", "u", 25)[0], 10)
        _xp_hoje.set(chave, TETO_DIARIO)
        self.assertEqual(_sob_o_teto("g", "u", 25)[0], 0)

    def test_blog_recusa_quem_nao_entrou(self):
        app = Flask(__name__)
        app.secret_key = "x"
        app.register_blueprint(web_bp)
        with patch.object(web_blog, "_get_bot", return_value=MagicMock()):
            self.assertEqual(app.test_client().get("/admin/blog").status_code, 403)
            self.assertEqual(app.test_client().post("/admin/blog/deletar/1").status_code, 403)


if __name__ == "__main__":
    unittest.main()
