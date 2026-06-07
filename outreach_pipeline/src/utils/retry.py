"""
utils/retry.py
──────────────
Reusable retry decorator built on top of tenacity.

Design decisions
────────────────
• Only ServerError and RateLimitError are retried — client errors (4xx except
  429) represent bad inputs and retrying them wastes credits.
• RateLimitError carries an optional retry_after_seconds from the API response
  header (Retry-After); we honour that before falling back to exponential
  back-off so we don't hammer the service.
• The decorator is parameterised so each client can set its own max_retries.
"""
from __future__ import annotations

import time
from collections.abc import Callable
from functools import wraps
from typing import Any, TypeVar

from tenacity import (
    RetryCallState,
    retry,
    retry_if_exception_type,
    stop_after_attempt,
    wait_exponential,
    wait_fixed,
)

from src.exceptions import RateLimitError, ServerError
from src.utils.logging import get_logger

logger = get_logger("retry")

F = TypeVar("F", bound=Callable[..., Any])

# Exceptions that warrant a retry
_RETRYABLE = (ServerError, RateLimitError)


def _before_sleep(retry_state: RetryCallState) -> None:
    """Log every retry attempt with context."""
    exc = retry_state.outcome.exception() if retry_state.outcome else None
    logger.warning(
        "Retrying after error",
        attempt=retry_state.attempt_number,
        exception=str(exc),
        seconds_until_retry=retry_state.next_action.sleep if retry_state.next_action else None,
    )


def with_retry(
    max_attempts: int = 3,
    base_wait_seconds: float = 1.0,
    max_wait_seconds: float = 60.0,
    multiplier: float = 2.0,
) -> Callable[[F], F]:
    """
    Decorator factory that adds retry logic to any async function.

    Usage
    -----
    @with_retry(max_attempts=3)
    async def call_api(...) -> ...:
        ...
    """
    def decorator(fn: F) -> F:
        @wraps(fn)
        async def wrapper(*args: Any, **kwargs: Any) -> Any:
            # We need async-compatible retry; tenacity supports it natively
            # but we build a thin wrapper so we can inspect RateLimitError's
            # retry_after_seconds before sleeping.
            last_exc: Exception | None = None
            for attempt in range(1, max_attempts + 1):
                try:
                    return await fn(*args, **kwargs)
                except RateLimitError as exc:
                    last_exc = exc
                    sleep_for = exc.retry_after_seconds or (
                        base_wait_seconds * (multiplier ** (attempt - 1))
                    )
                    sleep_for = min(sleep_for, max_wait_seconds)
                    logger.warning(
                        "Rate limited — sleeping",
                        attempt=attempt,
                        sleep_seconds=sleep_for,
                        fn=fn.__qualname__,
                    )
                    time.sleep(sleep_for)
                except ServerError as exc:
                    last_exc = exc
                    sleep_for = min(
                        base_wait_seconds * (multiplier ** (attempt - 1)),
                        max_wait_seconds,
                    )
                    logger.warning(
                        "Server error — will retry",
                        attempt=attempt,
                        sleep_seconds=sleep_for,
                        fn=fn.__qualname__,
                        error=str(exc),
                    )
                    time.sleep(sleep_for)
                # Non-retryable exceptions propagate immediately

            raise last_exc  # type: ignore[misc]

        return wrapper  # type: ignore[return-value]

    return decorator
