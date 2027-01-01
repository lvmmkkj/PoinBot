import os
import unittest
from unittest.mock import AsyncMock, MagicMock

os.environ.setdefault("FLASK_SECRET_KEY", "x" * 40)

from cogs.config.setup import COMPONENTES, EXTRAS, SetupCog, SetupOptions, SetupView  # noqa: E402


class Setup(unittest.IsolatedAsyncioTestCase):
    async def test_painel_explica_tudo_e_cabe_no_discord(self):
        view = SetupView(MagicMock(), 1, MagicMock())
        emb = view.build_embed()
        for nome, texto in COMPONENTES.values():
            self.assertIn(texto, emb.description)
        self.assertLessEqual(len(emb.description), 4096)
        self.assertFalse(any(getattr(view.opts, a) for a in EXTRAS))

    async def test_nao_mexe_no_que_ja_esta_ligado(self):
        bot = MagicMock()
        bot.db.get_guild_settings = AsyncMock(return_value={
            "boas_vindas": {"entrada": {"on": True}}, "automod_config": {"enabled": True},
            "armadilha": {"on": True}, "tribunal_config": {"enabled": True}})
        bot.db.upsert_guild_settings = AsyncMock()
        opts = SetupOptions()
        for extra in EXTRAS:
            setattr(opts, extra, True)
        result = {"extras": []}
        await SetupCog(bot)._aplicar_extras(MagicMock(), opts, [], result)
        bot.db.upsert_guild_settings.assert_not_awaited()
        self.assertEqual(len(result["extras"]), 4)


if __name__ == "__main__":
    unittest.main()
