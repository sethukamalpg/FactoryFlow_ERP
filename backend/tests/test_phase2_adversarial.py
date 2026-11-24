"""
Phase 2b Adversarial Test Suite — Verifies schema hardening, trigger tightening,
and row-level locking strictly against PostgreSQL 16 with zero test pollution.
"""
import os
import uuid
from datetime import date, datetime, timezone
from decimal import Decimal

import pytest
from sqlalchemy import create_engine, inspect, text
from sqlalchemy.exc import DBAPIError, IntegrityError, OperationalError
from sqlalchemy.orm import Session

from app.db.base import Base
from app.models import *  # noqa: F401, F403


def _load_db_url() -> str:
    url = os.environ.get("DATABASE_URL")
    if url:
        return url
    env_path = os.path.join(os.path.dirname(__file__), "..", ".env")
    with open(env_path, "r", encoding="utf-8") as f:
        for line in f:
            if line.startswith("DATABASE_URL"):
                return line.split("=", 1)[1].strip()
    raise RuntimeError("DATABASE_URL not found")


DATABASE_URL = _load_db_url()
pytestmark = pytest.mark.skipif(
    not DATABASE_URL.startswith("postgresql"),
    reason="PostgreSQL 16 is required for trigger and row-locking tests; set TEST_DATABASE_URL to run them.",
)


@pytest.fixture(scope="session")
def engine():
    eng = create_engine(DATABASE_URL, pool_pre_ping=True, pool_size=5, max_overflow=5)
    yield eng
    eng.dispose()


@pytest.fixture(scope="function")
def db(engine):
    """
    Per-test database session using an outer transaction with SAVEPOINT mode.
    Guarantees ZERO junk rows persist to Supabase.
    """
    conn = engine.connect()
    outer_tx = conn.begin()
    session = Session(bind=conn, join_transaction_mode="create_savepoint")
    try:
        yield session
    finally:
        session.close()
        outer_tx.rollback()
        conn.close()


# ══════════════════════════════════════════════════════════════════════════════
# 1. ORM METADATA VS LIVE POSTGRESQL DRIFT CHECK
# ══════════════════════════════════════════════════════════════════════════════
def test_orm_metadata_vs_database_drift(engine):
    """Verify zero drift between SQLAlchemy Base.metadata and live PostgreSQL schema."""
    insp = inspect(engine)
    live_tables = set(insp.get_table_names(schema="public"))
    mismatches = []

    for table_name, table in Base.metadata.tables.items():
        if table_name not in live_tables:
            mismatches.append(f"Missing table in PostgreSQL: {table_name}")
            continue

        live_cols = {c["name"]: c for c in insp.get_columns(table_name, schema="public")}
        for col in table.columns:
            if col.name not in live_cols:
                mismatches.append(f"Missing column in {table_name}: {col.name}")
                continue

            live_col = live_cols[col.name]
            # Check Numeric precision/scale
            if hasattr(col.type, "precision") and col.type.precision is not None:
                live_prec = getattr(live_col["type"], "precision", None)
                live_scale = getattr(live_col["type"], "scale", None)
                if live_prec != col.type.precision or live_scale != col.type.scale:
                    mismatches.append(
                        f"Precision mismatch on {table_name}.{col.name}: "
                        f"ORM=({col.type.precision},{col.type.scale}) vs "
                        f"Live=({live_prec},{live_scale})"
                    )

    assert not mismatches, f"Schema drift detected:\n" + "\n".join(mismatches)


# ══════════════════════════════════════════════════════════════════════════════
# 2. FOREIGN KEY ON DELETE RESTRICT & DELETION BLOCKING
# ══════════════════════════════════════════════════════════════════════════════
def test_all_foreign_keys_are_on_delete_restrict(db):
    """Every foreign key in public must specify ON DELETE RESTRICT (confdeltype = 'r')."""
    rows = db.execute(text("""
        SELECT conname, confdeltype, conrelid::regclass, confrelid::regclass
        FROM pg_constraint
        JOIN pg_namespace ON pg_namespace.oid = pg_constraint.connamespace
        WHERE pg_constraint.contype = 'f' AND pg_namespace.nspname = 'public';
    """)).fetchall()

    assert len(rows) > 0, "No foreign keys found in public schema"
    violating = [r for r in rows if r[1] != "r"]
    assert not violating, f"Found foreign keys without ON DELETE RESTRICT: {violating}"


