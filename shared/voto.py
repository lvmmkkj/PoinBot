"""Tempo do bônus de XP por voto."""
from datetime import datetime, timedelta

HORAS_POR_VOTO = 12
TETO_HORAS = 24


def novo_fim(atual: str | None, agora: datetime) -> datetime:
    """Soma um voto ao bônus que ainda vale, sem passar do teto."""
    try:
        base = max(agora, datetime.fromisoformat(str(atual).replace("Z", "+00:00"))) if atual else agora
    except ValueError:
        base = agora
    return min(base + timedelta(hours=HORAS_POR_VOTO), agora + timedelta(hours=TETO_HORAS))
