import time
from collections.abc import Callable
from dataclasses import dataclass

from tenacity import (
    RetryCallState,
    Retrying,
    retry_if_exception_type,
    stop_after_attempt,
    wait_exponential_jitter,
)

from reportpilot.core.errors import TransientSourceError


@dataclass(frozen=True, slots=True)
class RetryPolicy:
    # max_attempts counts the first call too
    max_attempts: int = 5
    base_delay_s: float = 1.0
    max_delay_s: float = 60.0


def _make_wait(policy: RetryPolicy) -> Callable[[RetryCallState], float]:
    # Exponential backoff with jitter: roughly 1, 2, 4, 8 seconds plus 0 to 1 second
    backoff = wait_exponential_jitter(multiplier=policy.base_delay_s, max=policy.max_delay_s)

    def wait(state: RetryCallState) -> float:
        delay = backoff(state)
        exc = state.outcome.exception() if state.outcome else None
        hinted = getattr(exc, "retry_after", None) or 0.0
        # Honour Retry-After, but never wait longer than the policy cap
        return min(max(delay, hinted), policy.max_delay_s)

    return wait


def call_with_retry[T](
    fn: Callable[[], T],
    policy: RetryPolicy,
    *,
    sleep: Callable[[float], None] = time.sleep,
    on_retry: Callable[[RetryCallState], None] | None = None,
) -> T:
    # Only transient errors are retried, everything else fails on the first attempt
    retrying = Retrying(
        retry=retry_if_exception_type(TransientSourceError),
        stop=stop_after_attempt(policy.max_attempts),
        wait=_make_wait(policy),
        sleep=sleep,
        before_sleep=on_retry,
        # Surface the real error, not tenacity's RetryError wrapper
        reraise=True,
    )
    return retrying(fn)