def test_delete_item_blocked_by_foreign_key_restrict(db):
    """Deleting an item referenced by child rows must be blocked by RESTRICT."""
    item_id = uuid.uuid4()
    sku = f"SKU-{uuid.uuid4().hex[:8].upper()}"
    db.execute(text("""
        INSERT INTO items (id, sku, name, item_type, base_unit, display_unit,
            conversion_factor, gst_rate, is_active, created_at, updated_at)
        VALUES (:id, :sku, 'FK Item', 'RAW_MATERIAL', 'g', 'kg',
            1000.0000, 5.0000, true, now(), now())
    """), {"id": item_id, "sku": sku})

    layer_id = uuid.uuid4()
    db.execute(text("""
        INSERT INTO fifo_cost_layers (id, item_id, initial_qty_base, remaining_qty_base,
            unit_cost_base, created_at)
        VALUES (:id, :item_id, 100.0000, 100.0000, 1.500000, now())
    """), {"id": layer_id, "item_id": item_id})
    db.commit()

    with pytest.raises(IntegrityError) as exc_info:
        db.execute(text("DELETE FROM items WHERE id = :id"), {"id": item_id})
        db.commit()
    db.rollback()

    err = str(exc_info.value).lower()
    assert "foreign key" in err or "violates" in err or "fifo_cost_layers" in err


# ══════════════════════════════════════════════════════════════════════════════
# 3. INVOICE IMMUTABILITY FIELDS TRIGGER
# ══════════════════════════════════════════════════════════════════════════════
def test_invoice_immutable_financial_fields_trigger(db):
    """
    Updating grand_total or taxable_amount on a POSTED invoice must be blocked by
    trg_invoices_immutable_fields.
    """
    user_id = _create_test_user(db)
    cust_id = _create_test_customer(db)
    inv_id = uuid.uuid4()
    inv_num = f"INV-IMM-{uuid.uuid4().hex[:6].upper()}"

    db.execute(text("""
        INSERT INTO invoices (id, customer_id, created_by, invoice_number, invoice_date,
            status, taxable_amount, cgst_amount, sgst_amount, igst_amount,
            grand_total, created_at, updated_at)
        VALUES (:id, :cust, :uid, :num, now()::date, 'POSTED',
            1000.00, 25.00, 25.00, 0.00, 1050.00, now(), now())
    """), {"id": inv_id, "cust": cust_id, "uid": user_id, "num": inv_num})
    db.commit()

    # Attempt updating grand_total
    with pytest.raises(Exception) as exc_info:
        db.execute(text("UPDATE invoices SET grand_total = 9999.00 WHERE id = :id"), {"id": inv_id})
        db.commit()
    db.rollback()
    assert "immutable" in str(exc_info.value).lower()

    # Attempt updating taxable_amount
    with pytest.raises(Exception) as exc_info:
        db.execute(text("UPDATE invoices SET taxable_amount = 9999.00 WHERE id = :id"), {"id": inv_id})
        db.commit()
    db.rollback()
    assert "immutable" in str(exc_info.value).lower()

    # Allowed status transition POSTED -> CANCELLED_BY_CN
    db.execute(text("UPDATE invoices SET status = 'CANCELLED_BY_CN' WHERE id = :id"), {"id": inv_id})
    db.commit()
    current_status = db.execute(text("SELECT status FROM invoices WHERE id = :id"), {"id": inv_id}).scalar()
    assert current_status == "CANCELLED_BY_CN"

    # Reverting CANCELLED_BY_CN back to POSTED must fail
    with pytest.raises(Exception) as exc_info:
        db.execute(text("UPDATE invoices SET status = 'POSTED' WHERE id = :id"), {"id": inv_id})
        db.commit()
    db.rollback()
    assert "invalid invoice status transition" in str(exc_info.value).lower() or "transition" in str(exc_info.value).lower()


