"""Domain exception hierarchy with safe HTTP mappings."""

from __future__ import annotations


class AppError(Exception):
    """Base application exception."""

    def __init__(
        self,
        message: str,
        *,
        code: str = "internal_error",
        status_code: int = 500,
        details: dict | None = None,
    ) -> None:
        super().__init__(message)
        self.message = message
        self.code = code
        self.status_code = status_code
        self.details = details or {}


class AuthenticationError(AppError):
    def __init__(self, message: str = "Authentication required.", code: str = "auth_required") -> None:
        super().__init__(message, code=code, status_code=401)


class AuthorizationError(AppError):
    def __init__(self, message: str = "Access denied.", code: str = "forbidden") -> None:
        super().__init__(message, code=code, status_code=403)


class NotFoundError(AppError):
    def __init__(self, message: str = "Resource not found.", code: str = "not_found") -> None:
        super().__init__(message, code=code, status_code=404)


class ConflictError(AppError):
    def __init__(self, message: str = "Resource conflict.", code: str = "conflict") -> None:
        super().__init__(message, code=code, status_code=409)


class ValidationAppError(AppError):
    def __init__(
        self, message: str = "Validation failed.", code: str = "validation_error", details: dict | None = None
    ) -> None:
        super().__init__(message, code=code, status_code=422, details=details)


class RateLimitError(AppError):
    def __init__(self, message: str = "Too many requests.", code: str = "rate_limited") -> None:
        super().__init__(message, code=code, status_code=429)


class ExternalProviderError(AppError):
    def __init__(self, message: str = "External provider failure.", code: str = "provider_error") -> None:
        super().__init__(message, code=code, status_code=502)


class UnsupportedFeatureError(AppError):
    def __init__(self, message: str = "Feature is disabled.", code: str = "feature_disabled") -> None:
        super().__init__(message, code=code, status_code=404)
