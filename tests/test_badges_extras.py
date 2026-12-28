"""Insígnias criadas pelo dono: validação e exibição no site."""
import io
from unittest.mock import MagicMock

from PIL import Image

import bot.web
from shared import badges


def png(lado=300):
    b = io.BytesIO()
    Image.new("RGBA", (lado, lado), "red").save(b, "PNG")
    return b.getvalue()


def falha(f, *a):
    try:
        f(*a)
    except ValueError:
        return True
    return False


sb = MagicMock()
sb.table().select().execute.return_value.data = []
sb.storage.from_().get_public_url.return_value = "https://x/badges/mestre.png?"
assert Image.open(io.BytesIO(badges.preparar(png()))).size == (128, 128)
assert falha(badges.preparar, b"nao e imagem")
assert falha(badges.criar, sb, "a,b", "", png())
assert falha(badges.criar, sb, "staff", "", png())  # colide com fixa
assert badges.criar(sb, "  Mestre   XP ", "Top", png()) == "Mestre XP"
assert bot.web.badge_img("Mestre XP") == "https://x/badges/mestre.png"
assert bot.web.badge_desc("Mestre XP") == "Top"
assert falha(badges.apagar, sb, "Staff")
print("OK")
