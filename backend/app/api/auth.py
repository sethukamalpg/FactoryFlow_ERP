"""Auth API endpoints: login, /me, logout."""
from __future__ import annotations

import uuid
from datetime import datetime, timezone
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Request, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy import or_, select
from sqlalchemy.orm import Session

from app.core.database import get_db
from app.core.security import (
    create_access_token,
    decode_token,
    is_token_revoked,
    revoke_token,
    verify_password,
)
from app.dependencies.auth import get_current_user
from app.models.audit import AuditLog
from app.models.users import User, UserRole
from app.schemas.auth import LoginRequest, TokenResponse, UserMeResponse
from app.services.audit_service import record_audit_event

router = APIRouter()
_bearer = HTTPBearer(auto_error=False)


def _write_audit(
    db: Session,
    *,
    action: str,
    entity_type: str,
    user_id: uuid.UUID | None = None,
    entity_id: str | None = None,
    role: str | None = None,
    ip_address: str | None = None,
) -> None:
    """Insert an immutable audit log row."""
    record_audit_event(
        db,
        action=action,
        entity_type=entity_type,
        entity_id=entity_id,
        user_id=user_id,
        role=role,
        ip_address=ip_address,
    )
    db.commit()


def _client_ip(request: Request) -> str | None:
    forwarded = request.headers.get("X-Forwarded-For")
    if forwarded:
        return forwarded.split(",")[0].strip()
    return request.client.host if request.client else None


# ---------------------------------------------------------------------------
# POST /api/auth/login
# ---------------------------------------------------------------------------
@router.post("/login", response_model=TokenResponse, status_code=status.HTTP_200_OK)
def login(body: LoginRequest, request: Request, db: Session = Depends(get_db)) -> TokenResponse:
    ip = _client_ip(request)

    # Accept username OR email in the `username` field
    stmt = select(User).where(
        or_(User.username == body.username, User.email == body.username)
    )
    user: User | None = db.scalars(stmt).first()

    # Verify password / account state
    if user is None or not verify_password(body.password, user.hashed_password):
        _write_audit(
            db,
            action="LOGIN_FAILED",
            entity_type="users",
            entity_id=body.username,
            ip_address=ip,
        )
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid credentials",
        )

    if not user.is_active:
        _write_audit(
            db,
            action="LOGIN_FAILED",
            entity_type="users",
            entity_id=str(user.id),
            role=user.role.value,
            user_id=user.id,
            ip_address=ip,
        )
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Account is inactive",
        )

    token = create_access_token(
        subject=str(user.id),
        email=user.email,
        role=user.role.value,
    )

    _write_audit(
        db,
        action="LOGIN",
        entity_type="users",
        entity_id=str(user.id),
        role=user.role.value,
        user_id=user.id,
        ip_address=ip,
    )

    return TokenResponse(
        access_token=token,
        token_type="bearer",
        role=user.role.value,
        full_name=user.full_name,
    )


# ---------------------------------------------------------------------------
# GET /api/auth/me
# ---------------------------------------------------------------------------
@router.get("/me", response_model=UserMeResponse, status_code=status.HTTP_200_OK)
def me(current_user: User = Depends(get_current_user)) -> UserMeResponse:
    return UserMeResponse.model_validate(current_user)


# ---------------------------------------------------------------------------
# POST /api/auth/logout
# ---------------------------------------------------------------------------
@router.post("/logout", status_code=status.HTTP_200_OK)
def logout(
    request: Request,
    creds: HTTPAuthorizationCredentials = Depends(_bearer),
    db: Session = Depends(get_db),
) -> dict:
    if creds is None:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Not authenticated",
            headers={"WWW-Authenticate": "Bearer"},
        )

    token = creds.credentials
    payload = decode_token(token)  # raises 401 on invalid/expired
    jti: str = payload.get("jti", "")
    sub: str = payload.get("sub", "")
    role_val: str = payload.get("role", "")

    if is_token_revoked(jti):
        return {"message": "Already logged out"}

    revoke_token(jti)

    user: User | None = db.get(User, sub) if sub else None
    _write_audit(
        db,
        action="LOGOUT",
        entity_type="users",
        entity_id=sub or None,
        role=role_val or None,
        user_id=user.id if user else None,
        ip_address=_client_ip(request),
    )

    return {"message": "Logged out successfully"}
