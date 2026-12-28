import unittest
from datetime import datetime, timedelta, timezone

from shared.voto import novo_fim


class Voto(unittest.TestCase):
    def test_acumula_ate_o_teto(self):
        agora = datetime(2026, 12, 28, tzinfo=timezone.utc)
        h = lambda n: agora + timedelta(hours=n)
        self.assertEqual(novo_fim(None, agora), h(12))
        self.assertEqual(novo_fim(h(-3).isoformat(), agora), h(12))
        self.assertEqual(novo_fim(h(12).isoformat(), agora), h(24))
        self.assertEqual(novo_fim(h(20).isoformat(), agora), h(24))


if __name__ == "__main__":
    unittest.main()
