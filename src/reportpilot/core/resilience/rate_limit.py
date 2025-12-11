import threading
import time
from collections.abc import Callable


class TokenBucket:
    """Blocking token bucket. rate_per_s tokens are added per second up to capacity."""

    def __init__(
        self,
        rate_per_s: float,
        capacity: float,
        *,
        clock: Callable[[], float] = time.monotonic,
        sleep: Callable[[float], None] = time.sleep,
    ) -> None:
        if rate_per_s <= 0 or capacity <= 0:
            raise ValueError("rate_per_s and capacity must be positive")
        self._rate = rate_per_s
        self._capacity = capacity
        # clock and sleep are injectable so tests never wait in real time
        self._clock = clock
        self._sleep = sleep
        self._tokens = capacity
        self._updated = clock()
        self._lock = threading.Lock()

    def acquire(self, tokens: float = 1.0) -> None:
        # More than the capacity can never be satisfied, so refuse instead of sleeping forever
        if tokens > self._capacity:
            raise ValueError("cannot acquire more tokens than the bucket capacity")
        while True:
            with self._lock:
                # Refill based on time passed since the last check
                now = self._clock()
                elapsed = now - self._updated
                self._tokens = min(self._capacity, self._tokens + elapsed * self._rate)
                self._updated = now
                if self._tokens >= tokens:
                    self._tokens -= tokens
                    return
                wait = (tokens - self._tokens) / self._rate
            # Sleep outside the lock so other threads can refill and check
            self._sleep(wait)
