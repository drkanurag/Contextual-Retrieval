"""Thread-safe three-state circuit breaker with epoch-guarded concurrent completion tracking."""

from __future__ import annotations

import threading
import time


class CircuitOpenError(RuntimeError):
    """Raised when an external provider circuit is open after repeated failures."""


class CircuitBreaker:
    """Thread-safe three-state circuit breaker (closed -> open -> half-open).

    Ordinary closed-state successes do NOT bump the epoch or invalidate unrelated
    in-flight concurrent requests; the epoch advances only on real state transitions
    (closed -> open, half-open -> open, half-open -> closed).
    """

    def __init__(self, failure_threshold: int = 5, recovery_timeout_seconds: float = 30.0) -> None:
        self.failure_threshold = max(1, failure_threshold)
        self.recovery_timeout_seconds = max(1.0, recovery_timeout_seconds)
        self._lock = threading.Lock()
        self._failures = 0
        self._opened_at: float | None = None
        self._half_open_limit = 1
        self._next_token = 1
        self._active_trials: set[int] = set()
        self._active_requests: dict[int, int] = {}
        self._epoch = 0

    def before_call(self) -> int:
        """Authorize a provider call and return an owned completion token."""
        with self._lock:
            token = self._next_token
            self._next_token += 1
            if self._opened_at is None:
                self._active_requests[token] = self._epoch
                return token
            if (time.monotonic() - self._opened_at) >= self.recovery_timeout_seconds:
                if len(self._active_trials) >= self._half_open_limit:
                    raise CircuitOpenError("Provider circuit breaker is half-open; trial limit reached.")
                self._active_trials.add(token)
                self._active_requests[token] = self._epoch
                return token
            raise CircuitOpenError("Provider circuit breaker is open; retry after cooldown.")

    def _consume_token(self, token: int) -> bool:
        req_epoch = self._active_requests.pop(token, None)
        if req_epoch is None or req_epoch != self._epoch:
            self._active_trials.discard(token)
            return False
        self._active_trials.discard(token)
        return True

    def record_success(self, token: int | None = None) -> None:
        with self._lock:
            if token is not None and not self._consume_token(token):
                return
            self._failures = 0
            if self._opened_at is not None:
                # Transition half-open -> closed: advance epoch and invalidate stale prior requests.
                self._opened_at = None
                self._active_trials.clear()
                self._active_requests.clear()
                self._epoch += 1

    def record_failure(self, token: int | None = None) -> None:
        with self._lock:
            if token is not None and not self._consume_token(token):
                return
            self._failures += 1
            if self._opened_at is not None:
                # Transition half-open -> open: refresh cooldown and advance epoch.
                self._opened_at = time.monotonic()
                self._active_trials.clear()
                self._active_requests.clear()
                self._epoch += 1
            elif self._failures >= self.failure_threshold:
                # Transition closed -> open: advance epoch and drop prior in-flight tokens.
                self._opened_at = time.monotonic()
                self._active_trials.clear()
                self._active_requests.clear()
                self._epoch += 1

    def release_half_open(self, token: int | None = None) -> None:
        """Release ONLY the caller's owned request/trial reservation on cancellation."""
        with self._lock:
            if token is None:
                return
            self._consume_token(token)

    @property
    def state(self) -> str:
        with self._lock:
            if self._opened_at is None:
                return "closed"
            if (time.monotonic() - self._opened_at) >= self.recovery_timeout_seconds:
                return "half_open"
            return "open"


_breakers: dict[str, CircuitBreaker] = {}
_breakers_lock = threading.Lock()


def get_circuit_breaker(
    name: str, *, failure_threshold: int = 5, recovery_timeout_seconds: float = 30.0
) -> CircuitBreaker:
    """Return a shared named CircuitBreaker instance for an external provider."""
    with _breakers_lock:
        br = _breakers.get(name)
        if br is None:
            br = CircuitBreaker(
                failure_threshold=failure_threshold,
                recovery_timeout_seconds=recovery_timeout_seconds,
            )
            _breakers[name] = br
        return br


def reset_circuit_breakers() -> None:
    """Reset all named breakers (used in tests)."""
    with _breakers_lock:
        _breakers.clear()
