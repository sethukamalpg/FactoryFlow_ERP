"""
Phase 3 — Authentication & 5-Role RBAC tests.

Isolation: Each test wraps in an outer transaction + SAVEPOINT so zero rows
persist to the live Supabase database.  Mirror of the Phase 2 adversarial
test pattern.

Fixtures from conftest.py:
  db_session  — isolated SQLAlchemy Session (rolls back on teardown)
  client      — FastAPI TestClient wired to db_session via app.dependency_overrides
"""
from __future__ import annotations

import uuid
from datetime import timedelta

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import text
from sqlalchemy.orm import Session

from app.core.security import (
    create_access_token,
    decode_token,
    hash_password,
    is_token_revoked,
    revoke_token,
    verify_password,
)
from app.main import app
from app.models.users import User, UserRole


# ---------------------------------------------------------------------------
# Helper — insert a test user into the rolled-back session
# ---------------------------------------------------------------------------

def _make_user(
    db: Session,
    *,
    username: str | None = None,
    email: str | None = None,
    role: UserRole = UserRole.SALESMAN,
    password: str = "Test@1234",
    is_active: bool = True,
) -> User:
    uid = uuid.uuid4()
    uname = username or f"test_{uid.hex[:8]}"
    em = email or f"{uname}@test.invalid"
    user = User(
        id=uid,
        username=uname,
        email=em,
        hashed_password=hash_password(password),
        full_name=f"Test {role.value}",
        role=role,
        is_active=is_active,
    )
    db.add(user)
    db.flush()
    return user


# ---------------------------------------------------------------------------
# 1. Password hashing & verification
# ---------------------------------------------------------------------------

class TestArgon2:
    def test_hash_is_deterministic_false(self):
        h1 = hash_password("secret")
        h2 = hash_password("secret")
        assert h1 != h2, "Argon2 must use random salt per call"

    def test_verify_correct(self):
        h = hash_password("correct_horse")
        assert verify_password("correct_horse", h) is True

    def test_verify_wrong(self):
        h = hash_password("correct_horse")
        assert verify_password("wrong_password", h) is False

    def test_verify_empty_string(self):
        h = hash_password("nonempty")
        assert verify_password("", h) is False


# ---------------------------------------------------------------------------
# 2. JWT creation & decoding
# ---------------------------------------------------------------------------

class TestJWT:
    def test_create_and_decode_roundtrip(self):
        token = create_access_token("user-id-123", email="a@b.com", role="ADMIN")
        payload = decode_token(token)
        assert payload["sub"] == "user-id-123"
        assert payload["email"] == "a@b.com"
        assert payload["role"] == "ADMIN"
        assert "jti" in payload
        assert "exp" in payload

    def test_expired_token_raises_401(self):
        from fastapi import HTTPException
        token = create_access_token(
            "uid", email="x@x.com", role="OWNER",
            expires_delta=timedelta(seconds=-1),
        )
        with pytest.raises(HTTPException) as exc_info:
            decode_token(token)
        assert exc_info.value.status_code == 401

    def test_tampered_token_raises_401(self):
        from fastapi import HTTPException
        token = create_access_token("uid", email="x@x.com", role="OWNER")
        bad_token = token[:-4] + "XXXX"
        with pytest.raises(HTTPException) as exc_info:
            decode_token(bad_token)
        assert exc_info.value.status_code == 401


# ---------------------------------------------------------------------------
# 3. JTI revocation
# ---------------------------------------------------------------------------

class TestJTIRevocation:
    def test_revoke_then_check(self):
        jti = str(uuid.uuid4())
        assert not is_token_revoked(jti)
        revoke_token(jti)
        assert is_token_revoked(jti)

    def test_unrelated_jti_not_revoked(self):
        jti_a = str(uuid.uuid4())
        jti_b = str(uuid.uuid4())
        revoke_token(jti_a)
        assert not is_token_revoked(jti_b)


# ---------------------------------------------------------------------------
# 4. POST /api/auth/login
# ---------------------------------------------------------------------------

class TestLogin:
    def test_login_success_username(self, db_session: Session, client: TestClient):
        user = _make_user(db_session, username="login_ok", password="Secure@99", role=UserRole.ADMIN)
        resp = client.post("/api/auth/login", json={"username": "login_ok", "password": "Secure@99"})
        assert resp.status_code == 200, resp.text
        body = resp.json()
        assert "access_token" in body
        assert body["role"] == "ADMIN"
        assert body["token_type"] == "bearer"
        assert body["full_name"] == user.full_name

    def test_login_success_via_email(self, db_session: Session, client: TestClient):
        _make_user(db_session, username="login_em", email="myemail@x.com", password="Secure@99")
        resp = client.post("/api/auth/login", json={"username": "myemail@x.com", "password": "Secure@99"})
        assert resp.status_code == 200, resp.text

    def test_login_wrong_password(self, db_session: Session, client: TestClient):
        _make_user(db_session, username="login_bad")
        resp = client.post("/api/auth/login", json={"username": "login_bad", "password": "Wrong@000"})
        assert resp.status_code == 401

    def test_login_nonexistent_user(self, client: TestClient):
        resp = client.post("/api/auth/login", json={"username": "ghost_user", "password": "Any@1234"})
        assert resp.status_code == 401

    def test_login_inactive_user(self, db_session: Session, client: TestClient):
        _make_user(db_session, username="inactive_user", password="Test@1234", is_active=False)
        resp = client.post("/api/auth/login", json={"username": "inactive_user", "password": "Test@1234"})
        assert resp.status_code == 401