# ══════════════════════════════════════════════════════════════════════════════
# 4. INVOICE_LINES & FIFO_LAYER_CONSUMPTIONS IMMUTABILITY TRIGGERS
# ══════════════════════════════════════════════════════════════════════════════
def test_invoice_lines_immutable_trigger(db):
    """UPDATE and DELETE on invoice_lines must be blocked by trigger."""
    user_id = _create_test_user(db)
    cust_id = _create_test_customer(db)
    item_id = _create_test_item(db)

    inv_id = uuid.uuid4()
    db.execute(text("""
        INSERT INTO invoices (id, customer_id, created_by, invoice_number, invoice_date,
            status, taxable_amount, cgst_amount, sgst_amount, igst_amount,
            grand_total, created_at, updated_at)
        VALUES (:id, :cust, :uid, :num, now()::date, 'POSTED',
            100.00, 2.50, 2.50, 0.00, 105.00, now(), now())
    """), {"id": inv_id, "cust": cust_id, "uid": user_id, "num": f"INV-L-{uuid.uuid4().hex[:6].upper()}"})

    line_id = uuid.uuid4()
    db.execute(text("""
        INSERT INTO invoice_lines (id, invoice_id, item_id, qty, unit_price,
            taxable_amount, gst_rate, cgst_amount, sgst_amount, igst_amount, line_total)
        VALUES (:id, :inv_id, :item_id, 10.0000, 10.00, 100.00, 5.0000, 2.50, 2.50, 0.00, 105.00)
    """), {"id": line_id, "inv_id": inv_id, "item_id": item_id})
    db.commit()

    # UPDATE blocked
    with pytest.raises(Exception) as exc_info:
        db.execute(text("UPDATE invoice_lines SET qty = 20.0000 WHERE id = :id"), {"id": line_id})
        db.commit()
    db.rollback()
    assert "immutable" in str(exc_info.value).lower()

    # DELETE blocked
    with pytest.raises(Exception) as exc_info:
        db.execute(text("DELETE FROM invoice_lines WHERE id = :id"), {"id": line_id})
        db.commit()
    db.rollback()
    assert "immutable" in str(exc_info.value).lower()


def test_fifo_layer_consumptions_immutable_trigger(db):
    """UPDATE and DELETE on fifo_layer_consumptions must be blocked by trigger."""
    item_id = _create_test_item(db)
    layer_id = uuid.uuid4()
    db.execute(text("""
        INSERT INTO fifo_cost_layers (id, item_id, initial_qty_base, remaining_qty_base,
            unit_cost_base, created_at)
        VALUES (:id, :item_id, 100.0000, 100.0000, 25.000000, now())
    """), {"id": layer_id, "item_id": item_id})

    cons_id = uuid.uuid4()
    db.execute(text("""
        INSERT INTO fifo_layer_consumptions (id, fifo_cost_layer_id, ref_type, ref_id,
            qty_consumed_base, unit_cost_base, created_at)
        VALUES (:id, :layer_id, 'PRODUCTION_RUN', gen_random_uuid(), 10.0000, 25.000000, now())
    """), {"id": cons_id, "layer_id": layer_id})
    db.commit()

    # UPDATE blocked
    with pytest.raises(Exception) as exc_info:
        db.execute(text("UPDATE fifo_layer_consumptions SET qty_consumed_base = 50.0000 WHERE id = :id"), {"id": cons_id})
        db.commit()
    db.rollback()
    assert "immutable" in str(exc_info.value).lower()

    # DELETE blocked
    with pytest.raises(Exception) as exc_info:
        db.execute(text("DELETE FROM fifo_layer_consumptions WHERE id = :id"), {"id": cons_id})
        db.commit()
    db.rollback()
    assert "immutable" in str(exc_info.value).lower()


# ══════════════════════════════════════════════════════════════════════════════
# 5. HARDENED CHECK AND UNIQUE CONSTRAINTS
# ══════════════════════════════════════════════════════════════════════════════
def test_fifo_layer_remaining_cannot_exceed_initial(db):
    """ck_fcl_remaining_lte_initial blocks remaining_qty_base > initial_qty_base."""
    item_id = _create_test_item(db)
    with pytest.raises(Exception) as exc_info:
        db.execute(text("""
            INSERT INTO fifo_cost_layers (id, item_id, initial_qty_base, remaining_qty_base,
                unit_cost_base, created_at)
            VALUES (gen_random_uuid(), :item_id, 50.0000, 60.0000, 10.000000, now())
        """), {"item_id": item_id})
        db.commit()
    db.rollback()
    assert "ck_fcl_remaining_lte_initial" in str(exc_info.value) or "check constraint" in str(exc_info.value).lower()


