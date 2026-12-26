"""Badges do site, dos posts e do card usam a arte nova e com versão (sem cache antigo)."""
import re
import sys
from pathlib import Path

RAIZ = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(RAIZ))
from flask import Flask  # noqa: E402
from bot import web  # noqa: E402
from cogs.commands import profile  # noqa: E402

app = Flask("x", template_folder=str(RAIZ / "templates"), static_folder=str(RAIZ / "static"))
app.secret_key = "x"
app.register_blueprint(web.web_bp)
assert web.BADGE_ARTES == profile._BADGE_ARTES
with app.test_request_context("/"):
    for url in web.badge_imgs().values():
        assert re.search(r"\?v=[1-9]\d+$", url), url
for arte in web.BADGE_ARTES.values():
    assert (RAIZ / f"assets/emojis/{arte}.png").is_file()
h = web.parse_emojis(":positive: <:premium:1566274385025704088> :gifticon:")
assert h.count("/static/img/icones/") == 2 and "gifticon" in h
for arte in web.POIN_ARTES.values():
    assert (RAIZ / f"static/img/icones/{arte}.webp").is_file()
for t in (RAIZ / "templates").rglob("*.html"):  # todos compilam e nenhum chama lontra sem versão
    s = t.read_text("utf-8")
    app.jinja_env.parse(s)
    assert "/static/img/otters/" not in s, t
c = app.test_client()
for u in ("/", "/comandos", "/faq", "/nao-existe"):
    assert c.get(u).status_code in (200, 404), u
print("ok")
