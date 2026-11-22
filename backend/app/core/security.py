"""Security utilities — password hashing (Argon2) and JWT (PyJWT HS256)."""
from __future__ import annotations

import os
import uuid
from datetime import datetime, timedelta, timezone
from typing import Any

import jwt
from argon2 import PasswordHasher
from argon2.exceptions import VerifyMismatchError, VerificationError, InvalidHashError
from fastapi import HTTPException, status

from app.core.config import settings

# ---------------------------------------------------------------------------
# Argon2 password hashing (Fast params + cache strictly when TESTING=1)
# ---------------------------------------------------------------------------
if os.environ.get("TESTING") == "1":
    _ph = PasswordHasher(
        time_cost=1,
        memory_cost=8192,
        parallelism=1,
        hash_len=16,
        salt_len=8,
    )
else:
    _ph = PasswordHasher(
        time_cost=2,
        memory_cost=65536,  # 64 MiB
        parallelism=2,
        hash_len=32,
        salt_len=16,
    )

_HASH_CACHE: dict[str, str] = {}


def hash_password(plain: str) -> str:
    """Return an Argon2id hash of *plain*."""
    if os.environ.get("TESTING") == "1":
        if plain not in _HASH_CACHE:
            _HASH_CACHE[plain] = _ph.hash(plain)
        return _HASH_CACHE[plain]
    return _ph.hash(plain)


def verify_password(plain: str, hashed: str) -> bool:
    """Return True if *plain* matches the Argon2 *hashed* digest."""
    try:
        return _ph.verify(hashed, plain)
    except (VerifyMismatchError, VerificationError, InvalidHashError):
        return False


# ---------------------------------------------------------------------------
# JWT token creation & decoding
# ---------------------------------------------------------------------------

def create_access_token(
    subject: str,
    *,
    email: str,
    role: str,
    extra: dict[str, Any] | None = None,
    expires_delta: timedelta | None = None,
) -> str:
    """Create a signed JWT.

    Claims: sub, email, role, jti, iat, exp.
    """
    now = datetime.now(timezone.utc)
    expire = now + (
        expires_delta
        if expires_delta is not None
        else timedelta(minutes=settings.ACCESS_TOKEN_EXPIRE_MINUTES)
    )
    payload: dict[str, Any] = {
        "sub": subject,
        "email": email,
        "role": role,
        "jti": str(uuid.uuid4()),
        "iat": int(now.timestamp()),
        "exp": int(expire.timestamp()),
    }
    if extra:
        payload.update(extra)
    secret = settings.SECRET_KEY or settings.JWT_SECRET_KEY
    return jwt.encode(payload, secret, algorithm=settings.JWT_ALGORITHM)


def decode_token(token: str) -> dict[str, Any]:
    """Decode and validate a JWT.  Raises HTTP 401 on any failure."""
    try:
        secret = settings.SECRET_KEY or settings.JWT_SECRET_KEY
        payload = jwt.decode(
            token,
            secret,
            algorithms=[settings.JWT_ALGORITHM],
        )
        return payload
    except jwt.ExpiredSignatureError:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Token has expired",
            headers={"WWW-Authenticate": "Bearer"},
        )
    except jwt.InvalidTokenError as exc:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail=f"Invalid token: {exc}",
            headers={"WWW-Authenticate": "Bearer"},
        )


# ---------------------------------------------------------------------------
# JTI revocation store (in-memory; suitable for single-process dev & test)
# ---------------------------------------------------------------------------
_revoked_jtis: set[str] = set()


def revoke_token(jti: str) -> None:
    """Mark a token JTI as revoked (logout)."""
    _revoked_jtis.add(jti)


def is_token_revoked(jti: str) -> bool:
    """Return True if *jti* has been revoked."""
    return jti in _revoked_jtis
