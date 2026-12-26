"""Troca de ícone e banner por data."""
import asyncio
import json
import sys
import tempfile
from datetime import date
from pathlib import Path
from types import SimpleNamespace as NS

RAIZ = Path(__file__).resolve().parent
sys.path.insert(0, str(RAIZ if (RAIZ / "cogs").is_dir() else RAIZ.parent))
from cogs import aparencia as ap  # noqa: E402


def test_datas():
    cfg = json.loads((ap.PASTA / "datas.json").read_text(encoding="utf-8"))["datas"]
    assert [ap.pascoa(a) for a in (2024, 2025, 2026, 2027)] == [
        date(2024, 3, 31), date(2025, 4, 20), date(2026, 4, 5), date(2027, 3, 28)]
    vale = lambda n, *d: ap.vale_hoje(cfg[n], date(*d))  # noqa: E731
    assert vale("natal", 2026, 12, 26) and not vale("natal", 2026, 12, 28)
    assert vale("ano_novo", 2026, 12, 31) and vale("ano_novo", 2027, 1, 1) and not vale("ano_novo", 2027, 1, 4)
    assert vale("carnaval", 2027, 2, 9) and not vale("carnaval", 2027, 2, 11)
    assert vale("pascoa", 2027, 3, 28)
    assert ap.data_ativa({}, "icone", date(2027, 1, 1)) is None  # sem "datas" não derruba a troca


def test_troca_e_volta():
    trocas = []

    class Eu:
        id = 1

        async def edit(self, **campos):
            trocas.append(campos)

    async def fetch_user(_id):
        return NS(avatar=None, banner=None)

    antiga = ap.PASTA
    with tempfile.TemporaryDirectory() as pasta:
        ap.PASTA = Path(pasta)
        try:
            for nome in ("padrao", "natal"):
                (ap.PASTA / nome).mkdir()
                (ap.PASTA / nome / "icone.png").write_bytes(nome.encode())
            cog = ap.Aparencia(NS(user=Eu(), fetch_user=fetch_user))
            natal, normal = {"testar": "natal", "datas": {}}, {"testar": "", "datas": {}}
            rodar = lambda cfg, tipo: asyncio.run(cog._aplicar(cfg, tipo))  # noqa: E731
            rodar(natal, "icone")
            rodar(natal, "icone")  # já aplicado: não repete
            rodar(normal, "icone")
            assert trocas == [{"avatar": b"natal"}, {"avatar": b"padrao"}]
            trocas.clear()
            (ap.PASTA / "natal" / "banner.png").write_bytes(b"b")
            rodar(natal, "banner")  # não sabe o normal: não arrisca
            assert trocas == []
            rodar(normal, "banner")  # anota que o bot não tem banner
            rodar(natal, "banner")
            rodar(normal, "banner")
            assert trocas == [{"banner": b"b"}, {"banner": None}]
        finally:
            ap.PASTA = antiga


if __name__ == "__main__":
    test_datas()
    test_troca_e_volta()
    print("ok")
