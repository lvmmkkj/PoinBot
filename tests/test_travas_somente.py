"""Comandos só em certos canais: trava o resto, libera threads do canal e a equipe."""
import asyncio
from unittest.mock import AsyncMock, MagicMock

from cogs.config.command_block import PainelPrincipal
from shared.travas import avaliar, payload_somente


def pode(cfg, canais, staff=False):
    return avaliar(cfg, qualified="ranking", root="ranking", channel_ids=canais, role_ids=[], is_staff=staff) is None


async def main():
    cfg = payload_somente({}, [10])
    assert pode(cfg, ["10"]) and pode(cfg, ["99", "10"]) and not pode(cfg, ["20"]) and pode(cfg, ["20"], staff=True)
    assert avaliar(cfg, qualified="ajuda", root="ajuda", channel_ids=["20"], role_ids=[], is_staff=False) is None
    assert pode(payload_somente(cfg, []), ["20"])
    cog, guild = MagicMock(), MagicMock(icon=None)
    cog._limpar_fantasmas = AsyncMock(return_value=cfg)
    guild.get_channel.return_value = None
    emb = await PainelPrincipal(cog, 1, guild).build_embed()
    assert "Comandos só em" in emb.description and "<#10>" in emb.description and "<#*>" not in emb.description
    print("ok")


asyncio.run(main())