def test_invoice_gst_mutually_exclusive(db):
    """ck_inv_gst_mutually_exclusive blocks mixing CGST/SGST with IGST."""
    user_id = _create_test_user(db)
    cust_id = _create_test_customer(db)
    with pytest.raises(Exception) as exc_info:
        db.execute(text("""
            INSERT INTO invoices (id, customer_id, created_by, invoice_number, invoice_date,
                status, taxable_amount, cgst_amount, sgst_amount, igst_amount,
                grand_total, created_at, updated_at)
            VALUES (gen_random_uuid(), :cust, :uid, :num, now()::date, 'POSTED',
                1000.00, 25.00, 25.00, 50.00, 1100.00, now(), now())
        """), {"cust": cust_id, "uid": user_id, "num": f"INV-MIX-{uuid.uuid4().hex[:6].upper()}"})
        db.commit()
    db.rollback()
    assert "ck_inv_gst_mutually_exclusive" in str(exc_info.value) or "check constraint" in str(exc_info.value).lower()


def test_invoice_lines_gst_mutually_exclusive(db):
    """ck_il_gst_mutually_exclusive blocks mixing CGST/SGST with IGST on lines."""
    user_id = _create_test_user(db)
    cust_id = _create_test_customer(db)
    item_id = _create_test_item(db)
    inv_id = uuid.uuid4()
    db.execute(text("""
        INSERT INTO invoices (id, customer_id, created_by, invoice_number, invoice_date,
            status, taxable_amount, cgst_amount, sgst_amount, igst_amount,
            grand_total, created_at, updated_at)
        VALUES (:id, :cust, :uid, :num, now()::date, 'POSTED',
            100.00, 0.00, 0.00, 5.00, 105.00, now(), now())
    """), {"id": inv_id, "cust": cust_id, "uid": user_id, "num": f"INV-ILM-{uuid.uuid4().hex[:6].upper()}"})

    with pytest.raises(Exception) as exc_info:
        db.execute(text("""
            INSERT INTO invoice_lines (id, invoice_id, item_id, qty, unit_price,
                taxable_amount, gst_rate, cgst_amount, sgst_amount, igst_amount, line_total)
            VALUES (gen_random_uuid(), :inv_id, :item_id, 10.0000, 10.00, 100.00, 5.0000, 2.50, 2.50, 5.00, 110.00)
        """), {"inv_id": inv_id, "item_id": item_id})
        db.commit()
    db.rollback()
    assert "ck_il_gst_mutually_exclusive" in str(exc_info.value) or "check constraint" in str(exc_info.value).lower()


def test_production_run_negative_quantities_blocked(db):
    """ck_pr_good_output_nonneg & damaged_pouches_nonneg block negative counts."""
    user_id = _create_test_user(db)
    variant_id, bom_ver_id = _create_test_variant(db)

    # Negative good_output_packets
    with pytest.raises(Exception) as exc_info:
        db.execute(text("""
            INSERT INTO production_runs (id, bom_version_id, product_variant_id, created_by,
                status, planned_packets, good_output_packets, run_date, created_at, updated_at)
            VALUES (gen_random_uuid(), :bvid, :pvid, :uid, 'PLANNED', 100, -5, now()::date, now(), now())
        """), {"bvid": bom_ver_id, "pvid": variant_id, "uid": user_id})
        db.commit()
    db.rollback()
    assert "ck_pr_good_output_nonneg" in str(exc_info.value) or "check constraint" in str(exc_info.value).lower()

    # Negative damaged_pouches
    with pytest.raises(Exception) as exc_info:
        db.execute(text("""
            INSERT INTO production_runs (id, bom_version_id, product_variant_id, created_by,
                status, planned_packets, damaged_pouches, run_date, created_at, updated_at)
            VALUES (gen_random_uuid(), :bvid, :pvid, :uid, 'PLANNED', 100, -2, now()::date, now(), now())
        """), {"bvid": bom_ver_id, "pvid": variant_id, "uid": user_id})
        db.commit()
    db.rollback()
    assert "ck_pr_damaged_pouches_nonneg" in str(exc_info.value) or "check constraint" in str(exc_info.value).lower()


def test_bom_version_unique_constraint(db):
    """uq_bom_versions_bom_ver blocks duplicate version_number for same bom_id."""
    bom_id = uuid.uuid4()
    db.execute(text("INSERT INTO boms (id, name, is_active, created_at) VALUES (:id, 'UQ BOM', true, now())"), {"id": bom_id})
    db.execute(text("""
        INSERT INTO bom_versions (id, bom_id, version_number, base_yield_weight_g, is_active, created_at)
        VALUES (gen_random_uuid(), :bom_id, 1, 40000.0000, true, now())
    """), {"bom_id": bom_id})
    db.commit()

    with pytest.raises(Exception) as exc_info:
        db.execute(text("""
            INSERT INTO bom_versions (id, bom_id, version_number, base_yield_weight_g, is_active, created_at)
            VALUES (gen_random_uuid(), :bom_id, 1, 50000.0000, true, now())
        """), {"bom_id": bom_id})
        db.commit()
    db.rollback()
    assert "uq_bom_versions_bom_ver" in str(exc_info.value) or "unique constraint" in str(exc_info.value).lower()


