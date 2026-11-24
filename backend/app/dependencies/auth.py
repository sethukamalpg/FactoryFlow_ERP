"""FastAPI auth dependencies — token extraction, user lookup, role guards."""
from __future__ import annotations

import uuid
from fastapi import Depends, HTTPException, Request, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy.orm import Session

from app.core.database import get_db
from app.core.security import decode_token, is_token_revoked
from app.models.users import User, UserRole

_bearer = HTTPBearer(auto_error=True)


def get_current_user(
    creds: HTTPAuthorizationCredentials = Depends(_bearer),
    db: Session = Depends(get_db),
) -> User:
    """Extract Bearer token → verify JWT → check revocation → fetch User."""
    token = creds.credentials
    payload = decode_token(token)  # raises 401 on invalid/expired

    jti: str | None = payload.get("jti")
    if jti and is_token_revoked(jti):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Token has been revoked (logged out)",
            headers={"WWW-Authenticate": "Bearer"},
        )

    sub: str | None = payload.get("sub")
    if not sub:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid token payload",
            headers={"WWW-Authenticate": "Bearer"},
        )

    try:
        user_uuid = uuid.UUID(str(sub))
    except (ValueError, TypeError):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid user ID in token",
            headers={"WWW-Authenticate": "Bearer"},
        )

    user: User | None = db.get(User, user_uuid)
    if user is None:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="User not found",
            headers={"WWW-Authenticate": "Bearer"},
        )
    if not user.is_active:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Account is inactive",
            headers={"WWW-Authenticate": "Bearer"},
        )
    return user


def require_roles(*roles: UserRole):
    """Return a dependency that enforces *roles* on the calling user."""
    def _dep(current_user: User = Depends(get_current_user)) -> User:
        if current_user.role not in roles:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail=(
                    f"Role '{current_user.role}' is not permitted to access this resource. "
                    f"Required: {[r.value for r in roles]}"
                ),
            )
        return current_user
    return _dep


def auditor_read_only_guard(
    request: Request,
    current_user: User = Depends(get_current_user),
) -> User:
    """Block AUDITOR role from any state-mutating HTTP method.

    Raise HTTP 403 on POST / PUT / PATCH / DELETE for AUDITOR users.
    """
    if current_user.role == UserRole.AUDITOR and request.method.upper() in {
        "POST", "PUT", "PATCH", "DELETE"
    }:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="AUDITOR role has read-only access; write operations are not permitted.",
        )
    return current_user
