# shared/economy_service.py
from __future__ import annotations

import logging

from shared.cache import TTLCache

logger = logging.getLogger(__name__)

_config_cache = TTLCache(ttl=120, max_size=2000)

DEFAULT_CONFIG = {
    "currency_symbol": "🪙", "daily_amount": 100, "work_amount": 75,
    "daily_cooldown_hours": 24, "work_cooldown_hours": 4,
}


class EconomyService:
    def __init__(self, bot):
        self.bot = bot
        self.db = bot.db
        self.supabase = bot.supabase

    async def get_config(self, guild_id: str) -> dict:
        cache_key = f"econf:{guild_id}"
        cached = _config_cache.get(cache_key)
        if cached is not None:
            return cached

        def _q():
            res = self.supabase.table("guild_config") \
                .select("*").eq("guild_id", str(guild_id)).execute()
            return {**DEFAULT_CONFIG, **(res.data[0] if res.data else {})}

        try:
            data = await self.db._run(_q)
            _config_cache.set(cache_key, data)
            return data
        except Exception as e:
            logger.exception(
                "[EconomyService.get_config] guild=%s: %s", guild_id, e,
            )
            return dict(DEFAULT_CONFIG)

    def invalidate_config(self, guild_id: str) -> None:
        _config_cache.invalidate(f"econf:{guild_id}")

    async def get_balance(self, user_id: str, guild_id: str) -> int:
        def _q():
            res = self.supabase.table("user_economy") \
                .select("balance").eq("user_id", str(user_id)) \
                .eq("guild_id", str(guild_id)).execute()
            return int(res.data[0]["balance"]) if res.data else 0

        try:
            return await self.db._run(_q)
        except Exception as e:
            logger.exception(
                "[EconomyService.get_balance] user=%s guild=%s: %s",
                user_id, guild_id, e,
            )
            return 0

    async def _registrar_transacao(
        self, user_id: str, guild_id: str, amount: int,
        tipo: str, meta: dict | None = None,
    ) -> None:
        """Insere o registro em `economy_transactions` (best-effort, não falha o caller)."""
        try:
            await self.db._run(lambda: self.supabase.table("economy_transactions").insert({
                "user_id": str(user_id),
                "guild_id": str(guild_id),
                "amount": int(amount),
                "type": tipo,
                "meta": meta or {},
            }).execute())
        except Exception as e:
            logger.exception(
                "[EconomyService._registrar_transacao] user=%s guild=%s tipo=%s: %s",
                user_id, guild_id, tipo, e,
            )

    async def add_balance(
        self, user_id: str, guild_id: str, amount: int,
        tipo: str = "admin", meta: dict | None = None,
    ) -> int | None:
        """Altera o saldo via RPC atômica + registra a transação.

        Retorna o novo saldo em sucesso, ou `None` em falha (RPC indisponível
        ou retornou null). O caller DEVE tratar o `None` quando o resultado
        for importante (ex.: transferências).
        """
        amount = int(amount)

        def _q():
            res = self.supabase.rpc("econ_add_balance", {
                "p_user_id": str(user_id),
                "p_guild_id": str(guild_id),
                "p_amount": amount,
            }).execute()
            if res.data is None:
                raise RuntimeError("econ_add_balance retornou null")
            return int(res.data) if res.data else 0

        try:
            new_balance = await self.db._run(_q)
        except Exception as e:
            logger.exception(
                "[EconomyService.add_balance] RPC falhou user=%s guild=%s amount=%s: %s",
                user_id, guild_id, amount, e,
            )
            return None

        await self._registrar_transacao(user_id, guild_id, amount, tipo, meta)

        if amount > 0:
            try:
                await self.db._run(lambda: self.supabase.rpc("track_guild_activity", {
                    "p_guild_id": str(guild_id),
                    "p_field": "coins",
                    "p_amount": amount,
                }).execute())
            except Exception as e:
                logger.warning(
                    "[EconomyService.add_balance] track coins guild=%s: %s",
                    guild_id, e,
                )

        return new_balance

    async def claim(self, user_id: str, guild_id: str, tipo: str) -> dict:
        """Tenta resgatar daily/work.

        Retorna dict com `ok` e (se ok) `amount`/`new_balance`.
        Se falhar, retorna `{"ok": False, "error": "..."}` + `remaining_seconds` quando aplicável.
        """
        cfg = await self.get_config(guild_id)
        if tipo == "daily":
            amount = int(cfg.get("daily_amount", 100))
            cooldown = int(cfg.get("daily_cooldown_hours", 24))
        elif tipo == "work":
            amount = int(cfg.get("work_amount", 75))
            cooldown = int(cfg.get("work_cooldown_hours", 4))
        else:
            return {"ok": False, "error": "invalid_type"}

        def _q():
            res = self.supabase.rpc("econ_claim", {
                "p_user_id": str(user_id),
                "p_guild_id": str(guild_id),
                "p_amount": amount,
                "p_type": tipo,
                "p_cooldown_hours": cooldown,
            }).execute()
            return res.data or {"ok": False, "error": "rpc_empty"}

        try:
            result = await self.db._run(_q)
        except Exception as e:
            logger.exception(
                "[EconomyService.claim] RPC falhou user=%s guild=%s tipo=%s: %s",
                user_id, guild_id, tipo, e,
            )
            return {"ok": False, "error": "internal_error"}

        if result.get("ok"):
            result["amount"] = amount

            await self._registrar_transacao(
                user_id, guild_id, amount, tipo,
                meta={"source": "claim", "cooldown_hours": cooldown},
            )

            try:
                await self.db._run(lambda: self.supabase.rpc("track_guild_activity", {
                    "p_guild_id": str(guild_id),
                    "p_field": "coins",
                    "p_amount": amount,
                }).execute())
            except Exception as e:
                logger.warning(
                    "[EconomyService.claim] analytics guild=%s: %s", guild_id, e,
                )

        return result