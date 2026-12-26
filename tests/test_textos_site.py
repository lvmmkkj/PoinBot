"""Comandos citados na ajuda e na documentação do site existem no bot; limites da loja batem com o código."""
import asyncio
import re
import sys
from pathlib import Path
from unittest.mock import MagicMock

RAIZ = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(RAIZ))
import discord  # noqa: E402
from discord.ext import commands  # noqa: E402
from bot.bootstrap import EXTENSIONS, LevelBot  # noqa: E402
from bot.organizar import organizar  # noqa: E402
from shared.shop_service import LIMITE_ITENS  # noqa: E402


async def arvore():
    bot = commands.Bot(command_prefix="!", intents=discord.Intents.all(), help_command=None)
    LevelBot._registrar_emojis(bot)
    bot.db = bot.supabase = MagicMock()
    for e in EXTENSIONS:
        await bot.load_extension(e)
    organizar(bot)
    nomes = set()

    def anda(c):
        nomes.add(c.qualified_name)
        for s in getattr(c, "commands", []):
            anda(s)
    for c in bot.tree.get_commands():
        anda(c)
    return nomes


nomes = asyncio.run(arvore())
ruins = []
fontes = {"lontra.js": re.findall(r"<code>/([a-z][^<]*)</code>", (RAIZ / "static/js/lontra.js").read_text("utf-8")),
          "docs_data.py": re.findall(r"(?:`|\*\*|### )/([a-zà-ú][\wà-ú -]*(?::[^`*]*)?)", (RAIZ / "bot/docs_data.py").read_text("utf-8"))}
for t in ("index", "faq", "premium", "comandos"):
    fontes[t] = re.findall(r"(?:<code>|`)/([a-z][^<`]*)(?:</code>|`)", (RAIZ / f"templates/{t}.html").read_text("utf-8"))
for onde, citados in fontes.items():
    for c in citados:
        c = re.sub(r"\s+\w+:.*", "", c).strip()
        partes = c.split()
        if c not in nomes and not (partes and partes[0] in nomes and not any(n.startswith(partes[0] + " ") for n in nomes)):
            ruins.append((onde, c))
print(sorted(set(ruins)))
for arq in ("templates/premium.html", "bot/docs_data.py", "static/js/lontra.js", "templates/faq.html"):
    assert str(LIMITE_ITENS[True]) in (RAIZ / arq).read_text("utf-8"), arq
assert not ruins
print("ok")
