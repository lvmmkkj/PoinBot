"""/listanegra: escolher cargo/canal atualiza o painel, não a mensagem do seletor."""
import asyncio
from unittest.mock import AsyncMock, MagicMock

from cogs.config.blacklist import BlacklistPanel


async def main():
    for botao in ("btn_roles", "btn_channels"):
        cog = MagicMock()
        cog.db.get_guild_settings = AsyncMock(return_value={})
        cog.db.upsert_guild_settings = AsyncMock()
        cog.build_main_embed = AsyncMock(return_value="novo")
        painel = BlacklistPanel(cog, 1)
        painel.message = AsyncMock()
        clique = AsyncMock()
        await getattr(painel, botao).callback(clique)
        select = clique.response.send_message.call_args.kwargs["view"].children[0]
        select._values = [MagicMock(id=5, mention="x")]
        escolha = AsyncMock()
        await select.callback(escolha)
        cog.db.upsert_guild_settings.assert_awaited_once()
        painel.message.edit.assert_awaited_once_with(embed="novo", view=painel)
        clique.edit_original_response.assert_not_awaited()
    print("ok")


asyncio.run(main())
