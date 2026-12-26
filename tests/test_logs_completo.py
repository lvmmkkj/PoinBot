import os
import sys
import unittest
from unittest.mock import AsyncMock, MagicMock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from cogs.config.logs import LoggingCog  # noqa: E402


class LogCompleto(unittest.IsolatedAsyncioTestCase):
    async def test_edicao_longa_manda_texto_inteiro(self):
        cog = LoggingCog(MagicMock())
        cog._enviar = AsyncMock()
        antes, depois = MagicMock(), MagicMock()
        antes.author.bot = False
        antes.content, depois.content = "a" * 600 + "X", "a" * 600 + "Y"
        await cog.on_message_edit(antes, depois)
        completo = cog._enviar.call_args.args[3]
        self.assertIn(antes.content, completo)
        self.assertIn(depois.content, completo)

        antes.content, depois.content = "oi", "ola"
        await cog.on_message_edit(antes, depois)
        self.assertIsNone(cog._enviar.call_args.args[3])


if __name__ == "__main__":
    unittest.main()
