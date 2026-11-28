from __future__ import annotations

import time
import hashlib
import threading
from dataclasses import dataclass


@dataclass
class Bucket:
    window_start: float
    count: int


class FixedWindowRateLimiter:
    """
    Simple fixed-window rate limiter.

    Notes:
    - In production, prefer a shared store (Redis) so multiple API instances share limits.
    """

    def __init__(self, *, max_per_minute: int, redis_url: str | None = None) -> None:
        self._max = max(1, int(max_per_minute))
        self._buckets: dict[str, Bucket] = {}
        self._lock = threading.Lock()
        self._redis = None
        if redis_url:
            import redis
            self._redis = redis.Redis.from_url(redis_url, socket_timeout=2, socket_connect_timeout=2)

    def allow(self, key: str) -> bool:
        now = time.time()
        window = int(now // 60)
        if self._redis is not None:
            digest = hashlib.sha256(key.encode()).hexdigest()
            count = self._redis.eval("local n=redis.call('INCR',KEYS[1]); if n==1 then redis.call('EXPIRE',KEYS[1],120) end; return n",
                                     1, f"api-rate:{window}:{digest}")
            return int(count) <= self._max
        with self._lock:
            if len(self._buckets) >= 10000:
                self._buckets = {k: b for k, b in self._buckets.items() if b.window_start == window}
                if len(self._buckets) >= 10000 and key not in self._buckets:
                    return False
            bucket = self._buckets.get(key)
            if bucket is None or int(bucket.window_start) != window:
                self._buckets[key] = Bucket(window_start=float(window), count=1)
                return True
            if bucket.count >= self._max:
                return False
            bucket.count += 1
            return True

