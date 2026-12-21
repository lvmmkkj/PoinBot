"""Rodar na raiz: python -m unittest tests.test_anuncio"""
import unittest
from types import SimpleNamespace as NS
from unittest.mock import AsyncMock

import discord

from cogs.leveling.rewards import testar_anuncio

MEMBRO = NS(
    mention="<@1>", name="ana", guild=NS(name="Servidor"),
    display_avatar=NS(url="https://exemplo.com/a.png"),
)


def erro_http(cls, status):
    return cls(NS(status=status, reason="x"), {"code": 0, "message": "Not a well formed URL."})


class TestarAnuncio(unittest.IsolatedAsyncioTestCase):
    async def test_cada_estilo(self):
        for tipo, chave in (("embed", "embed"), ("modern", "view"), ("text", "content"), ("xx", "embed")):
            enviar = AsyncMock()
            self.assertIsNone(await testar_anuncio(enviar, MEMBRO, {"announce_type": tipo}))
            self.assertEqual(list(enviar.call_args.kwargs), [chave])

    async def test_variaveis_e_campos(self):
        enviar = AsyncMock()
        await testar_anuncio(enviar, MEMBRO, {
            "announce_message": "{name} {level} {server}",
            "announce_fields": [{"name": "N", "value": "{level}", "inline": True}],
        })
        emb = enviar.call_args.kwargs["embed"]
        self.assertEqual(emb.description, "ana 10 Servidor")
        self.assertEqual((emb.fields[0].value, emb.fields[0].inline), ("10", True))

    async def test_erros_legiveis(self):
        recusado = AsyncMock(side_effect=erro_http(discord.HTTPException, 400))
        self.assertIn("well formed", await testar_anuncio(recusado, MEMBRO, {}))
        fechada = AsyncMock(side_effect=erro_http(discord.Forbidden, 403))
        self.assertIn("DMs", await testar_anuncio(fechada, MEMBRO, {}))


if __name__ == "__main__":
    unittest.main()
