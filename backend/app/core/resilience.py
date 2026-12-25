"""Lightweight circuit breaker for external AI provider calls."""

from __future__ import annotations

import threading
import time


class CircuitOpenError(RuntimeError):
    """Raised when an external provider circuit is open after repeated failures."""


class CircuitBreaker:
    """Thread-safe three-state circuit breaker (closed -> open -> half-open)."""

    def __init__(self, failure_threshold: int = 5, recovery_timeout_seconds: float = 30.0) -> None:
        self.failure_threshold = max(1, failure_threshold)
        self.recovery_timeout_seconds = max(1.0, recovery_timeout_seconds)
        self._lock = threading.Lock()
        self._failures = 0
        self._opened_at: float | None = None
        self._half_open_trials = 0
        self._half_open_limit = 1

    def before_call(self) -> None:
        with self._lock:
            if self._opened_at is None:
                return
            if (time.monotonic() - self._opened_at) >= self.recovery_timeout_seconds:
                if self._half_open_trials >= self._half_open_limit:
                    raise CircuitOpenError("Provider circuit breaker is half-open; trial limit reached.")
                self._half_open_trials += 1
                return
            raise CircuitOpenError("Provider circuit breaker is open; retry after cooldown.")

    def record_success(self) -> None:
        with self._lock:
            self._failures = 0
            self._opened_at = None
            self._half_open_trials = 0

    def record_failure(self) -> None:
        with self._lock:
            self._failures += 1
            if self._opened_at is not None:
                # Half-open trial failed: re-open and reset trial counter so recovery can retry.
                self._opened_at = time.monotonic()
                self._half_open_trials = 0
            elif self._failures >= self.failure_threshold:
                self._opened_at = time.monotonic()
                self._half_open_trials = 0

    def release_half_open(self) -> None:
        """Release a half-open trial slot when a request is cancelled before completion."""
        with self._lock:
            if self._opened_at is not None and self._half_open_trials > 0:
                self._half_open_trials -= 1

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
