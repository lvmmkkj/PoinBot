# shared/economy_service.py
from __future__ import annotations

import logging
import random

from shared.cache import TTLCache

logger = logging.getLogger(__name__)

_config_cache = TTLCache(ttl=120, max_size=2000)

DEFAULT_CONFIG = {
    "currency_symbol": "🪙", "daily_amount": 100, "work_amount": 75,
    "daily_cooldown_hours": 24, "work_cooldown_hours": 4,
    "work_min": None, "work_max": None, "work_messages": [],
    "daily_streak_pct": 10, "daily_streak_max_pct": 100,
    "pay_fee_pct": 5, "level_up_coins": 0, "voice_coins_per_minute": 0, "mission_coins": 0,
    "role_multipliers": {}, "economy_public": False, "rob_enabled": False,
}

FRASES_TRABALHO = [
    "Você organizou a toca das lontras e ganhou {valor}.",
    "Você pescou peixes para o jantar e vendeu o que sobrou por {valor}.",
    "Você consertou a represa do rio e recebeu {valor}.",
    "Você deu aula de natação para lontrinhas e ganhou {valor}.",
    "Você entregou encomendas pela margem do rio e ganhou {valor}.",
]

MULT_MAX = 10.0


def _int(valor, padrao: int) -> int:
    try:
        return int(valor)
    except (TypeError, ValueError):
        return padrao


def multiplicador(cfg: dict, member) -> float:
    """Maior multiplicador entre os cargos do membro (não acumula). Padrão 1x."""
    regras = cfg.get("role_multipliers") or {}
    if not isinstance(regras, dict) or member is None:
        return 1.0
    melhor = 1.0
    for role in getattr(member, "roles", []) or []:
        try:
            m = float(regras.get(str(role.id), 0))
        except (TypeError, ValueError):
            continue
        if m > melhor:
            melhor = m
    return min(melhor, MULT_MAX)


def taxa_pagamento(cfg: dict) -> int:
    """Percentual cobrado no /pagar (0 a 50)."""
    return max(0, min(50, _int(cfg.get("pay_fee_pct"), 5)))


def valor_trabalho(cfg: dict) -> int:
    """Sorteia o pagamento do /trabalhar. Sem faixa definida, usa o valor fixo."""
    fixo = max(0, _int(cfg.get("work_amount"), 75))
    minimo, maximo = cfg.get("work_min"), cfg.get("work_max")
    if minimo is None or maximo is None:
        return fixo
    minimo, maximo = max(0, _int(minimo, fixo)), max(0, _int(maximo, fixo))
    if minimo > maximo:
        minimo, maximo = maximo, minimo
    return random.randint(minimo, maximo)


