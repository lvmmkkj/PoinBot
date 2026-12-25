# shared/shop_service.py
from __future__ import annotations

import logging
from datetime import datetime, timezone

logger = logging.getLogger(__name__)


def _agora() -> str:
    """Agora em UTC sem o "+00:00" (o "+" atrapalha nos filtros da URL)."""
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def ler_data(valor) -> datetime | None:
    """ISO do Supabase -> datetime com fuso. Texto inválido vira None."""
    if not valor:
        return None
    if isinstance(valor, datetime):
        return valor if valor.tzinfo else valor.replace(tzinfo=timezone.utc)
    try:
        dt = datetime.fromisoformat(str(valor).replace("Z", "+00:00"))
    except ValueError:
        return None
    return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)


def promocao_ativa(item: dict, agora: datetime | None = None) -> bool:
    if item.get("sale_price") is None:
        return False
    agora = agora or datetime.now(timezone.utc)
    inicio, fim = ler_data(item.get("sale_starts_at")), ler_data(item.get("sale_ends_at"))
    return (inicio is None or inicio <= agora) and (fim is None or fim > agora)


def preco_atual(item: dict, agora: datetime | None = None) -> int:
    """Preço cobrado agora (mesma regra do buy_shop_item_v2)."""
    try:
        if promocao_ativa(item, agora):
            return int(item["sale_price"])
        return int(item.get("price") or 0)
    except (TypeError, ValueError):
        return 0


def fmt_duracao(horas) -> str:
    try:
        horas = int(horas or 0)
    except (TypeError, ValueError):
        return ""
    if horas <= 0:
        return ""
    if horas % 24 == 0:
        dias = horas // 24
        return f"{dias} dia" + ("s" if dias > 1 else "")
    return f"{horas} hora" + ("s" if horas > 1 else "")


LIMITE_ITENS = {False: 25, True: 200}  # por servidor: grátis / Premium
# Campos que só o Premium pode preencher no painel
CAMPOS_PREMIUM = ("category", "use_xp", "use_role_id", "use_coins_max", "required_role_id", "required_item_id")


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
        """Compra um item (confere nível, limite e promoção no banco).

        Retorna dict com `ok` e, se ok, `new_balance`, `price`, `role_id`,
        `expires_at` (cargo temporário) e `notify_channel_id`.
        """
        def _q():
            res = self.supabase.rpc("buy_shop_item_v2", {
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

    async def undo_purchase(self, user_id: str, guild_id: str, item_id: int) -> int | None:
        """Desfaz a compra recém-feita. Retorna o novo saldo, ou None se não deu."""
        try:
            res = await self.db._run(lambda: self.supabase.rpc("undo_shop_purchase", {
                "p_user_id": str(user_id), "p_guild_id": str(guild_id), "p_item_id": int(item_id),
            }).execute())
            return None if res.data is None else int(res.data)
        except Exception as e:
            logger.warning("[ShopService.undo_purchase] user=%s item=%s: %s", user_id, item_id, e)
            return None

    async def _rpc(self, nome: str, params: dict):
        try:
            res = await self.db._run(lambda: self.supabase.rpc(nome, params).execute())
            return res.data
        except Exception as e:
            logger.exception("[ShopService.%s] %s: %s", nome, params, e)
            return None

    async def use_item(self, user_id, guild_id, inv_id: int) -> dict:
        return await self._rpc("use_shop_item", {
            "p_user_id": str(user_id), "p_guild_id": str(guild_id), "p_inv_id": inv_id,
        }) or {"ok": False, "error": "internal_error"}

    async def sell_item(self, user_id, guild_id, inv_id: int) -> dict:
        return await self._rpc("sell_shop_item", {
            "p_user_id": str(user_id), "p_guild_id": str(guild_id), "p_inv_id": inv_id,
        }) or {"ok": False, "error": "internal_error"}

    async def gift_item(self, de, para, guild_id, inv_id: int) -> bool:
        return bool(await self._rpc("gift_shop_item", {
            "p_from": str(de), "p_to": str(para), "p_guild_id": str(guild_id), "p_inv_id": inv_id,
        }))

    async def trade_item(self, vendedor, comprador, guild_id, inv_id: int, preco: int, recebe: int) -> dict:
        return await self._rpc("trade_shop_item", {
            "p_seller": str(vendedor), "p_buyer": str(comprador), "p_guild_id": str(guild_id),
            "p_inv_id": inv_id, "p_price": preco, "p_received": recebe,
        }) or {"ok": False, "error": "internal_error"}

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

    async def get_expired_roles(self, limite: int = 200) -> list[dict]:
        """Compras de cargo temporário que venceram e ainda não foram retiradas."""
        def _q():
            res = (
                self.supabase.table("user_inventory")
                .select("id, user_id, guild_id, role_id, expires_at")
                .lt("expires_at", _agora())
                .is_("role_removed_at", "null")
                .order("expires_at").limit(limite).execute()
            )
            return res.data or []

        try:
            return await self.db._run(_q)
        except Exception as e:
            logger.exception("[ShopService.get_expired_roles] %s", e)
            return []

    async def has_active_role(self, user_id: str, guild_id: str, role_id: str) -> bool:
        """True se outra compra do mesmo cargo ainda vale (renovação ou compra permanente)."""
        def _q():
            res = (
                self.supabase.table("user_inventory")
                .select("id")
                .eq("user_id", str(user_id)).eq("guild_id", str(guild_id))
                .eq("role_id", str(role_id)).is_("role_removed_at", "null")
                .or_(f"expires_at.is.null,expires_at.gt.{_agora()}")
                .limit(1).execute()
            )
            return bool(res.data)

        return await self.db._run(_q)

    async def mark_role_removed(self, inventory_id: int) -> None:
        def _q():
            (
                self.supabase.table("user_inventory")
                .update({"role_removed_at": _agora()})
                .eq("id", int(inventory_id)).execute()
            )

        await self.db._run(_q)

    async def keep_role_on_expiry(self, user_id: str, guild_id: str, item_id: int) -> None:
        """A pessoa já tinha o cargo antes da compra: o vencimento não deve tirá-lo."""
        def _q():
            res = (
                self.supabase.table("user_inventory")
                .select("id")
                .eq("user_id", str(user_id)).eq("guild_id", str(guild_id))
                .eq("item_id", int(item_id)).is_("role_removed_at", "null")
                .order("bought_at", desc=True).limit(1).execute()
            )
            return res.data[0]["id"] if res.data else None

        inv_id = await self.db._run(_q)
        if inv_id:
            await self.mark_role_removed(inv_id)
