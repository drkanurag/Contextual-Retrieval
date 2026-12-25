"""FastAPI authentication, revocable AuthSession, tenant-context, and CSRF dependencies."""

from __future__ import annotations

import hmac
from datetime import UTC, datetime

from fastapi import Depends, Request
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import get_db, set_tenant_context
from app.core.exceptions import AuthenticationError, AuthorizationError
from app.models.entities import AuthSession, RoleName, User
from app.security.auth import decode_access_token

_bearer = HTTPBearer(auto_error=False)
_UNSAFE_METHODS = frozenset({"POST", "PUT", "PATCH", "DELETE"})


def _ensure_utc(dt: datetime) -> datetime:
    return dt if dt.tzinfo is not None else dt.replace(tzinfo=UTC)


async def get_current_user(
    request: Request,
    creds: HTTPAuthorizationCredentials | None = Depends(_bearer),
    db: AsyncSession = Depends(get_db),
) -> User:
    token: str | None = None
    used_cookie = False
    if creds and creds.scheme.lower() == "bearer":
        token = creds.credentials
    elif "access_token" in request.cookies:
        token = request.cookies.get("access_token")
        used_cookie = True

    if not token:
        raise AuthenticationError("Missing authentication session.")

    # CSRF double-submit check for browser cookie-authenticated state-changing requests
    if used_cookie and request.method.upper() in _UNSAFE_METHODS:
        csrf_cookie = request.cookies.get("csrf_token", "")
        csrf_header = request.headers.get("X-CSRF-Token", "")
        if not csrf_cookie or not csrf_header or not hmac.compare_digest(csrf_cookie, csrf_header):
            raise AuthorizationError("Invalid or missing CSRF token.", code="csrf_invalid")

    payload = decode_access_token(token)
    user_id = str(payload["sub"])
    tenant_id = str(payload["tenant_id"])
    session_id = str(payload["sid"])

    await set_tenant_context(db, tenant_id)
    session = (
        await db.execute(
            select(AuthSession).where(
                AuthSession.id == session_id,
                AuthSession.tenant_id == tenant_id,
                AuthSession.user_id == user_id,
            )
        )
    ).scalar_one_or_none()
    if session is None or session.revoked or _ensure_utc(session.expires_at) <= datetime.now(UTC):
        raise AuthenticationError("Session has been revoked or expired.", code="session_revoked")

    stmt = select(User).where(User.id == user_id, User.tenant_id == tenant_id, User.is_active.is_(True))
    user = (await db.execute(stmt)).scalar_one_or_none()
    if user is None:
        raise AuthenticationError("User account not found or inactive.")
    request.state.session_id = session_id
    return user


async def require_admin(user: User = Depends(get_current_user)) -> User:
    if not user.role or user.role.name != RoleName.ADMIN.value:
        raise AuthorizationError("Administrator privileges required.")
    return user
