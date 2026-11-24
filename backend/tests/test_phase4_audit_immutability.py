"""
Phase 4: Transactional Audit Service, Decimal-Safe JSON Serialization,
Idempotency Guard & Database Immutability Verification.

PostgreSQL 16 Integration Tests:
- Decimal-Safe snapshot serialization (Decimals converted to exact strings, NEVER floats).
- Sensitive field redaction (password_hash, hashed_password, secrets).
- Atomicity verification (unit-of-work rollback ensures zero orphaned audit entries).
- Live PostgreSQL trigger immutability checks on audit_logs, stock_ledger, and invoices.
- Idempotency replay (200 cached) vs mutated payload detection (409 Conflict).
- Audit query endpoint RBAC (AUDITOR, ADMIN, OWNER allowed; SALESMAN, PRODUCTION 403).
"""
from __future__ import annotations

import uuid
import os
from datetime import datetime, timezone
from decimal import Decimal

import pytest
from fastapi import HTTPException
from fastapi.testclient import TestClient
from sqlalchemy import text
from sqlalchemy.orm import Session

from app.core.security import create_access_token, hash_password
from app.models.audit import AuditLog, IdempotencyKey
from app.models.users import User, UserRole
from app.services.audit_service import (
    model_to_audit_dict,
    record_audit_event,
    serialize_audit_data,
)
from app.services.idempotency_service import (
    check_idempotency,
    compute_request_hash,
    store_idempotency_response,
)


# ---------------------------------------------------------------------------
# Test Helpers
# ---------------------------------------------------------------------------

def _create_user(
    db: Session,
    *,
    role: UserRole = UserRole.ADMIN,
    username: str | None = None,
) -> User:
    uid = uuid.uuid4()
    uname = username or f"u_{uid.hex[:8]}"
    user = User(
        id=uid,
        username=uname,
        email=f"{uname}@factoryflow.in",
        hashed_password=hash_password("Demo@1234"),
        full_name=f"User {role.value}",
        role=role,
        is_active=True,
    )
    db.add(user)
    db.flush()
    return user


def _auth_token(user: User) -> str:
    return create_access_token(
        str(user.id),
        email=user.email,
        role=user.role.value,
    )


# ══════════════════════════════════════════════════════════════════════════════
# 1. DECIMAL-SAFE SERIALIZATION & MODEL SNAPSHOTS
# ══════════════════════════════════════════════════════════════════════════════

