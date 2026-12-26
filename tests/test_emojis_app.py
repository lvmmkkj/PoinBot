"""Troca dos emojis comuns pelos do aplicativo, no corpo que vai para o Discord."""
import asyncio
import json
import sys
from pathlib import Path

RAIZ = Path(__file__).resolve().parent
sys.path.insert(0, str(RAIZ if (RAIZ / "utils").is_dir() else RAIZ.parent))
import discord  # noqa: E402
from discord import ui  # noqa: E402
from discord.http import HTTPClient, Route  # noqa: E402
from utils import emojis_app as ea  # noqa: E402

NOMES = set(ea.COMUNS.values()) | set(ea.ANTIGOS.values())


def ligar():
    ea.ativar({n: f"<:{n}:123456789012345678>" for n in NOMES}, 1)


def test_corpo():
    ligar()
    E = "<:msg_sucesso:123456789012345678>"
    assert ea.trocar("✅ ok `✅` <:positive:1566274397466009691>") == f"{E} ok `✅` {E}"
    assert ea.trocar("👨\u200d💻 🛡️") == "👨\u200d💻 <:conq_defesa:123456789012345678>"
    assert ea.trocar("a" * 1990 + "✅", 2000).endswith("✅")
    emb = discord.Embed(title="✅ T", description="🔗" * 300).add_field(name="🔗", value="x").set_footer(text="🦦 rodapé")
    p = ea.converter({"content": "👋", "embeds": [emb.to_dict()]})
    e = p["embeds"][0]
    assert e["title"].startswith(E) and len(e["description"]) <= 4096 and ea._tamanho_embed(e) <= 6000
    assert e["footer"]["text"] == "🦦 rodapé" and emb.title == "✅ T" and emb.fields[0].name == "🔗"
    v = ui.LayoutView()
    linha = ui.ActionRow()
    linha.add_item(ui.Button(label="Regras 📏", custom_id="a"))
    linha.add_item(ui.Button(label="Ok", emoji="✅", custom_id="b"))
    v.add_item(ui.Container(ui.TextDisplay("✅ " * 900), linha))
    c = ea.converter({"components": v.to_components()})["components"]
    assert ea._textos(c) <= 4000 and E in c[0]["components"][0]["content"]
    b1, b2 = c[0]["components"][1]["components"]
    assert b1["label"] == "Regras" and b1["emoji"]["name"] == "y_regras" and b2["emoji"]["name"] == "msg_sucesso"
    with ea.texto_original():
        assert ea.converter({"content": "✅"}) == {"content": "✅"}
    assert ea.converter({"type": 9, "data": {"title": "✏️ Editar"}})["data"]["title"] == "Editar"


def test_gancho():
    """Só mensagem é trocada; canal criado com emoji no nome não."""
    ligar()
    vistos = []
    antigo = HTTPClient.request

    async def falso(self, route, *, form=None, **kw):
        vistos.append(kw.get("json") or json.loads(form[0]["value"]))

    del HTTPClient._emojis_app
    HTTPClient.request = falso
    try:
        ea._instalar_gancho()
        http = HTTPClient.__new__(HTTPClient)

        async def rodar():
            await http.request(Route("POST", "/channels/{channel_id}/messages", channel_id=1), json={"content": "✅"})
            await http.request(Route("PATCH", "/channels/{channel_id}/messages/{message_id}", channel_id=1, message_id=2),
                               form=[{"name": "payload_json", "value": '{"content": "✅"}'}])
            await http.request(Route("POST", "/guilds/{guild_id}/channels", guild_id=1), json={"name": "✅"})

        asyncio.run(rodar())
    finally:
        HTTPClient.request = antigo
    assert ["msg_sucesso" in str(v) for v in vistos] == [True, True, False], vistos


if __name__ == "__main__":
    test_corpo()
    test_gancho()
    print("ok")
