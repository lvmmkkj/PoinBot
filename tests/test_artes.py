import asyncio
import unittest
import io
import os
import sys
from unittest.mock import MagicMock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import discord
from discord.ext import commands
from PIL import Image

from utils import artes


def img(w, h, fmt="PNG"):
    b = io.BytesIO()
    Image.new("RGBA", (w, h)).save(b, fmt)
    return b.getvalue()


def recusa(dados):
    try:
        artes.preparar_imagem(dados)
    except ValueError:
        return True
    return False


assert Image.open(io.BytesIO(artes.preparar_imagem(img(3200, 900)))).size == (1600, 450)
assert recusa(img(100, 100)) and recusa(b"<html>") and recusa(img(900, 400, "GIF"))
assert artes.mudar_status(MagicMock(**{"table.return_value.update.return_value.eq.return_value.eq.return_value.execute.return_value.data": []}), 1, "pendente", "aprovada") is None

cheio = MagicMock(**{"table.return_value.select.return_value.eq.return_value.eq.return_value.execute.return_value.data": [{}] * 3})
try:
    artes.enviar(cheio, "1", "n", "t", "Anime", b"x", artes.MAX_PENDENTES_CANDIDATO)
    raise AssertionError("candidato passou do limite")
except ValueError:
    pass


sb = MagicMock()
artes.bloquear(sb, "1", "abuso", "2")
assert sb.table.return_value.update.call_args_list.count((({"status": "retirada"},), {})) == 2


async def main():
    bot = commands.Bot(command_prefix="!", intents=discord.Intents.none())
    await bot.load_extension("cogs.artes")
    guild = discord.Object(id=artes.COMUNIDADE_ID)
    grupo = bot.tree.get_command("arte", guild=guild)
    assert bot.tree.get_command("arte") is None  # não vira comando global
    assert len(grupo.commands) == 8
    grupo.to_dict(bot.tree)


class Artes(unittest.TestCase):
    def test_artes(self):
        asyncio.run(main())


if __name__ == "__main__":
    unittest.main()
