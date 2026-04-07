import pytest

from reportpilot.core.errors import PermanentSourceError
from reportpilot.core.resilience.rate_limit import TokenBucket
from reportpilot.core.resilience.retry import RetryPolicy, call_with_retry


def test_permanent_error_is_not_retried() -> None:
    calls: list[int] = []
    sleeps: list[float] = []

    def fail() -> None:
        calls.append(1)
        raise PermanentSourceError("GSC HTTP 404")

    with pytest.raises(PermanentSourceError):
        call_with_retry(fail, RetryPolicy(max_attempts=5), sleep=sleeps.append)
    assert len(calls) == 1
    assert sleeps == []


def test_token_bucket_refuses_requests_larger_than_its_capacity() -> None:
    def never_sleep(_seconds: float) -> None:
        raise AssertionError("acquire must fail fast, not wait")

    bucket = TokenBucket(0.5, capacity=1.0, clock=lambda: 0.0, sleep=never_sleep)
    with pytest.raises(ValueError, match="capacity"):
        bucket.acquire(2)
