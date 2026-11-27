"""Auth API endpoints: login, /me, logout, user management."""
from __future__ import annotations

import uuid
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Request, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy import or_, select
from sqlalchemy.orm import Session

from app.core.database import get_db
from app.core.security import (
    create_access_token,
    decode_token,
    hash_password,
    is_token_revoked,
    revoke_token,
    verify_password,
)
from app.dependencies.auth import get_current_user, require_roles
from app.models.users import User, UserRole
from app.schemas.auth import LoginRequest, TokenResponse, UserCreate, UserMeResponse, UserResponse
from app.services.audit_service import record_audit_event

router = APIRouter()
_bearer = HTTPBearer(auto_error=False)
_admin_users = require_roles(UserRole.ADMIN, UserRole.OWNER)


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

    role_str = user.role.value if hasattr(user.role, "value") else str(user.role)

    if not user.is_active:
        _write_audit(
            db,
            action="LOGIN_FAILED",
            entity_type="users",
            entity_id=str(user.id),
            role=role_str,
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
        role=role_str,
    )

    _write_audit(
        db,
        action="LOGIN",
        entity_type="users",
        entity_id=str(user.id),
        role=role_str,
        user_id=user.id,
        ip_address=ip,
    )

    return TokenResponse(
        access_token=token,
        token_type="bearer",
        role=role_str,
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
    import jwt as _pyjwt
    from app.core.firebase import verify_firebase_id_token

    alg = ""
    try:
        alg = str(_pyjwt.get_unverified_header(token).get("alg", "")).upper()
    except _pyjwt.InvalidTokenError:
        alg = ""

    if alg != "HS256":
        claims = verify_firebase_id_token(token)
        if claims:
            fb_uid = claims.get("uid") or claims.get("user_id") or claims.get("sub")
            user = db.scalars(select(User).where(User.firebase_uid == fb_uid)).first() if fb_uid else None
            _write_audit(
                db,
                action="LOGOUT",
                entity_type="users",
                entity_id=str(user.id) if user else fb_uid,
                role=user.role.value if user else None,
                user_id=user.id if user else None,
                ip_address=_client_ip(request),
            )
            return {"message": "Logged out successfully"}

    payload = decode_token(token)  # raises 401 on invalid/expired
    jti: str = payload.get("jti", "")
    sub: str = payload.get("sub", "")
    role_val: str = payload.get("role", "")

    if is_token_revoked(jti):
        return {"message": "Already logged out"}

    revoke_token(jti)

    uid: uuid.UUID | None = None
    if sub:
        try:
            uid = uuid.UUID(str(sub))
        except (ValueError, TypeError):
            uid = None
    user: User | None = db.get(User, uid) if uid else None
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


# ---------------------------------------------------------------------------
# User Management (ADMIN + OWNER only)
# ---------------------------------------------------------------------------
@router.post("/users", response_model=UserResponse, status_code=status.HTTP_201_CREATED)
def create_user(
    body: UserCreate,
    db: Session = Depends(get_db),
    current_user: User = Depends(_admin_users),
) -> UserResponse:
    """Create a new operator account. Restricted to ADMIN and OWNER."""
    try:
        role_enum = UserRole(body.role.upper())
    except ValueError:
        raise HTTPException(status_code=400, detail=f"Invalid role. Valid values: {[r.value for r in UserRole]}")
    existing = db.scalars(select(User).where(
        or_(User.username == body.username, User.email == body.email)
    )).first()
    if existing:
        raise HTTPException(status_code=409, detail="Username or email already registered.")
    new_user = User(
        username=body.username,
        email=body.email,
        hashed_password=hash_password(body.password),
        full_name=body.full_name,
        role=role_enum,
        is_active=True,
    )
    db.add(new_user)
    db.commit()
    db.refresh(new_user)
    _write_audit(
        db,
        action="CREATE",
        entity_type="users",
        entity_id=str(new_user.id),
        role=current_user.role.value,
        user_id=current_user.id,
    )
    return UserResponse.model_validate(new_user)


@router.get("/users", response_model=list[UserResponse], status_code=status.HTTP_200_OK)
def list_users(
    db: Session = Depends(get_db),
    current_user: User = Depends(_admin_users),
) -> list[UserResponse]:
    """List all operator accounts. ADMIN and OWNER only."""
    users = db.scalars(select(User).order_by(User.full_name)).all()
    return [UserResponse.model_validate(u) for u in users]


@router.patch("/users/{user_id}/toggle-active", response_model=UserResponse, status_code=status.HTTP_200_OK)
def toggle_user_active(
    user_id: uuid.UUID,
    db: Session = Depends(get_db),
    current_user: User = Depends(_admin_users),
) -> UserResponse:
    """Activate or deactivate an operator account."""
    user = db.get(User, user_id)
    if user is None:
        raise HTTPException(status_code=404, detail="User not found")
    if user.id == current_user.id:
        raise HTTPException(status_code=400, detail="Cannot deactivate your own account")
    user.is_active = not user.is_active
    db.commit()
    db.refresh(user)
    return UserResponse.model_validate(user)
from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session
from app.core.firebase_auth import verify_firebase_token
from app.dependencies import get_db
from app.models.user import User  # Adjust import to your user model

router = APIRouter()

@router.get("/me")
def get_current_user_profile(
    decoded_token: dict = Depends(verify_firebase_token),
    db: Session = Depends(get_db)
):
    firebase_uid = decoded_token.get("uid")
    email = decoded_token.get("email")

    # Look up the user in PostgreSQL
    user = db.query(User).filter(User.firebase_uid == firebase_uid).first()
    if not user:
        # Or automatically provision/link the user here
        raise HTTPException(status_code=404, detail="User not found in system")

    return {
        "id": user.id,
        "email": user.email,
        "role": user.role,
        "name": getattr(user, "name", email)
    }