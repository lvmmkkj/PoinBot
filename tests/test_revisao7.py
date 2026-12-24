"""/setup: @everyone não vira cargo de gestão e o clique duplo em Aplicar roda uma vez só."""
import asyncio
from unittest.mock import AsyncMock, MagicMock

from cogs.config.setup import SetupView


async def main():
    cog = MagicMock()
    cog.aplicar = AsyncMock(side_effect=lambda **_: asyncio.sleep(0, {}))
    view = SetupView(cog, 1, MagicMock())
    view._build_summary_embed = MagicMock()

    role = MagicMock(id=10)
    role.is_default.return_value = True
    view.role_select._values = [role]
    inter = AsyncMock()
    await view._on_role_select(inter)
    assert view.opts.management_role_id is None

    view.opts.management_role_id = 20
    await asyncio.gather(view._on_confirm(AsyncMock()), view._on_confirm(AsyncMock()))
    assert cog.aplicar.await_count == 1


asyncio.run(main())
print("ok")
