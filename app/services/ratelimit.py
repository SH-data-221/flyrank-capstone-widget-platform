"""In-memory token buckets. One bucket per key ("ip:<hash>", "widget:<id>"). Thread-safe."""
import math
import threading
import time


class TokenBuckets:
    def __init__(self):
        self._lock = threading.Lock()
        self._buckets: dict[str, tuple[float, float]] = {}  # key -> (tokens, last_refill_time)

    def take(self, key: str, burst: int, refill_seconds: float, now: float | None = None) -> tuple[bool, int]:
        """Take one token. Returns (allowed, retry_after_seconds)."""
        now = time.monotonic() if now is None else now
        with self._lock:
            tokens, last = self._buckets.get(key, (float(burst), now))
            tokens = min(float(burst), tokens + (now - last) / refill_seconds)
            if tokens >= 1:
                self._buckets[key] = (tokens - 1, now)
                return True, 0
            self._buckets[key] = (tokens, now)
            return False, max(1, math.ceil((1 - tokens) * refill_seconds))

    def reset(self) -> None:
        with self._lock:
            self._buckets.clear()


limiter = TokenBuckets()
