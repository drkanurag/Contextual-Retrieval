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
            if self._failures >= self.failure_threshold:
                self._opened_at = time.monotonic()

    @property
    def state(self) -> str:
        with self._lock:
            if self._opened_at is None:
                return "closed"
            if (time.monotonic() - self._opened_at) >= self.recovery_timeout_seconds:
                return "half_open"
            return "open"
