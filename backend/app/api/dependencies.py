"""FastAPI authentication and authorization dependencies."""

from __future__ import annotations

from fastapi import Depends, Request
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import get_db
from app.core.exceptions import AuthenticationError, AuthorizationError
from app.models.entities import RoleName, User
from app.security.auth import decode_access_token

_bearer = HTTPBearer(auto_error=False)


async def get_current_user(
    request: Request,
    creds: HTTPAuthorizationCredentials | None = Depends(_bearer),
    db: AsyncSession = Depends(get_db),
) -> User:
    token: str | None = None
    if creds and creds.scheme.lower() == "bearer":
        token = creds.credentials
    elif "access_token" in request.cookies:
        token = request.cookies.get("access_token")

    if not token:
        raise AuthenticationError("Missing bearer access token.")

    payload = decode_access_token(token)
    user_id = str(payload["sub"])
    tenant_id = str(payload["tenant_id"])

    stmt = select(User).where(User.id == user_id, User.tenant_id == tenant_id, User.is_active.is_(True))
    user = (await db.execute(stmt)).scalar_one_or_none()
    if user is None:
        raise AuthenticationError("User account not found or inactive.")
    return user


async def require_admin(user: User = Depends(get_current_user)) -> User:
    if not user.role or user.role.name != RoleName.ADMIN.value:
        raise AuthorizationError("Administrator privileges required.")
    return user
