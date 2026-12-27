"""Reputação: um membro elogia outro uma vez a cada 24 horas (por servidor)."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone

ESPERA = timedelta(hours=24)


def total(sb, guild_id: str, user_id: str) -> int:
    return sb.table("reputacao").select("id", count="exact") \
        .eq("guild_id", str(guild_id)).eq("para", str(user_id)).limit(1).execute().count or 0


def pode_em(sb, guild_id: str, de: str) -> datetime | None:
    """Quando `de` pode elogiar de novo; None se já pode."""
    ultimo = sb.table("reputacao").select("criado_em").eq("guild_id", str(guild_id)) \
        .eq("de", str(de)).order("criado_em", desc=True).limit(1).execute().data
    if not ultimo:
        return None
    libera = datetime.fromisoformat(ultimo[0]["criado_em"].replace("Z", "+00:00")) + ESPERA
    return libera if libera > datetime.now(timezone.utc) else None


def dar(sb, guild_id: str, de: str, para: str, motivo: str) -> None:
    sb.table("reputacao").insert(
        {"guild_id": str(guild_id), "de": str(de), "para": str(para), "motivo": motivo[:200]},
    ).execute()


def ranking(sb, guild_id: str) -> list[dict]:
    return sb.rpc("reputacao_top", {"p_guild_id": str(guild_id)}).execute().data or []