class TestAuditServiceSnapshots:
    def test_decimal_serialization_exact_string_never_float(self):
        """CRITICAL: Decimals must serialize to exact string representation, NEVER float."""
        test_payload = {
            "weight_g": Decimal("40000.0000"),
            "price": Decimal("14.20"),
            "variance_pct": Decimal("3.0000"),
            "nested": {
                "unit_cost": Decimal("25.123456"),
            },
            "quantities": [Decimal("10.0000"), Decimal("20.5000")],
        }

        serialized = serialize_audit_data(test_payload)

        # Assert all decimals became strings
        assert isinstance(serialized["weight_g"], str)
        assert serialized["weight_g"] == "40000.0000"

        assert isinstance(serialized["price"], str)
        assert serialized["price"] == "14.20"

        assert isinstance(serialized["variance_pct"], str)
        assert serialized["variance_pct"] == "3.0000"

        assert isinstance(serialized["nested"]["unit_cost"], str)
        assert serialized["nested"]["unit_cost"] == "25.123456"

        assert isinstance(serialized["quantities"][0], str)
        assert serialized["quantities"][0] == "10.0000"
        assert serialized["quantities"][1] == "20.5000"

        # Explicitly verify NO floats exist in the entire tree
        def _check_no_floats(obj):
            if isinstance(obj, float):
                raise AssertionError(f"Found float in audit serialization: {obj}")
            if isinstance(obj, dict):
                for v in obj.values():
                    _check_no_floats(v)
            elif isinstance(obj, list):
                for item in obj:
                    _check_no_floats(item)

        _check_no_floats(serialized)

    def test_sensitive_fields_scrubbed(self, db_session: Session):
        """Sensitive credential fields must be excluded from model snapshot."""
        user = _create_user(db_session, role=UserRole.SALESMAN)
        snapshot = model_to_audit_dict(user)

        assert "hashed_password" not in snapshot
        assert "password" not in snapshot
        assert "password_hash" not in snapshot
        assert snapshot["username"] == user.username
        assert snapshot["role"] == "SALESMAN"

    def test_record_create_update_cancel_snapshots(self, db_session: Session):
        """Recording CREATE, UPDATE, and CANCEL events captures Decimal-exact snapshots."""
        user = _create_user(db_session, role=UserRole.ADMIN)
        entity_id = str(uuid.uuid4())

        # 1. CREATE event
        create_after = {
            "item_code": "SKU-MUR-200",
            "pack_weight_g": Decimal("200.0000"),
            "selling_price": Decimal("35.00"),
            "status": "DRAFT",
        }
        log_create = record_audit_event(
            db_session,
            action="CREATE",
            entity_type="product_variants",
            entity_id=entity_id,
            user_id=user.id,
            role=user.role.value,
            before_json=None,
            after_json=create_after,
        )
        assert log_create.action == "CREATE"
        assert log_create.before_data is None
        assert log_create.after_data["pack_weight_g"] == "200.0000"
        assert log_create.after_data["selling_price"] == "35.00"

        # 2. UPDATE event
        update_before = create_after
        update_after = {
            "item_code": "SKU-MUR-200",
            "pack_weight_g": Decimal("200.0000"),
            "selling_price": Decimal("38.50"),
            "status": "APPROVED",
        }
        log_update = record_audit_event(
            db_session,
            action="UPDATE",
            entity_type="product_variants",
            entity_id=entity_id,
            user_id=user.id,
            role=user.role.value,
            before_json=update_before,
            after_json=update_after,
        )
        assert log_update.action == "UPDATE"
        assert log_update.before_data["selling_price"] == "35.00"
        assert log_update.after_data["selling_price"] == "38.50"

        # 3. CANCEL event
        cancel_before = update_after
        cancel_after = {**update_after, "status": "CANCELLED"}
        log_cancel = record_audit_event(
            db_session,
            action="CANCEL",
            entity_type="product_variants",
            entity_id=entity_id,
            user_id=user.id,
            role=user.role.value,
            before_json=cancel_before,
            after_json=cancel_after,
        )
        assert log_cancel.action == "CANCEL"
        assert log_cancel.after_data["status"] == "CANCELLED"


# ══════════════════════════════════════════════════════════════════════════════
# 2. DATABASE IMMUTABILITY TRIGGERS
# ══════════════════════════════════════════════════════════════════════════════

