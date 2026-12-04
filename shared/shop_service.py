# shared/shop_service.py
from __future__ import annotations

import logging

logger = logging.getLogger(__name__)


class ShopService:
    def __init__(self, bot):
        self.bot = bot
        self.db = bot.db
        self.supabase = bot.supabase

    async def get_items(self, guild_id: str) -> list[dict]:
        def _q():
            res = self.supabase.table("shop_items") \
                .select("*") \
                .eq("guild_id", str(guild_id)) \
                .order("price", desc=False) \
                .execute()
            return res.data or []

        try:
            return await self.db._run(_q)
        except Exception as e:
            logger.exception("[ShopService.get_items] guild=%s: %s", guild_id, e)
            return []

    async def buy_item(self, user_id: str, guild_id: str, item_id: int) -> dict:
        """Compra um item. Retorna dict com `ok` e, se ok, `new_balance` e (opcional) `role_id`."""
        def _q():
            res = self.supabase.rpc("buy_shop_item", {
                "p_user_id": str(user_id),
                "p_guild_id": str(guild_id),
                "p_item_id": int(item_id),
            }).execute()
            return res.data or {"ok": False, "error": "rpc_failed"}

        try:
            return await self.db._run(_q)
        except Exception as e:
            logger.exception(
                "[ShopService.buy_item] RPC falhou user=%s guild=%s item=%s: %s",
                user_id, guild_id, item_id, e,
            )
            return {"ok": False, "error": "internal_error"}

    async def get_inventory(self, user_id: str, guild_id: str) -> list[dict]:
        """Retorna o inventário do usuário. Se o item foi deletado (FK órfã), ignora a entrada."""
        def _q():
            res = self.supabase.table("user_inventory") \
                .select("*, shop_items(*)") \
                .eq("user_id", str(user_id)) \
                .eq("guild_id", str(guild_id)) \
                .order("bought_at", desc=True) \
                .execute()
            return res.data or []

        try:
            return await self.db._run(_q)
        except Exception as e:
            logger.exception(
                "[ShopService.get_inventory] user=%s guild=%s: %s",
                user_id, guild_id, e,
            )
            return []