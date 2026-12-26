"""Wrapper async do Supabase (não bloqueia o event loop)."""
from __future__ import annotations

import asyncio
import logging
import os
from datetime import datetime, timezone
from typing import Any, Callable

import httpx
from supabase import Client, create_client
from supabase.lib.client_options import SyncClientOptions
from shared.cache import guild_cache

logger = logging.getLogger(__name__)


def _build_sync_client() -> Client:
    url = os.getenv("SUPABASE_URL")
    key = os.getenv("SUPABASE_KEY")
    if not url or not key:
        raise RuntimeError("SUPABASE_URL e SUPABASE_KEY são obrigatórios no .env")
    # HTTP/1.1 de propósito: o padrão da biblioteca é HTTP/2, que divide uma só conexão entre
    # as threads do _run e falha às vezes com "[Errno 11] Resource temporarily unavailable".
    http = httpx.Client(http2=False, timeout=30.0, follow_redirects=True)
    return create_client(url, key, options=SyncClientOptions(httpx_client=http))


def _invalidate_guild(gid: str) -> None:
    """Invalida todos os caches derivados de um guild_id.

    Nota: NÃO invalida o cache do EconomyService (`econf:*`), que vive em
    shared/economy_service.py. Quando o admin muda config de economia via
    dashboard, o web.py chama `EconomyCog.service.invalidate_config(gid)`.
    """
    guild_cache.invalidate(f"settings:{gid}")
    guild_cache.invalidate(f"premium:{gid}")


# Alias público
invalidate_guild = _invalidate_guild


def buscar_tudo(consulta: Callable[[], Any], pagina: int = 1000) -> list[dict]:
    """Todas as linhas de uma consulta (o Supabase corta em 1000 por resposta).

    `consulta` devolve a query montada do zero e com ordem estável, ex.: .order("id").
    """
    linhas: list[dict] = []
    while True:
        lote = consulta().range(len(linhas), len(linhas) + pagina - 1).execute().data or []
        linhas += lote
        if len(lote) < pagina:
            return linhas


def premium_ativo(info: dict | None) -> bool:
    """Regra única do premium: ligado e sem vencimento, ou vencimento no futuro."""
    if not info or not info.get("status"):
        return False
    expires_at = info.get("expires_at")
    if not expires_at:  # vitalício
        return True
    try:
        exp = datetime.fromisoformat(str(expires_at).replace("Z", "+00:00"))
    except ValueError:  # data corrompida no banco: nega por segurança
        logger.warning("[supabase] expires_at inválido: %r", expires_at)
        return False
    return (exp if exp.tzinfo else exp.replace(tzinfo=timezone.utc)) > datetime.now(timezone.utc)


def pode_personalizar(info: dict | None, user_id, dono_servidor_id) -> bool:
    """Card do servidor: só o comprador do premium. Sem comprador registrado, vale o dono do servidor."""
    if not premium_ativo(info):
        return False
    return str(user_id) == str(info.get("user_id") or dono_servidor_id)


def vitalicio(estado: dict | None) -> bool:
    """Recebe o retorno de get_premium_status. Premium temporário não impede a compra."""
    return bool(estado and estado["status"]) and not (estado.get("info") or {}).get("expires_at")


