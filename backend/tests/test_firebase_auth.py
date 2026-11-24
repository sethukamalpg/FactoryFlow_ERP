"""Unit tests for Firebase token verification, user mapping, and RBAC enforcement."""
import uuid
from unittest.mock import patch
from fastapi import status
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from app.core.security import hash_password
from app.models.users import User, UserRole


def test_missing_token_returns_401(client: TestClient):
    """Request without Authorization header to protected endpoint must return 401."""
    res = client.get("/api/auth/me")
    assert res.status_code == status.HTTP_401_UNAUTHORIZED


def test_invalid_token_returns_401(client: TestClient):
    """Request with garbage Bearer token must return 401."""
    res = client.get("/api/auth/me", headers={"Authorization": "Bearer invalid.malformed.token"})
    assert res.status_code == status.HTTP_401_UNAUTHORIZED


def test_firebase_token_existing_user_mapping(client: TestClient, db_session: Session):
    """When a Firebase token is verified, it should link to existing user by email and assign firebase_uid."""
    test_email = f"test_fb_{uuid.uuid4().hex[:6]}@factoryflow.in"
    user = User(
        username=f"fb_user_{uuid.uuid4().hex[:6]}",
        email=test_email,
        full_name="Firebase Existing User",
        hashed_password=hash_password("Pass123!"),
        role=UserRole.ADMIN,
        is_active=True,
    )
    db_session.add(user)
    db_session.commit()
    db_session.refresh(user)

    fb_uid = f"firebase_uid_{uuid.uuid4().hex[:8]}"
    mock_claims = {
        "uid": fb_uid,
        "email": test_email,
        "name": "Firebase Existing User",
    }

    with patch("app.dependencies.auth.verify_firebase_id_token", return_value=mock_claims):
        res = client.get("/api/auth/me", headers={"Authorization": f"Bearer mock_fb_token_{fb_uid}"})
        assert res.status_code == status.HTTP_200_OK
        data = res.json()
        assert data["email"] == test_email
        assert data["role"] == "ADMIN"

    # Verify database was updated with firebase_uid
    db_session.refresh(user)
    assert user.firebase_uid == fb_uid


def test_firebase_token_auto_provisions_non_admin_user(client: TestClient, db_session: Session):
    """New Firebase user should be safely provisioned as non-admin (SALESMAN)."""
    new_email = f"new_fb_user_{uuid.uuid4().hex[:6]}@example.com"
    fb_uid = f"firebase_uid_{uuid.uuid4().hex[:8]}"
    mock_claims = {
        "uid": fb_uid,
        "email": new_email,
        "name": "Brand New Firebase User",
    }

    with patch("app.dependencies.auth.verify_firebase_id_token", return_value=mock_claims):
        res = client.get("/api/auth/me", headers={"Authorization": f"Bearer mock_fb_token_{fb_uid}"})
        assert res.status_code == status.HTTP_200_OK
        data = res.json()
        assert data["email"] == new_email
        # Role MUST NOT be ADMIN per Step 6 rules:
        assert data["role"] == "SALESMAN"

    # Verify user exists in database
    created_user = db_session.query(User).filter(User.firebase_uid == fb_uid).first()
    assert created_user is not None
    assert created_user.email == new_email
    assert created_user.role == UserRole.SALESMAN


def test_firebase_rbac_enforcement(client: TestClient, db_session: Session):
    """A non-admin user authenticated via Firebase cannot access admin-only endpoints (403 Forbidden)."""
    salesman_email = f"sales_fb_{uuid.uuid4().hex[:6]}@factoryflow.in"
    user = User(
        username=f"sales_fb_{uuid.uuid4().hex[:6]}",
        email=salesman_email,
        full_name="Sales Operator",
        hashed_password=hash_password("Pass123!"),
        role=UserRole.SALESMAN,
        is_active=True,
    )
    db_session.add(user)
    db_session.commit()

    fb_uid = f"firebase_uid_{uuid.uuid4().hex[:8]}"
    mock_claims = {
        "uid": fb_uid,
        "email": salesman_email,
        "name": "Sales Operator",
    }

    with patch("app.dependencies.auth.verify_firebase_id_token", return_value=mock_claims):
        # Attempt to access an admin-only endpoint: POST /api/auth/users
        res = client.post(
            "/api/auth/users",
            json={
                "username": "hacker",
                "email": "hacker@test.com",
                "password": "Password@123",
                "full_name": "Hacker User",
                "role": "ADMIN",
            },
            headers={"Authorization": f"Bearer mock_fb_token_{fb_uid}"},
        )
        # Must be rejected with 403 Forbidden
        assert res.status_code == status.HTTP_403_FORBIDDEN


def test_inactive_firebase_user_returns_401(client: TestClient, db_session: Session):
    """An inactive user authenticated via Firebase must be rejected with 401."""
    inactive_email = f"inactive_{uuid.uuid4().hex[:6]}@factoryflow.in"
    user = User(
        username=f"inactive_{uuid.uuid4().hex[:6]}",
        email=inactive_email,
        full_name="Inactive Operator",
        hashed_password=hash_password("Pass123!"),
        role=UserRole.SALESMAN,
        is_active=False,
    )
    db_session.add(user)
    db_session.commit()

    fb_uid = f"firebase_uid_{uuid.uuid4().hex[:8]}"
    mock_claims = {
        "uid": fb_uid,
        "email": inactive_email,
        "name": "Inactive Operator",
    }

    with patch("app.dependencies.auth.verify_firebase_id_token", return_value=mock_claims):
        res = client.get("/api/auth/me", headers={"Authorization": f"Bearer mock_fb_token_{fb_uid}"})
        assert res.status_code == status.HTTP_401_UNAUTHORIZED
        assert "inactive" in res.json().get("detail", "").lower()