@pytest.mark.skipif(
    not os.environ.get("DATABASE_URL", "").startswith("postgresql"),
    reason="PostgreSQL triggers are required for database immutability checks.",
)
class TestDatabaseImmutabilityTriggers:
    def test_audit_logs_raw_sql_update_blocked(self, db_session: Session):
        """Direct raw SQL UPDATE on audit_logs must raise a PostgreSQL exception."""
        user = _create_user(db_session, role=UserRole.ADMIN)
        log = record_audit_event(
            db_session,
            action="CREATE",
            entity_type="test_entity",
            entity_id="123",
            user_id=user.id,
        )
        log_id = log.id

        with pytest.raises(Exception) as exc_info:
            db_session.execute(
                text("UPDATE audit_logs SET action = 'MODIFIED' WHERE id = :id"),
                {"id": log_id},
            )
            db_session.flush()
        db_session.rollback()
        assert "immutable" in str(exc_info.value).lower()

    def test_audit_logs_raw_sql_delete_blocked(self, db_session: Session):
        """Direct raw SQL DELETE on audit_logs must raise a PostgreSQL exception."""
        user = _create_user(db_session, role=UserRole.ADMIN)
        log = record_audit_event(
            db_session,
            action="CREATE",
            entity_type="test_entity",
            entity_id="123",
            user_id=user.id,
        )
        log_id = log.id

        with pytest.raises(Exception) as exc_info:
            db_session.execute(
                text("DELETE FROM audit_logs WHERE id = :id"),
                {"id": log_id},
            )
            db_session.flush()
        db_session.rollback()
        assert "immutable" in str(exc_info.value).lower()

    def test_stock_ledger_raw_sql_update_blocked(self, db_session: Session):
        """Direct raw SQL UPDATE on stock_ledger must be blocked by trigger."""
        item_id = uuid.uuid4()
        user = _create_user(db_session, role=UserRole.ADMIN)

        # Create prerequisite item
        db_session.execute(text("""
            INSERT INTO items (id, sku, name, item_type, base_unit, display_unit, conversion_factor, gst_rate)
            VALUES (:id, :sku, 'Test RM Seed Upd', 'RAW_MATERIAL', 'KG', 'KG', 1.0000, 5.0000)
        """), {"id": item_id, "sku": f"SKU-{uuid.uuid4().hex[:6]}"})

        ledger_id = uuid.uuid4()
        db_session.execute(text("""
            INSERT INTO stock_ledger (id, item_id, txn_type, ref_type, ref_id,
                                      qty_delta_base, unit_cost_base, created_by, created_at)
            VALUES (:id, :item_id, 'PURCHASE_RECEIPT', 'PURCHASE', gen_random_uuid(),
                    100.0000, 50.000000, :uid, now())
        """), {"id": ledger_id, "item_id": item_id, "uid": user.id})
        db_session.flush()

        # UPDATE must be blocked
        with pytest.raises(Exception) as exc_info:
            db_session.execute(
                text("UPDATE stock_ledger SET qty_delta_base = 200.0000 WHERE id = :id"),
                {"id": ledger_id},
            )
            db_session.flush()
        db_session.rollback()
        assert "immutable" in str(exc_info.value).lower()

    def test_stock_ledger_raw_sql_delete_blocked(self, db_session: Session):
        """Direct raw SQL DELETE on stock_ledger must be blocked by trigger."""
        item_id = uuid.uuid4()
        user = _create_user(db_session, role=UserRole.ADMIN)

        # Create prerequisite item
        db_session.execute(text("""
            INSERT INTO items (id, sku, name, item_type, base_unit, display_unit, conversion_factor, gst_rate)
            VALUES (:id, :sku, 'Test RM Seed Del', 'RAW_MATERIAL', 'KG', 'KG', 1.0000, 5.0000)
        """), {"id": item_id, "sku": f"SKU-{uuid.uuid4().hex[:6]}"})

        ledger_id = uuid.uuid4()
        db_session.execute(text("""
            INSERT INTO stock_ledger (id, item_id, txn_type, ref_type, ref_id,
                                      qty_delta_base, unit_cost_base, created_by, created_at)
            VALUES (:id, :item_id, 'PURCHASE_RECEIPT', 'PURCHASE', gen_random_uuid(),
                    100.0000, 50.000000, :uid, now())
        """), {"id": ledger_id, "item_id": item_id, "uid": user.id})
        db_session.flush()

        # DELETE must be blocked
        with pytest.raises(Exception) as exc_info:
            db_session.execute(
                text("DELETE FROM stock_ledger WHERE id = :id"),
                {"id": ledger_id},
            )
            db_session.flush()
        db_session.rollback()
        assert "immutable" in str(exc_info.value).lower()

    def test_invoices_raw_sql_delete_blocked(self, db_session: Session):
        """Direct raw SQL DELETE on invoices must raise a PostgreSQL exception."""
        user = _create_user(db_session, role=UserRole.ADMIN)
        cust_id = uuid.uuid4()
        db_session.execute(text("""
            INSERT INTO customers (id, name, customer_type, state_code, credit_limit)
            VALUES (:id, 'Test Customer TN', 'DISTRIBUTOR', 'TN', 50000.00)
        """), {"id": cust_id})

        inv_id = uuid.uuid4()
        db_session.execute(text("""
            INSERT INTO invoices (id, customer_id, created_by, invoice_number, invoice_date,
                                  status, taxable_amount, cgst_amount, sgst_amount, igst_amount,
                                  grand_total, created_at, updated_at)
            VALUES (:id, :cust, :uid, :num, now()::date, 'POSTED',
                    1000.00, 25.00, 25.00, 0.00, 1050.00, now(), now())
        """), {"id": inv_id, "cust": cust_id, "uid": user.id, "num": f"INV-{uuid.uuid4().hex[:6]}"})
        db_session.flush()

        # Hard DELETE must be blocked
        with pytest.raises(Exception) as exc_info:
            db_session.execute(
                text("DELETE FROM invoices WHERE id = :id"),
                {"id": inv_id},
            )
            db_session.flush()
        db_session.rollback()
        assert "invoices cannot be deleted" in str(exc_info.value).lower() or "immutable" in str(exc_info.value).lower()


