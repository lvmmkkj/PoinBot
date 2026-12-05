"""Validação do ícone (emoji) dos itens da loja, usada pelo bot e pelo site."""
from __future__ import annotations

import re

_CUSTOM = re.compile(r"<a?:\w{2,32}:\d{15,21}>")
_BASE = (
    "\U0001F000-\U0001FAFF\u2300-\u23FF\u2600-\u27BF\u2B00-\u2BFF\u2194-\u21AA"
    "\u25AA-\u25FE\u00A9\u00AE\u203C\u2049\u2122\u2139\u24C2\u3030\u303D\u3297\u3299"
)
_MOD = "\uFE0F\u20E3\U0001F3FB-\U0001F3FF\U000E0020-\U000E007F"
_UM = f"(?:[{_BASE}][{_MOD}]*|[0-9#*]\uFE0F?\u20E3)"
# um único emoji: bandeira (2 letras regionais) ou sequência unida por ZWJ
_UNICODE = re.compile(f"[\U0001F1E6-\U0001F1FF]{{2}}|{_UM}(?:\u200D{_UM})*")


def emoji_valido(texto: str | None) -> bool:
    texto = (texto or "").strip()
    return bool(_CUSTOM.fullmatch(texto) or _UNICODE.fullmatch(texto))
