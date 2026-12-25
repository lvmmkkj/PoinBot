"""Scan de conquistas: falha não perde o período; passa de 1000 linhas."""
import asyncio
from types import SimpleNamespace

from cogs.conquistas import Conquistas


class Consulta:
    def __init__(self, linhas): self.linhas = linhas
    def __getattr__(self, _nome): return lambda *a, **k: self
    def range(self, ini, fim):
        return Consulta(self.linhas[ini:fim + 1])
    def execute(self): return SimpleNamespace(data=self.linhas)


async def main():
    linhas = [{"guild_id": "1", "user_id": str(i)} for i in range(1500)]
    vistos, quebrado = [], [True]

    async def _run(fn, **_k):
        if quebrado[0]:
            raise RuntimeError("banco fora")
        return fn()

    async def verificar(gid, uid, row): vistos.append(uid)

    antes = SimpleNamespace(isoformat=lambda: "x")
    cog = SimpleNamespace(
        _ultimo_scan=antes, _em_call={"1": {"7"}}, verificar=verificar,
        db=SimpleNamespace(_run=_run),
        bot=SimpleNamespace(supabase=SimpleNamespace(table=lambda _n: Consulta(linhas))),
    )
    await Conquistas.scan_loop.coro(cog)
    assert cog._ultimo_scan is antes and cog._em_call == {"1": {"7"}}

    quebrado[0] = False
    await Conquistas.scan_loop.coro(cog)
    assert cog._ultimo_scan is not antes and cog._em_call == {}
    assert len(vistos) == 1500
    print("OK")


asyncio.run(main())