# ══════════════════════════════════════════════════════════════════════════════
# 3. ATOMICITY & TRANSACTION ROLLBACK PROOF
# ══════════════════════════════════════════════════════════════════════════════

class TestAtomicityAndTransactionRollbackProof:
    def test_audit_rolls_back_atomically_on_business_failure(self, db_session: Session):
        """
        Proof of Atomicity:
        Simulate an unhandled exception AFTER record_audit_event flushes inside a
        unit-of-work transaction. Verify ZERO orphaned audit entries remain in PostgreSQL.
        """
        user = _create_user(db_session, role=UserRole.ADMIN)
        unique_entity_id = f"test-atomicity-{uuid.uuid4()}"

        # Unit of work with intentional failure
        try:
            # 1. Record audit event (flushes, but does NOT commit)
            record_audit_event(
                db_session,
                action="CREATE",
                entity_type="sales_orders",
                entity_id=unique_entity_id,
                user_id=user.id,
                role=user.role.value,
                after_json={"total_amount": "5000.00", "status": "DRAFT"},
            )

            # 2. Simulated business failure mid-operation (e.g. invalid inventory)
            raise RuntimeError("Simulated mid-operation transaction failure!")

            # 3. db_session.commit() would normally be here
        except RuntimeError:
            db_session.rollback()

        # Query live database for the audit entry
        row = db_session.execute(
            text("SELECT id FROM audit_logs WHERE entity_id = :eid"),
            {"eid": unique_entity_id},
        ).fetchone()

        assert row is None, (
            f"Atomicity violation! Orphaned audit entry found for entity_id={unique_entity_id} "
            "after transaction rollback."
        )


# ══════════════════════════════════════════════════════════════════════════════
# 4. IDEMPOTENCY SERVICE & PAYLOAD HASHING
# ══════════════════════════════════════════════════════════════════════════════

class TestIdempotencyService:
    def test_compute_request_hash_deterministic(self):
        payload1 = {"b": 2, "a": 1, "price": Decimal("10.50")}
        payload2 = {"a": 1, "price": Decimal("10.50"), "b": 2}
        assert compute_request_hash(payload1) == compute_request_hash(payload2)

    def test_compute_request_hash_differs_on_mutation(self):
        payload1 = {"item": "A", "qty": Decimal("10.00")}
        payload2 = {"item": "A", "qty": Decimal("10.01")}
        assert compute_request_hash(payload1) != compute_request_hash(payload2)

    def test_idempotency_replay_cached_response(self, db_session: Session):
        client_uuid = f"idemp-{uuid.uuid4()}"
        endpoint = "/api/v1/orders"
        payload = {"customer_id": "cust-1", "amount": Decimal("1500.00")}

        # 1. First execution: not replayed
        res1 = check_idempotency(
            db_session,
            client_uuid=client_uuid,
            endpoint=endpoint,
            payload=payload,
        )
        assert res1.is_replayed is False
        assert res1.cached_status is None

        # Store successful result
        store_idempotency_response(
            db_session,
            client_uuid=client_uuid,
            response_status=201,
            response_body={"order_id": "ORD-123", "status": "CONFIRMED"},
        )

        # 2. Second execution with identical payload: replay cached 201 response
        res2 = check_idempotency(
            db_session,
            client_uuid=client_uuid,
            endpoint=endpoint,
            payload=payload,
        )
        assert res2.is_replayed is True
        assert res2.cached_status == 201
        assert res2.cached_body["order_id"] == "ORD-123"

    def test_idempotency_payload_mutation_raises_409_conflict(self, db_session: Session):
        client_uuid = f"idemp-conflict-{uuid.uuid4()}"
        endpoint = "/api/v1/orders"
        payload_orig = {"customer_id": "cust-1", "amount": Decimal("1500.00")}
        payload_mutated = {"customer_id": "cust-1", "amount": Decimal("9999.00")}

        # 1. First execution
        res1 = check_idempotency(
            db_session,
            client_uuid=client_uuid,
            endpoint=endpoint,
            payload=payload_orig,
        )
        assert res1.is_replayed is False

        # 2. Reusing same client_uuid with mutated payload -> 409 Conflict
        with pytest.raises(HTTPException) as exc_info:
            check_idempotency(
                db_session,
                client_uuid=client_uuid,
                endpoint=endpoint,
                payload=payload_mutated,
            )

        assert exc_info.value.status_code == 409
        assert "conflict" in exc_info.value.detail.lower()


