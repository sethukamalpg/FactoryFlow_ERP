"""FastAPI auth dependencies — token extraction, user lookup, role guards."""
from __future__ import annotations

import uuid
import jwt
from fastapi import Depends, HTTPException, Request, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy.orm import Session

from app.core.database import get_db
from app.core.firebase import verify_firebase_id_token
from app.core.security import decode_token, hash_password, is_token_revoked
from app.models.users import User, UserRole

_bearer = HTTPBearer(auto_error=True)


def get_current_user(
    creds: HTTPAuthorizationCredentials = Depends(_bearer),
    db: Session = Depends(get_db),
) -> User:
    """Extract Bearer token -> verify via Firebase (RS256) or internal JWT (HS256) -> map User."""
    token = creds.credentials

    alg = ""
    try:
        unverified_header = jwt.get_unverified_header(token)
        alg = str(unverified_header.get("alg", "")).upper()
    except jwt.InvalidTokenError:
        alg = ""

    # 1. Firebase ID tokens use RS256 (skip Firebase completely for internal HS256 JWTs)
    if alg != "HS256":
        firebase_claims = verify_firebase_id_token(token)
        if firebase_claims:
            uid = firebase_claims.get("uid") or firebase_claims.get("user_id") or firebase_claims.get("sub")
            email = firebase_claims.get("email")
            if not uid:
                raise HTTPException(
                    status_code=status.HTTP_401_UNAUTHORIZED,
                    detail="Firebase token missing uid",
                    headers={"WWW-Authenticate": "Bearer"},
                )

            # Map to ERP User by firebase_uid or email
            user = db.query(User).filter(User.firebase_uid == uid).first()
            if not user and email:
                user = db.query(User).filter(User.email == email).first()
                if user:
                    user.firebase_uid = uid
                    db.commit()
                    db.refresh(user)

            # If user does not exist yet in ERP, safely create a default non-admin user
            if not user and email:
                base_username = email.split("@")[0].replace(".", "_")[:50]
                candidate_username = base_username
                idx = 1
                while db.query(User).filter(User.username == candidate_username).first():
                    candidate_username = f"{base_username}_{idx}"
                    idx += 1

                user = User(
                    username=candidate_username,
                    email=email,
                    full_name=firebase_claims.get("name") or candidate_username,
                    role=UserRole.SALESMAN,  # Never assign admin by default
                    is_active=True,
                    hashed_password=hash_password(str(uuid.uuid4())),
                    firebase_uid=uid,
                )
                db.add(user)
                db.commit()
                db.refresh(user)

            if user is None:
                raise HTTPException(
                    status_code=status.HTTP_401_UNAUTHORIZED,
                    detail="User not found in FactoryFlow ERP",
                    headers={"WWW-Authenticate": "Bearer"},
                )
            if not user.is_active:
                raise HTTPException(
                    status_code=status.HTTP_401_UNAUTHORIZED,
                    detail="Account is inactive",
                    headers={"WWW-Authenticate": "Bearer"},
                )
            return user

        if alg == "RS256":
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="Invalid or expired Firebase ID token",
                headers={"WWW-Authenticate": "Bearer"},
            )

    # 2. Local HS256 JWT token verification (tests, local credentials, seed accounts)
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