def test_bom_lines_unique_constraint(db):
    """uq_bom_lines_ver_item blocks duplicate item in same bom_version."""
    bom_id = uuid.uuid4()
    bvid = uuid.uuid4()
    item_id = _create_test_item(db)
    db.execute(text("INSERT INTO boms (id, name, is_active, created_at) VALUES (:id, 'UQ BOM 2', true, now())"), {"id": bom_id})
    db.execute(text("""
        INSERT INTO bom_versions (id, bom_id, version_number, base_yield_weight_g, is_active, created_at)
        VALUES (:bvid, :bom_id, 1, 40000.0000, true, now())
    """), {"bvid": bvid, "bom_id": bom_id})
    db.execute(text("""
        INSERT INTO bom_lines (id, bom_version_id, item_id, qty_per_batch)
        VALUES (gen_random_uuid(), :bvid, :item_id, 100.0000)
    """), {"bvid": bvid, "item_id": item_id})
    db.commit()

    with pytest.raises(Exception) as exc_info:
        db.execute(text("""
            INSERT INTO bom_lines (id, bom_version_id, item_id, qty_per_batch)
            VALUES (gen_random_uuid(), :bvid, :item_id, 200.0000)
        """), {"bvid": bvid, "item_id": item_id})
        db.commit()
    db.rollback()
    assert "uq_bom_lines_ver_item" in str(exc_info.value) or "unique constraint" in str(exc_info.value).lower()


def test_product_variants_unique_item_and_shelf_life(db):
    """uq_product_variants_item_id blocks duplicate variant for item, and ck_pv_shelf_life_pos blocks <= 0."""
    item_id = _create_test_item(db)

    # Shelf life <= 0 check
    with pytest.raises(Exception) as exc_info:
        db.execute(text("""
            INSERT INTO product_variants (id, item_id, pack_weight_g, packets_per_carton,
                selling_price, shelf_life_days, is_active, created_at)
            VALUES (gen_random_uuid(), :item_id, 200.0000, 20.0000, 50.00, 0, true, now())
        """), {"item_id": item_id})
        db.commit()
    db.rollback()
    assert "ck_pv_shelf_life_pos" in str(exc_info.value) or "check constraint" in str(exc_info.value).lower()

    # Valid insert
    db.execute(text("""
        INSERT INTO product_variants (id, item_id, pack_weight_g, packets_per_carton,
            selling_price, shelf_life_days, is_active, created_at)
        VALUES (gen_random_uuid(), :item_id, 200.0000, 20.0000, 50.00, 90, true, now())
    """), {"item_id": item_id})
    db.commit()

    # Duplicate item_id unique constraint
    with pytest.raises(Exception) as exc_info:
        db.execute(text("""
            INSERT INTO product_variants (id, item_id, pack_weight_g, packets_per_carton,
                selling_price, shelf_life_days, is_active, created_at)
            VALUES (gen_random_uuid(), :item_id, 500.0000, 10.0000, 120.00, 90, true, now())
        """), {"item_id": item_id})
        db.commit()
    db.rollback()
    assert "uq_product_variants_item_id" in str(exc_info.value) or "unique constraint" in str(exc_info.value).lower()


