"""Cache thread-safe com TTL e eviction O(1)."""
from __future__ import annotations

import threading
import time
from collections import OrderedDict
from typing import Any, Callable, Hashable


class TTLCache:
    def __init__(self, ttl: int = 300, max_size: int = 10_000):
        self._data: "OrderedDict[Hashable, tuple[float, Any]]" = OrderedDict()
        self._ttl = ttl
        self._max = max_size
        self._lock = threading.RLock()

    def get(self, key: Hashable, default: Any = None) -> Any:
        with self._lock:
            entry = self._data.get(key)
            if not entry:
                return default
            ts, value = entry
            if time.time() - ts > self._ttl:
                del self._data[key]
                return default
            self._data.move_to_end(key)
            return value

    def set(self, key: Hashable, value: Any) -> None:
        with self._lock:
            if key in self._data:
                self._data.move_to_end(key)
            self._data[key] = (time.time(), value)
            if len(self._data) > self._max:
                self._data.popitem(last=False)

    def get_or_set(self, key: Hashable, factory: Callable[[], Any]) -> Any:
        """Retorna do cache ou chama `factory()` e armazena.

        Útil pra evitar queries quando o valor já existe.
        """
        # Fast path
        with self._lock:
            entry = self._data.get(key)
            if entry:
                ts, value = entry
                if time.time() - ts <= self._ttl:
                    self._data.move_to_end(key)
                    return value
                del self._data[key]

        # Slow path (fora do lock para não bloquear outros leitores)
        value = factory()

        with self._lock:
            self._data[key] = (time.time(), value)
            if len(self._data) > self._max:
                self._data.popitem(last=False)

        return value

    def __getitem__(self, key: Hashable) -> Any:
        sentinel = object()
        val = self.get(key, sentinel)
        if val is sentinel:
            raise KeyError(key)
        return val

    def __setitem__(self, key: Hashable, value: Any) -> None:
        self.set(key, value)

    def __contains__(self, key: Hashable) -> bool:
        """Checa existência sem depender do valor armazenado ser != None."""
        with self._lock:
            entry = self._data.get(key)
            if not entry:
                return False
            ts, _ = entry
            if time.time() - ts > self._ttl:
                del self._data[key]
                return False
            return True

    def invalidate(self, key: Hashable) -> None:
        with self._lock:
            self._data.pop(key, None)

    def invalidate_prefix(self, prefix: str) -> None:
        with self._lock:
            keys = [k for k in self._data
                    if isinstance(k, str) and k.startswith(prefix)]
            for k in keys:
                self._data.pop(k, None)

    def clear(self) -> None:
        with self._lock:
            self._data.clear()

    def __len__(self) -> int:
        with self._lock:
            return len(self._data)


# Instâncias globais
guild_cache = TTLCache(ttl=300, max_size=5_000)
afk_cache = TTLCache(ttl=60, max_size=10_000)
# Reduzido de 200k para 100k (economiza ~15MB de RAM no Discloud sem perder performance)
xp_cooldowns: TTLCache = TTLCache(ttl=3600, max_size=100_000)
emoji_image_cache: TTLCache = TTLCache(ttl=86_400, max_size=5_000)

# Cache para as imagens de rank (evita gerar o PNG toda hora)
rank_card_cache = TTLCache(ttl=120, max_size=2_000)