def frase_trabalho(cfg: dict, valor_txt: str) -> str:
    frases = [f for f in (cfg.get("work_messages") or []) if isinstance(f, str) and f.strip()]
    frase = random.choice(frases or FRASES_TRABALHO)
    if "{valor}" not in frase:
        frase = f"{frase} (+{valor_txt})"
    return frase.replace("{valor}", valor_txt)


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
            dados = {k: v for k, v in (res.data[0] if res.data else {}).items() if v is not None}
            return {**DEFAULT_CONFIG, **dados}

        try:
            data = await self.db._run(_q)
            _config_cache.set(cache_key, data)
            return data
        except Exception as e:
            logger.exception(
                "[EconomyService.get_config] guild=%s: %s", guild_id, e,
            )
            return dict(DEFAULT_CONFIG)

    @staticmethod
    def invalidate_config(guild_id: str) -> None:
        _config_cache.invalidate(f"econf:{guild_id}")

    async def get_wallet(self, user_id: str, guild_id: str) -> dict:
        """Saldo e sequência do daily."""
        def _q():
            res = self.supabase.table("user_economy") \
                .select("*").eq("user_id", str(user_id)) \
                .eq("guild_id", str(guild_id)).execute()
            return res.data[0] if res.data else {}

        try:
            return await self.db._run(_q)
        except Exception as e:
            logger.exception(
                "[EconomyService.get_wallet] user=%s guild=%s: %s", user_id, guild_id, e,
            )
            return {}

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

    async def _track_coins(self, guild_id: str, amount: int) -> None:
        if amount <= 0:
            return
        try:
            await self.db._run(lambda: self.supabase.rpc("track_guild_activity", {
                "p_guild_id": str(guild_id),
                "p_field": "coins",
                "p_amount": int(amount),
            }).execute())
        except Exception as e:
            logger.warning("[EconomyService] track coins guild=%s: %s", guild_id, e)

    async def add_balance(
        self, user_id: str, guild_id: str, amount: int,
        tipo: str = "admin", meta: dict | None = None,
    ) -> int | None:
        """Altera o saldo via RPC atômica + registra a transação.

        Retorna o novo saldo em sucesso, ou `None` em falha (RPC indisponível,
        saldo insuficiente ou retorno nulo). O caller DEVE tratar o `None`
        quando o resultado for importante (ex.: transferências).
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
        await self._track_coins(guild_id, amount)
        return new_balance

    async def transfer(
        self, de: str, para: str, guild_id: str, valor: int, recebido: int, meta: dict,
    ) -> tuple[int | None, str | None]:
        """Transferência numa transação só do banco (sql/2026-12-22_economia.sql).

        Retorna (novo saldo de quem enviou, None) ou (None, mensagem de erro).
        """
        try:
            res = await self.db._run(lambda: self.supabase.rpc("econ_transfer", {
                "p_from": str(de), "p_to": str(para), "p_guild_id": str(guild_id),
                "p_amount": int(valor), "p_received": int(recebido), "p_meta": meta,
            }).execute())
        except Exception as e:
            # PGRST202 = função ainda não criada no banco
            if getattr(e, "code", None) != "PGRST202":
                logger.exception("[EconomyService.transfer] de=%s para=%s: %s", de, para, e)
                return None, "Falha ao transferir. Confira seu saldo antes de tentar de novo."
        else:
            await self._track_coins(guild_id, int(recebido))
            return int(res.data), None

        # shortcut: caminho antigo em duas etapas, apagar depois que a função existir no banco
        saldo = await self.add_balance(de, guild_id, -valor, "pay_out", meta)
        if saldo is None:
            return None, "Falha ao debitar o valor. Nada foi cobrado; tente novamente."
        if await self.add_balance(para, guild_id, recebido, "pay_in", meta) is None:
            voltou = await self.add_balance(de, guild_id, valor, "pay_refund", meta)
            logger.error("[EconomyService.transfer] estorno de=%s para=%s ok=%s", de, para, voltou is not None)
            return None, ("Falha ao transferir. Seu saldo foi restaurado." if voltou is not None
                          else "Falha ao transferir. Avise a staff: o valor não voltou.")
        return saldo, None

    async def _rpc_dict(self, nome: str, params: dict) -> dict:
        try:
            res = await self.db._run(lambda: self.supabase.rpc(nome, params).execute())
            return res.data or {"ok": False, "error": "internal_error"}
        except Exception as e:
            logger.exception("[EconomyService.%s] %s: %s", nome, params, e)
            return {"ok": False, "error": "internal_error"}

    async def mover_banco(self, user_id, guild_id, valor: int) -> dict:
        """valor > 0 deposita, < 0 saca (sql/2026-12-28_banco_mensagens.sql)."""
        return await self._rpc_dict("econ_bank_move", {
            "p_user_id": str(user_id), "p_guild_id": str(guild_id), "p_amount": int(valor),
        })

    async def roubar(self, ladrao, alvo, guild_id) -> dict:
        return await self._rpc_dict("econ_rob", {
            "p_thief": str(ladrao), "p_victim": str(alvo), "p_guild_id": str(guild_id),
        })

    async def claim(self, user_id: str, guild_id: str, tipo: str, member=None) -> dict:
        """Tenta resgatar daily/work.

        Retorna dict com `ok` e (se ok) `amount`, `base`, `bonus`, `streak`,
        `mult` e `new_balance`. Se falhar, `{"ok": False, "error": ...}` ou
        `remaining_seconds` quando ainda está em espera.
        """
        cfg = await self.get_config(guild_id)
        if tipo == "daily":
            base = max(0, _int(cfg.get("daily_amount"), 100))
            cooldown = max(1, _int(cfg.get("daily_cooldown_hours"), 24))
        elif tipo == "work":
            base = valor_trabalho(cfg)
            cooldown = max(1, _int(cfg.get("work_cooldown_hours"), 4))
        else:
            return {"ok": False, "error": "invalid_type"}

        mult = multiplicador(cfg, member)
        amount = int(base * mult)

        def _q():
            res = self.supabase.rpc("econ_claim_v2", {
                "p_user_id": str(user_id),
                "p_guild_id": str(guild_id),
                "p_type": tipo,
                "p_amount": amount,
                "p_cooldown_hours": cooldown,
                "p_streak_pct": max(0, _int(cfg.get("daily_streak_pct"), 10)),
                "p_streak_max_pct": max(0, _int(cfg.get("daily_streak_max_pct"), 100)),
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
            result["mult"] = mult
            await self._track_coins(guild_id, int(result.get("amount") or 0))
        return result