# ---------------------------------------------------------------------------
# 5. GET /api/auth/me
# ---------------------------------------------------------------------------

class TestMe:
    def _login_token(self, client: TestClient, username: str, password: str = "Test@1234") -> str:
        resp = client.post("/api/auth/login", json={"username": username, "password": password})
        assert resp.status_code == 200, f"Login failed: {resp.text}"
        return resp.json()["access_token"]

    def test_me_authenticated(self, db_session: Session, client: TestClient):
        user = _make_user(db_session, username="me_user", role=UserRole.OWNER)
        token = self._login_token(client, "me_user")
        resp = client.get("/api/auth/me", headers={"Authorization": f"Bearer {token}"})
        assert resp.status_code == 200, resp.text
        body = resp.json()
        assert body["username"] == "me_user"
        assert body["role"] == "OWNER"
        assert "hashed_password" not in body

    def test_me_no_token(self, client: TestClient):
        resp = client.get("/api/auth/me")
        # Missing credentials must return 401 Unauthorized
        assert resp.status_code == 401

    def test_me_invalid_token(self, client: TestClient):
        resp = client.get("/api/auth/me", headers={"Authorization": "Bearer notavalidtoken"})
        assert resp.status_code == 401

    def test_me_expired_token(self, db_session: Session, client: TestClient):
        user = _make_user(db_session, username="me_expired", role=UserRole.SALESMAN)
        token = create_access_token(
            str(user.id), email=user.email, role=user.role.value,
            expires_delta=timedelta(seconds=-1),
        )
        resp = client.get("/api/auth/me", headers={"Authorization": f"Bearer {token}"})
        assert resp.status_code == 401


# ---------------------------------------------------------------------------
# 6. POST /api/auth/logout
# ---------------------------------------------------------------------------

class TestLogout:
    def _login_token(self, client: TestClient, username: str) -> str:
        resp = client.post("/api/auth/login", json={"username": username, "password": "Test@1234"})
        assert resp.status_code == 200, f"Login failed: {resp.text}"
        return resp.json()["access_token"]

    def test_logout_success(self, db_session: Session, client: TestClient):
        _make_user(db_session, username="logout_ok")
        token = self._login_token(client, "logout_ok")
        resp = client.post("/api/auth/logout", headers={"Authorization": f"Bearer {token}"})
        assert resp.status_code == 200
        assert "logged out" in resp.json()["message"].lower()

    def test_logout_then_me_returns_401(self, db_session: Session, client: TestClient):
        _make_user(db_session, username="logout_reuse")
        token = self._login_token(client, "logout_reuse")
        client.post("/api/auth/logout", headers={"Authorization": f"Bearer {token}"})
        resp = client.get("/api/auth/me", headers={"Authorization": f"Bearer {token}"})
        assert resp.status_code == 401

    def test_double_logout_idempotent(self, db_session: Session, client: TestClient):
        _make_user(db_session, username="logout_double")
        token = self._login_token(client, "logout_double")
        client.post("/api/auth/logout", headers={"Authorization": f"Bearer {token}"})
        resp = client.post("/api/auth/logout", headers={"Authorization": f"Bearer {token}"})
        assert resp.status_code == 200


# ---------------------------------------------------------------------------
# 7. Audit log events written
# ---------------------------------------------------------------------------

