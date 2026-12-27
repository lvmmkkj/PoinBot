import os
import sys
import unittest
from types import SimpleNamespace as NS
from unittest.mock import AsyncMock, MagicMock

import discord

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from cogs.config.logs import LoggingCog, embed_auditoria  # noqa: E402


class LogCompleto(unittest.IsolatedAsyncioTestCase):
    async def test_edicao_longa_manda_texto_inteiro(self):
        cog = LoggingCog(MagicMock())
        cog._enviar = AsyncMock()
        antes, depois = MagicMock(), MagicMock()
        antes.author.bot = False
        antes.content, depois.content = "a" * 1100 + "X", "a" * 1100 + "Y"
        await cog.on_message_edit(antes, depois)
        completo = cog._enviar.call_args.args[3]
        self.assertIn(antes.content, completo)
        self.assertIn(depois.content, completo)

        antes.content, depois.content = "oi", "ola"
        await cog.on_message_edit(antes, depois)
        self.assertIn("ola", cog._enviar.call_args.args[3])  # o .txt vai sempre

    def test_auditoria(self):
        def entrada(acao, antes, depois):
            return NS(action=getattr(discord.AuditLogAction, acao), before=antes.items(), after=depois.items(),
                      target=NS(id=7, name="logs"), user=NS(name="mod", display_avatar=None), extra=None)

        emb, tipo = embed_auditoria(entrada("webhook_delete", {"name": "Orbs"}, {}))
        self.assertEqual((emb.title, tipo, emb.footer.text), ("Webhook Excluído", "srv_guild", "@mod"))
        self.assertIn("Orbs", emb.description)
        emb, _ = embed_auditoria(entrada("role_update", {"color": "#111111"}, {"color": "#222222"}))
        self.assertIn("#222222", emb.description)
        self.assertIn("#111111", emb.description)
        self.assertIsNone(embed_auditoria(entrada("channel_update", {"position": 1}, {"position": 2})))
        self.assertIsNone(embed_auditoria(entrada("member_move", {}, {})))


if __name__ == "__main__":
    unittest.main()