class Database:
    def __init__(self, client: Client | None = None):
        self.supabase = client or _build_sync_client()

    async def _run(self, fn: Callable[[], Any], timeout: float = 30.0) -> Any:
        """Executa uma operação síncrona do Supabase numa thread.

        Timeout padrão de 30s evita pendurar coroutines se o Supabase travar.
        """
        return await asyncio.wait_for(
            asyncio.to_thread(fn),
            timeout=timeout,
        )

    # ---------------- guild_settings ----------------
    async def get_guild_settings(self, guild_id: str, use_cache: bool = True) -> dict:
        gid = str(guild_id)
        cache_key = f"settings:{gid}"
        if use_cache:
            cached = guild_cache.get(cache_key)
            if cached is not None:
                return cached

        def _q():
            res = self.supabase.table("guild_settings") \
                .select("*").eq("guild_id", gid).execute()
            return res.data[0] if res.data else {"guild_id": gid}

        data = await self._run(_q)
        guild_cache.set(cache_key, data)
        return data

    async def upsert_guild_settings(self, guild_id: str, data: dict) -> Any:
        gid = str(guild_id)
        payload = {"guild_id": gid, **data}

        def _q():
            return self.supabase.table("guild_settings") \
                .upsert(payload, on_conflict="guild_id").execute()

        result = await self._run(_q)
        _invalidate_guild(gid)
        return result

    async def delete_guild_settings(self, guild_id: str) -> Any:
        gid = str(guild_id)

        def _q():
            return self.supabase.table("guild_settings") \
                .delete().eq("guild_id", gid).execute()

        result = await self._run(_q)
        _invalidate_guild(gid)
        return result

    # ---------------- user_levels ----------------
    async def get_user_level(self, guild_id: str, user_id: str) -> dict | None:
        def _q():
            res = self.supabase.table("user_levels") \
                .select("*").eq("guild_id", str(guild_id)) \
                .eq("user_id", str(user_id)).execute()
            return res.data[0] if res.data else None
        return await self._run(_q)

    async def increment_xp(self, guild_id: str, user_id: str,
                            exp: int = 0, voice_exp: int = 0,
                            weekly_exp: int = 0) -> dict:
        def _q():
            return self.supabase.rpc("increment_user_xp", {
                "p_guild_id": str(guild_id),
                "p_user_id": str(user_id),
                "p_exp": exp,
                "p_voice_exp": voice_exp,
                "p_weekly_exp": weekly_exp,
            }).execute()

        res = await self._run(_q)
        row = res.data[0] if res.data else {}
        return {
            "level": row.get("level", 0),
            "exp": row.get("exp", 0),
            "leveled_up": row.get("leveled_up", False),
            "old_level": row.get("old_level", 0),
        }

    async def bulk_increment_voice(self, rows: list[dict]) -> list[dict]:
        """Retorna lista de quem subiu de nível."""
        if not rows:
            return []

        def _q():
            return self.supabase.rpc(
                "bulk_increment_voice_xp_v2", {"payload": rows}
            ).execute()

        res = await self._run(_q)
        return res.data or []

    async def upsert_user_level(self, guild_id: str, user_id: str, data: dict) -> Any:
        """Upsert atômico — sem race condition (usa on_conflict)."""
        gid, uid = str(guild_id), str(user_id)
        payload = {k: v for k, v in data.items() if k != "id"}
        payload.update({"guild_id": gid, "user_id": uid})

        def _q():
            return self.supabase.table("user_levels") \
                .upsert(payload, on_conflict="guild_id,user_id").execute()
        return await self._run(_q)

    async def delete_user_level(self, guild_id: str, user_id: str) -> Any:
        def _q():
            return self.supabase.table("user_levels") \
                .delete().eq("guild_id", str(guild_id)) \
                .eq("user_id", str(user_id)).execute()
        return await self._run(_q)

    async def delete_all_guild_levels(self, guild_id: str) -> Any:
        def _q():
            return self.supabase.table("user_levels") \
                .delete().eq("guild_id", str(guild_id)).execute()
        return await self._run(_q)

    # ---------------- level_rewards ----------------
    async def get_level_rewards(self, guild_id: str) -> list[dict]:
        def _q():
            res = self.supabase.table("level_rewards") \
                .select("*").eq("guild_id", str(guild_id)) \
                .order("level_required").execute()
            return res.data or []
        return await self._run(_q)

    async def upsert_level_reward(self, guild_id: str, level_required: int,
                                   role_id: str) -> Any:
        gid = str(guild_id)

        def _q():
            return self.supabase.table("level_rewards").upsert({
                "guild_id": gid,
                "level_required": int(level_required),
                "role_id": str(role_id),
            }, on_conflict="guild_id,level_required").execute()
        return await self._run(_q)

    async def delete_level_reward(self, guild_id: str, level_required: int) -> Any:
        def _q():
            return self.supabase.table("level_rewards") \
                .delete().eq("guild_id", str(guild_id)) \
                .eq("level_required", level_required).execute()
        return await self._run(_q)

    # ---------------- premium ----------------
    async def is_premium(self, guild_id: str) -> bool:
        gid = str(guild_id)
        cache_key = f"premium:{gid}"
        cached = guild_cache.get(cache_key)
        if cached is not None:
            return cached

        try:
            info = await self.get_premium_info(gid)
        except Exception as e:
            # Não guarda em cache: uma falha do banco não pode desligar o premium por minutos
            logger.warning("[supabase] is_premium: %s", e)
            return False

        ativo = premium_ativo(info)
        guild_cache.set(cache_key, ativo)
        return ativo

    async def get_premium_info(self, guild_id: str) -> dict | None:
        def _q():
            res = self.supabase.table("bot_premium") \
                .select("*").eq("guild_id", str(guild_id)).execute()
            return res.data[0] if res.data else None
        return await self._run(_q)

    async def get_premium_status(self, guild_id: str) -> dict:
        """Retorna info + status em uma chamada (evita 2 round-trips)."""
        try:
            info = await self.get_premium_info(str(guild_id))
        except Exception as e:
            logger.warning("[supabase] get_premium_status: %s", e)
            return {"status": False, "info": None}

        if not info:
            return {"status": False, "info": None}

        is_active = premium_ativo(info)
        info["status"] = is_active
        return {"status": is_active, "info": info}

    async def set_premium(self, guild_id: str, data: dict) -> Any:
        """Ativa/atualiza premium de um servidor.

        Comportamento:
          - Se `expires_at` vier em `data`, respeita o valor (premium temporário).
          - Se não vier, força `expires_at = None` (premium vitalício).
        """
        gid = str(guild_id)
        payload = {"guild_id": gid, **data}

        if "expires_at" not in data:
            payload["expires_at"] = None

        def _q():
            return self.supabase.table("bot_premium") \
                .upsert(payload, on_conflict="guild_id").execute()
        result = await self._run(_q)
        _invalidate_guild(gid)
        if payload.get("status") and payload.get("user_id"):
            await self.dar_badge_premium(payload["user_id"])
        return result

    async def dar_badge_premium(self, user_id: str) -> None:
        """A badge é o que libera o perfil global do comprador. Falhar aqui não desfaz a ativação."""
        try:
            await self._run(lambda: self.supabase.table("user_badges").upsert(
                {"user_id": str(user_id), "badge_name": "Premium"}, on_conflict="user_id,badge_name").execute())
        except Exception as e:
            logger.exception("[supabase] badge Premium de %s: %s", user_id, e)

    async def remove_premium(self, guild_id: str) -> Any:
        """Remove o premium de um servidor."""
        gid = str(guild_id)

        def _q():
            return self.supabase.table("bot_premium") \
                .delete().eq("guild_id", gid).execute()
        result = await self._run(_q)
        _invalidate_guild(gid)
        return result

    # ---------------- afk ----------------
    async def get_afk(self, user_id: str) -> list[dict]:
        def _q():
            res = self.supabase.table("user_afk") \
                .select("*").eq("user_id", str(user_id)).execute()
            return res.data or []
        return await self._run(_q)

    async def set_afk(self, user_id: str, guild_id: str,
                       motivo: str, ts: float) -> Any:
        """`ts` é um Unix timestamp (float). A coluna `timestamp` na tabela
        `user_afk` deve ser `double precision` ou `numeric`."""
        uid, gid = str(user_id), str(guild_id)

        def _q():
            return self.supabase.table("user_afk").upsert({
                "user_id": uid, "guild_id": gid,
                "motivo": motivo, "timestamp": ts,
            }, on_conflict="user_id,guild_id").execute()
        return await self._run(_q)

    async def remove_afk(self, user_id: str, guild_id: str) -> Any:
        def _q():
            return self.supabase.table("user_afk") \
                .delete().eq("user_id", str(user_id)) \
                .eq("guild_id", str(guild_id)).execute()
        return await self._run(_q)

    # ---------------- profiles ----------------
    async def get_profile(self, guild_id: str, user_id: str) -> dict | None:
        def _q():
            res = self.supabase.table("user_profiles") \
                .select("*").eq("guild_id", str(guild_id)) \
                .eq("user_id", str(user_id)).execute()
            return res.data[0] if res.data else None
        return await self._run(_q)

    async def upsert_profile(self, profile: dict) -> Any:
        gid = profile.get("guild_id")
        uid = profile.get("user_id")
        if not gid or not uid:
            raise ValueError("profile precisa de guild_id e user_id")

        payload = {k: v for k, v in profile.items()
                   if k not in ("id", "guild_id", "user_id")}
        payload.update({"guild_id": gid, "user_id": uid})

        def _q():
            return self.supabase.table("user_profiles") \
                .upsert(payload, on_conflict="guild_id,user_id").execute()
        return await self._run(_q)

    # ---------------- global_ranking ----------------
    async def increment_global_xp(self, user_id: str, amount: int) -> int:
        def _q():
            res = self.supabase.rpc("increment_global_xp", {
                "p_user_id": str(user_id),
                "p_amount": amount
            }).execute()
            return res.data if res.data else 0
        return await self._run(_q)

    async def set_global_xp(self, user_id: str, xp: int) -> None:
        """Sobrescreve o XP global (usado em decrementos / resets).

        ─── FIX: usava `"now()"` (string) que o supabase-py NÃO processa.
        PostgREST salvava literalmente "now()" na coluna, causando erro
        ou valor inválido. Agora usa datetime ISO.
        """
        ts = datetime.now(timezone.utc).isoformat()

        def _q():
            return self.supabase.table("global_ranking").upsert({
                "user_id": str(user_id),
                "total_xp": max(0, xp),
                "updated_at": ts,
            }).execute()
        await self._run(_q)

    async def add_global_xp(self, user_id: str, xp: int) -> int:
        if xp < 0:
            atual = await self.get_global_xp(user_id)
            novo = max(0, atual + xp)
            await self.set_global_xp(user_id, novo)
            return novo
        return await self.increment_global_xp(user_id, xp)

    async def get_global_xp(self, user_id: str) -> int:
        def _q():
            res = self.supabase.table("global_ranking") \
                .select("total_xp").eq("user_id", str(user_id)).execute()
            return res.data[0]["total_xp"] if res.data else 0
        return await self._run(_q)


def build_database() -> tuple[Client, Database]:
    db = Database()
    return db.supabase, db