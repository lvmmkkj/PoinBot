import importlib
import os
import sys
import unittest
from types import SimpleNamespace as NS

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from shared.protecoes import Disjuntor, permissoes_graves, riscos_automod  # noqa: E402


class Travas(unittest.TestCase):
    def test_automod(self):
        def cfg(**mod):
            return {"enabled": True, "modules": {"words": {"enabled": True, "actions": ["delete"], **mod}}}

        for ruim in ({"regex": ".*"}, {"banned": ["a"]}):
            self.assertTrue(riscos_automod(cfg(**ruim), {})[0], ruim)
        self.assertEqual(riscos_automod(cfg(banned=["palavrao"], regex="discord[.]gg"), {}), ([], []))
        self.assertTrue(riscos_automod(cfg(actions=["ban"]), {})[1])
        self.assertEqual(riscos_automod({"enabled": False, "modules": {"words": {"enabled": True, "regex": "."}}}, {}), ([], []))

    def test_cargo_e_disjuntor(self):
        self.assertTrue(permissoes_graves(NS(permissions=NS(administrator=True))))
        self.assertFalse(permissoes_graves(NS(permissions=NS(send_messages=True))))
        d = Disjuntor(limite=2)
        self.assertEqual([d.permitir(1), d.permitir(1), d.permitir(1), d.permitir(2)], [True, True, False, True])

    def test_modulos_importam_as_travas(self):
        # import_module: depois de um unload, o atributo no pacote `cogs` some
        for nome in ("mass_actions", "config.joinrole", "commands.leaderboard", "leveling.rewards"):
            m = importlib.import_module(f"cogs.{nome}")
            self.assertIs(m.permissoes_graves, permissoes_graves, m.__name__)


if __name__ == "__main__":
    unittest.main()
