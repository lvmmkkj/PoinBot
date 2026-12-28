import unittest

from bot.web_perfil_extra import escolher_destaques, montar_album


class PerfilExtra(unittest.TestCase):
    def test_album_e_destaques(self):
        album = montar_album({"podio"}, [{"level": 7, "message_count": 40}, {"level": 3, "message_count": 150}])
        por_id = {c["id"]: c for c in album}
        self.assertTrue(por_id["nivel_5"]["ganha"] and por_id["msg_100"]["ganha"] and por_id["podio"]["ganha"])
        self.assertEqual((por_id["nivel_10"]["valor"], por_id["nivel_10"]["pct"]), (7, 70))
        pedidos = ["podio", "nivel_100", "podio", "x", "nivel_5", "msg_100", "nivel_10"]
        self.assertEqual(escolher_destaques(pedidos, album), ["podio", "nivel_5", "msg_100"])


if __name__ == "__main__":
    unittest.main()