# ══════════════════════════════════════════════════════════════════════════════
# 5. AUDIT QUERY ENDPOINT & RBAC
# ══════════════════════════════════════════════════════════════════════════════

class TestAuditQueryEndpoint:
    @pytest.mark.parametrize("role", [UserRole.AUDITOR, UserRole.ADMIN, UserRole.OWNER])
    def test_audit_logs_accessible_by_auditor_admin_owner(
        self, db_session: Session, client: TestClient, role: UserRole
    ):
        user = _create_user(db_session, role=role)
        token = _auth_token(user)

        resp = client.get(
            "/api/audit-logs",
            headers={"Authorization": f"Bearer {token}"},
        )
        assert resp.status_code == 200
        data = resp.json()
        assert "items" in data
        assert "total" in data
        assert "page" in data

    @pytest.mark.parametrize("role", [UserRole.SALESMAN, UserRole.PRODUCTION])
    def test_audit_logs_forbidden_for_salesman_and_production(
        self, db_session: Session, client: TestClient, role: UserRole
    ):
        user = _create_user(db_session, role=role)
        token = _auth_token(user)

        resp = client.get(
            "/api/audit-logs",
            headers={"Authorization": f"Bearer {token}"},
        )
        assert resp.status_code == 403

    def test_audit_logs_unauthenticated_returns_401(self, client: TestClient):
        resp = client.get("/api/audit-logs")
        assert resp.status_code == 401

    def test_audit_logs_filtering_and_pagination(self, db_session: Session, client: TestClient):
        user = _create_user(db_session, role=UserRole.OWNER)
        token = _auth_token(user)

        target_eid = f"filter-eid-{uuid.uuid4().hex[:8]}"

        # Seed 3 audit entries with distinct properties
        record_audit_event(
            db_session,
            action="CREATE",
            entity_type="target_table",
            entity_id=target_eid,
            user_id=user.id,
            role=user.role.value,
            after_json={"key": "val1"},
        )
        record_audit_event(
            db_session,
            action="UPDATE",
            entity_type="target_table",
            entity_id=target_eid,
            user_id=user.id,
            role=user.role.value,
            after_json={"key": "val2"},
        )
        record_audit_event(
            db_session,
            action="LOGIN",
            entity_type="users",
            entity_id=str(user.id),
            user_id=user.id,
            role=user.role.value,
        )

        # Filter by entity_type and entity_id
        resp = client.get(
            f"/api/audit-logs?entity_type=target_table&entity_id={target_eid}",
            headers={"Authorization": f"Bearer {token}"},
        )
        assert resp.status_code == 200
        data = resp.json()
        assert data["total"] == 2
        assert len(data["items"]) == 2
        assert all(it["entity_id"] == target_eid for it in data["items"])

        # Filter by action=CREATE
        resp_act = client.get(
            f"/api/audit-logs?entity_type=target_table&action=CREATE",
            headers={"Authorization": f"Bearer {token}"},
        )
        assert resp_act.status_code == 200
        data_act = resp_act.json()
        assert any(it["action"] == "CREATE" and it["entity_id"] == target_eid for it in data_act["items"])
