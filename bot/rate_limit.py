# bot/rate_limit.py
"""Rate limiting in-memory compartilhado entre Blueprints Flask.

Este módulo NÃO importa nada de `bot.web` — de propósito, pra evitar
ciclos de import (auth → web → auth).

Uso:
    from bot.rate_limit import _rate_limit

    @bp.route("/algo")
    @_rate_limit(limit=10, window=60)
    def rota(...):
        ...
"""
from __future__ import annotations

import logging
import os
import time
from collections import deque
from functools import wraps
from threading import Lock

from flask import jsonify, render_template, request


# ─── Buckets de rate limit (sliding window) ───
_rl_buckets: dict[str, deque] = {}
_rl_lock = Lock()
_MAX_BUCKETS = 20_000
_BUCKET_TTL = 300  # limpa buckets sem atividade por 5min
_avisou_proxy = False
logger = logging.getLogger(__name__)


def _client_ip() -> str:
    """Retorna o IP real do cliente.

    Só confia em X-Forwarded-For se TRUST_PROXY estiver habilitado,
    senão o header pode ser forjado e bypassar o rate limit.
    """
    if os.getenv("TRUST_PROXY", "").strip().lower() in ("1", "true", "yes"):
        fwd = request.headers.get("X-Forwarded-For", "")
        if fwd:
            # o último é o que o nosso proxy anotou; os anteriores o cliente escreve como quiser
            return fwd.split(",")[-1].strip()
    global _avisou_proxy
    if not _avisou_proxy and request.headers.get("X-Forwarded-For"):
        _avisou_proxy = True
        logger.warning("Há um proxy na frente (X-Forwarded-For). Sem TRUST_PROXY=1 os limites de requisição "
                       "podem ser divididos por todos os visitantes.")
    return request.remote_addr or "unknown"


def _cleanup_buckets(now: float) -> None:
    """Remove buckets muito antigos para evitar memory leak."""
    if len(_rl_buckets) < _MAX_BUCKETS:
        return
    stale = [
        k for k, dq in _rl_buckets.items()
        if not dq or (now - dq[-1]) > _BUCKET_TTL
    ]
    for k in stale:
        _rl_buckets.pop(k, None)


def _rate_limit(limit: int = 30, window: int = 60):
    """Decorator: N requisições por `window` segundos por IP (sliding window)."""
    def deco(fn):
        @wraps(fn)
        def wrapper(*args, **kwargs):
            now = time.time()
            key = f"rl:{fn.__name__}:{_client_ip()}"

            with _rl_lock:
                dq = _rl_buckets.get(key)
                if dq is None:
                    dq = deque()
                    _rl_buckets[key] = dq
                    _cleanup_buckets(now)

                # Remove timestamps fora da janela
                cutoff = now - window
                while dq and dq[0] < cutoff:
                    dq.popleft()

                if len(dq) >= limit:
                    retry_after = max(1, int(dq[0] + window - now))
                    if request.path.startswith("/api/"):
                        resp = jsonify({
                            "error": "rate_limited",
                            "retry_after": retry_after,
                        })
                        resp.status_code = 429
                        resp.headers["Retry-After"] = str(retry_after)
                        return resp
                    resp = render_template("429.html"), 429
                    return resp

                dq.append(now)

            return fn(*args, **kwargs)
        return wrapper
    return deco