# ══════════════════════════════════════════════════════════════════════════════
# 6. CONCURRENCY: ROW-LEVEL SELECT FOR UPDATE vs SELECT FOR UPDATE NOWAIT
# ══════════════════════════════════════════════════════════════════════════════
def test_row_level_locking_select_for_update_nowait(engine):
    """
    Two independent connections:
    Conn 1 holds SELECT FOR UPDATE lock on a row.
    Conn 2 issues SELECT FOR UPDATE NOWAIT on the same row -> raises OperationalError (55P03).
    """
    item_id = uuid.uuid4()
    sku = f"LOCK-SKU-{uuid.uuid4().hex[:8].upper()}"

    # Setup row on a dedicated connection and commit it
    with engine.connect() as setup_conn:
        setup_conn.execute(text("""
            INSERT INTO items (id, sku, name, item_type, base_unit, display_unit,
                conversion_factor, gst_rate, is_active, created_at, updated_at)
            VALUES (:id, :sku, 'Lock Test Item', 'RAW_MATERIAL', 'g', 'kg',
                1000.0000, 5.0000, true, now(), now())
        """), {"id": item_id, "sku": sku})
        setup_conn.commit()

    conn1 = engine.connect()
    conn2 = engine.connect()
    tx1 = None
    tx2 = None
    try:
        tx1 = conn1.begin()
        # Conn 1 acquires exclusive row lock
        row = conn1.execute(
            text("SELECT id FROM items WHERE id = :id FOR UPDATE"),
            {"id": item_id}
        ).fetchone()
        assert row is not None, "Failed to select row for update"

        tx2 = conn2.begin()
        # Conn 2 tries to acquire exclusive lock without waiting
        with pytest.raises((OperationalError, DBAPIError)) as exc_info:
            conn2.execute(
                text("SELECT id FROM items WHERE id = :id FOR UPDATE NOWAIT"),
                {"id": item_id}
            )

        err_msg = str(exc_info.value).lower()
        # PostgreSQL error 55P03: lock_not_available (could not obtain lock on row in relation...)
        assert "55p03" in err_msg or "could not obtain lock" in err_msg or "lock" in err_msg

    finally:
        if tx2 is not None:
            tx2.rollback()
        conn2.close()

        if tx1 is not None:
            tx1.rollback()
        conn1.close()

        # Clean up temporary row
        with engine.connect() as cleanup_conn:
            cleanup_conn.execute(text("DELETE FROM items WHERE id = :id"), {"id": item_id})
            cleanup_conn.commit()


# ══════════════════════════════════════════════════════════════════════════════
# HELPER FUNCTIONS
# ══════════════════════════════════════════════════════════════════════════════
def _create_test_user(db) -> uuid.UUID:
    uid = uuid.uuid4()
    db.execute(text("""
        INSERT INTO users (id, username, email, hashed_password, full_name, role,
            is_active, created_at, updated_at)
        VALUES (:id, :username, :email, 'hashed', 'Test User', 'ADMIN',
            true, now(), now())
        ON CONFLICT (username) DO NOTHING
    """), {"id": uid, "username": f"adv_{uid.hex[:8]}", "email": f"adv_{uid.hex[:8]}@ff.com"})
    db.commit()
    return uid


def _create_test_item(db) -> uuid.UUID:
    iid = uuid.uuid4()
    sku = f"SKU-{uuid.uuid4().hex[:8].upper()}"
    db.execute(text("""
        INSERT INTO items (id, sku, name, item_type, base_unit, display_unit,
            conversion_factor, gst_rate, is_active, created_at, updated_at)
        VALUES (:id, :sku, 'Test Item', 'RAW_MATERIAL', 'g', 'kg',
            1000.0000, 5.0000, true, now(), now())
    """), {"id": iid, "sku": sku})
    db.commit()
    return iid


def _create_test_customer(db, state_code="TN") -> uuid.UUID:
    cid = uuid.uuid4()
    db.execute(text("""
        INSERT INTO customers (id, name, customer_type, state_code, credit_limit,
            is_active, created_at, updated_at)
        VALUES (:id, 'Adv Customer', 'RETAILER', :sc, 10000.00,
            true, now(), now())
    """), {"id": cid, "sc": state_code})
    db.commit()
    return cid


def _create_test_variant(db):
    iid = _create_test_item(db)
    bom_id = uuid.uuid4()
    bvid = uuid.uuid4()
    pvid = uuid.uuid4()
    db.execute(text("INSERT INTO boms (id, name, is_active, created_at) VALUES (:id, 'Var BOM', true, now())"), {"id": bom_id})
    db.execute(text("""
        INSERT INTO bom_versions (id, bom_id, version_number, base_yield_weight_g, is_active, created_at)
        VALUES (:bvid, :bom_id, 1, 40000.0000, true, now())
    """), {"bvid": bvid, "bom_id": bom_id})
    db.execute(text("""
        INSERT INTO product_variants (id, item_id, bom_id, pack_weight_g, packets_per_carton,
            selling_price, shelf_life_days, is_active, created_at)
        VALUES (:pvid, :item_id, :bom_id, 200.0000, 20.0000, 45.00, 90, true, now())
    """), {"pvid": pvid, "item_id": iid, "bom_id": bom_id})
    db.commit()
    return pvid, bvid
