"""Rodar na raiz: python -m unittest tests.test_auditoria_sem_alvo"""
import unittest
from unittest.mock import MagicMock

from cogs.config.logs import embed_auditoria


class SemAlvo(unittest.TestCase):
    def test_auditoria_sem_id_do_alvo_nao_quebra(self):
        class Entrada:
            action = MagicMock()
            user = None
            reason = None
            extra = None
            before, after = {}, {}

            @property
            def target(self):
                raise TypeError("int() argument must be ... not 'NoneType'")

        Entrada.action.name = "channel_update"
        embed_auditoria(Entrada())


if __name__ == "__main__":
    unittest.main()
