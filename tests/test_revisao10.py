"""/afk: o motivo repetido pelo bot não pode levar link."""
import asyncio
from types import SimpleNamespace
from unittest.mock import AsyncMock

from cogs.utility import afk


def test_aviso_de_afk_sem_link():
    cog = afk.AFKCog(SimpleNamespace(db=None))
    cog._buscar_afk = AsyncMock(return_value=[
        {"motivo": "[Nitro grátis](https://golpe.example/x) discord.gg/abc", "timestamp": 0},
    ])
    canal = SimpleNamespace(id=1, send=AsyncMock())
    membro = SimpleNamespace(id=2, display_name="Fulano")
    assert asyncio.run(cog._avisar_afk(membro, SimpleNamespace(channel=canal), "3"))
    texto = canal.send.await_args.kwargs["embed"].description
    assert "golpe.example" not in texto and "discord.gg" not in texto
    assert "[link removido]" in texto


if __name__ == "__main__":
    test_aviso_de_afk_sem_link()
    print("OK")