class TestAuditLogs:
    def _login_token(self, client: TestClient, username: str) -> str:
        resp = client.post("/api/auth/login", json={"username": username, "password": "Test@1234"})
        assert resp.status_code == 200, f"Login failed: {resp.text}"
        return resp.json()["access_token"]

    def test_login_audit_log_written(self, db_session: Session, client: TestClient):
        user = _make_user(db_session, username="audit_login_user")
        self._login_token(client, "audit_login_user")
        row = db_session.execute(
            text(
                "SELECT action, entity_id FROM audit_logs "
                "WHERE action='LOGIN' AND entity_id=:eid "
                "ORDER BY created_at DESC LIMIT 1"
            ),
            {"eid": str(user.id)},
        ).fetchone()
        assert row is not None, "LOGIN audit row not found"
        assert row.action == "LOGIN"

    def test_failed_login_audit_log_written(self, db_session: Session, client: TestClient):
        _make_user(db_session, username="audit_fail_user")
        client.post("/api/auth/login", json={"username": "audit_fail_user", "password": "WRONG"})
        row = db_session.execute(
            text(
                "SELECT action FROM audit_logs "
                "WHERE action='LOGIN_FAILED' "
                "ORDER BY created_at DESC LIMIT 1"
            )
        ).fetchone()
        assert row is not None, "LOGIN_FAILED audit row not found"

    def test_logout_audit_log_written(self, db_session: Session, client: TestClient):
        user = _make_user(db_session, username="audit_logout_user")
        token = self._login_token(client, "audit_logout_user")
        client.post("/api/auth/logout", headers={"Authorization": f"Bearer {token}"})
        row = db_session.execute(
            text(
                "SELECT action FROM audit_logs "
                "WHERE action='LOGOUT' AND entity_id=:eid "
                "ORDER BY created_at DESC LIMIT 1"
            ),
            {"eid": str(user.id)},
        ).fetchone()
        assert row is not None, "LOGOUT audit row not found"


# ---------------------------------------------------------------------------
# 8. Role-based access matrix
# ---------------------------------------------------------------------------

class TestRoleMatrix:
    def _make_token(self, db: Session, role: UserRole) -> str:
        uname = f"rbac_{role.value.lower()}_{uuid.uuid4().hex[:6]}"
        user = _make_user(db, username=uname, role=role)
        return create_access_token(str(user.id), email=user.email, role=user.role.value)

    @pytest.mark.parametrize("role", list(UserRole))
    def test_me_all_roles_200(self, db_session: Session, client: TestClient, role: UserRole):
        token = self._make_token(db_session, role)
        resp = client.get("/api/auth/me", headers={"Authorization": f"Bearer {token}"})
        assert resp.status_code == 200, f"Expected 200 for {role}, got {resp.status_code}: {resp.text}"
        assert resp.json()["role"] == role.value

    def test_auditor_guard_blocks_post(self, db_session: Session, client: TestClient):
        """AUDITOR must receive 403 on any write endpoint protected by auditor_read_only_guard."""
        from fastapi import APIRouter, Depends
        from app.dependencies.auth import auditor_read_only_guard

        test_router = APIRouter()

        @test_router.post("/test-auditor-write-guard")
        def _write_ep(user=Depends(auditor_read_only_guard)):
            return {"ok": True}

        app.include_router(test_router, prefix="/api")

        token = self._make_token(db_session, UserRole.AUDITOR)
        resp = client.post(
            "/api/test-auditor-write-guard",
            headers={"Authorization": f"Bearer {token}"},
        )
        assert resp.status_code == 403, f"Expected 403 for AUDITOR POST, got {resp.status_code}"

    def test_non_auditor_allowed_on_write(self, db_session: Session, client: TestClient):
        """Non-AUDITOR roles must NOT be blocked by auditor_read_only_guard on POST."""
        from fastapi import APIRouter, Depends
        from app.dependencies.auth import auditor_read_only_guard

        test_router2 = APIRouter()

        @test_router2.post("/test-non-auditor-write-allowed")
        def _write_ep2(user=Depends(auditor_read_only_guard)):
            return {"ok": True}

        app.include_router(test_router2, prefix="/api")

        for role in [UserRole.ADMIN, UserRole.OWNER, UserRole.SALESMAN, UserRole.PRODUCTION]:
            token = self._make_token(db_session, role)
            resp = client.post(
                "/api/test-non-auditor-write-allowed",
                headers={"Authorization": f"Bearer {token}"},
            )
            assert resp.status_code == 200, f"Expected 200 for {role} POST, got {resp.status_code}"

    def test_require_roles_blocks_wrong_role(self, db_session: Session, client: TestClient):
        """require_roles() dependency must block a user whose role isn't in the list."""
        from fastapi import APIRouter, Depends
        from app.dependencies.auth import require_roles

        test_router3 = APIRouter()

        @test_router3.get("/test-admin-only-endpoint")
        def _admin_ep(user=Depends(require_roles(UserRole.ADMIN, UserRole.OWNER))):
            return {"ok": True}

        app.include_router(test_router3, prefix="/api")

        # SALESMAN should be blocked → 403
        salesman_token = self._make_token(db_session, UserRole.SALESMAN)
        resp = client.get(
            "/api/test-admin-only-endpoint",
            headers={"Authorization": f"Bearer {salesman_token}"},
        )
        assert resp.status_code == 403, f"Expected 403 for SALESMAN, got {resp.status_code}"

        # ADMIN should pass → 200
        admin_token = self._make_token(db_session, UserRole.ADMIN)
        resp = client.get(
            "/api/test-admin-only-endpoint",
            headers={"Authorization": f"Bearer {admin_token}"},
        )
        assert resp.status_code == 200, f"Expected 200 for ADMIN, got {resp.status_code}"
