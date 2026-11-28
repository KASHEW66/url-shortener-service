import threading
import time


class RateLimiter:
    """Token bucket per client key, kept in memory.

    Good enough for a single instance. With several replicas each one keeps its own
    buckets, so the effective limit is multiplied; Redis would be the next step.
    """

    def __init__(self, rate_per_minute, burst=None, clock=time.monotonic):
        self.rate = rate_per_minute / 60.0
        self.capacity = float(burst or rate_per_minute)
        self.clock = clock
        self.buckets = {}
        self.lock = threading.Lock()

    def allow(self, key):
        now = self.clock()
        with self.lock:
            tokens, last = self.buckets.get(key, (self.capacity, now))
            tokens = min(self.capacity, tokens + (now - last) * self.rate)
            if tokens < 1:
                self.buckets[key] = (tokens, now)
                return False, (1 - tokens) / self.rate
            self.buckets[key] = (tokens - 1, now)
            if len(self.buckets) > 10_000:
                self._prune(now)
            return True, 0.0

    def _prune(self, now):
        full_after = self.capacity / self.rate
        stale = [k for k, (_, last) in self.buckets.items() if now - last > full_after]
        for k in stale:
            del self.buckets[k]
