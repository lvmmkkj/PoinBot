"""Filtro de links do AutoMod. Roda: python tests/test_revisao5.py"""
import os
import sys
import types

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
try:
    import regex  # noqa: F401
except ImportError:  # só a regex personalizada usa o módulo
    sys.modules["regex"] = types.SimpleNamespace(Pattern=object)

from cogs.moderation.automod import _URL_RE, _host_permitido

WL = ["youtube.com"]


def permitido(texto: str) -> bool:
    return all(_host_permitido(h, WL) for h in _URL_RE.findall(texto))


for ok in ("veja https://youtube.com.", "[aqui](https://youtube.com)", "**https://www.youtube.com**",
           "https://youtube.com, depois", "https://youtube.com:443/x"):
    assert permitido(ok), ok
for ruim in (r"https://site-ruim.com\@youtube.com", "https://youtube.com.site-ruim.com",
             "https://youtube.com@site-ruim.com.", "https://site-ruim.com/?youtube.com"):
    assert not permitido(ruim), ruim
print("ok")
