"""
Phase 2 Test Suite — Verifies all 29 tables, constraints, indexes,
and PostgreSQL PL/pgSQL immutability triggers against Supabase PostgreSQL 16.

Run:
    cd backend
    pytest tests/test_phase2_models.py -v
"""
import os
import uuid
from datetime import date, datetime, timezone
from decimal import Decimal

import pytest
from sqlalchemy import create_engine, inspect, text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import sessionmaker, Session

# ── Database setup ─────────────────────────────────────────────────────────────
def _load_db_url() -> str:
    """Load DATABASE_URL from env var or backend/.env file."""
    url = os.environ.get("DATABASE_URL")
    if url:
        return url
    env_path = os.path.join(os.path.dirname(__file__), "..", ".env")
    with open(env_path) as f:
        for line in f:
            if line.startswith("DATABASE_URL"):
                return line.split("=", 1)[1].strip()
    raise RuntimeError("DATABASE_URL not found in environment or .env file")


DATABASE_URL = _load_db_url()
pytestmark = pytest.mark.skipif(
    not DATABASE_URL.startswith("postgresql"),
    reason="PostgreSQL 16 is required for schema and trigger validation; set TEST_DATABASE_URL to run these tests.",
)
# Supabase Session Pooler uses public schema; pass schema= explicitly to inspector
DB_SCHEMA = "public"


@pytest.fixture(scope="session")
def engine():
    eng = create_engine(DATABASE_URL, pool_pre_ping=True, pool_size=2, max_overflow=2)
    yield eng
    eng.dispose()


@pytest.fixture(scope="function")
def db(engine):
    """
    Per-test database session using an outer transaction with
    join_transaction_mode="create_savepoint". When existing tests call
    db.commit(), it commits the savepoint, and outer_tx.rollback() in teardown
    guarantees ZERO junk rows persist to Supabase.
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
# 1. SCHEMA — All 29 tables must exist
# ══════════════════════════════════════════════════════════════════════════════
EXPECTED_TABLES = [
    "users", "suppliers", "customers", "items", "product_variants",
    "boms", "bom_versions", "bom_lines", "packaging_bom_lines",
    "production_runs", "production_consumptions", "production_variances",
    "purchases", "purchase_lines",
    "stock_ledger", "fifo_cost_layers", "fifo_layer_consumptions", "stock_adjustments",
    "sales_orders", "sales_order_lines", "invoices", "invoice_lines",
    "credit_notes", "payments", "dispatches", "dispatch_lines",
    "batch_dispatch_allocations",
    "audit_logs", "idempotency_keys",
]


@pytest.mark.parametrize("table_name", EXPECTED_TABLES)
def test_table_exists(engine, table_name):
    """Every required table must be present in the PostgreSQL schema."""
    insp = inspect(engine)
    assert table_name in insp.get_table_names(schema=DB_SCHEMA), \
        f"Table '{table_name}' is missing from the database!"


# ══════════════════════════════════════════════════════════════════════════════
# 2. COLUMN PRECISION — NUMERIC types must match spec
# ══════════════════════════════════════════════════════════════════════════════
def get_col(engine, table, column):
    insp = inspect(engine)
    cols = {c["name"]: c for c in insp.get_columns(table, schema=DB_SCHEMA)}
    return cols.get(column)


@pytest.mark.parametrize("table,column,precision,scale", [
    # Quantities: NUMERIC(14,4)
    ("items", "conversion_factor", 14, 4),
    ("product_variants", "pack_weight_g", 14, 4),
    ("product_variants", "packets_per_carton", 14, 4),
    ("bom_versions", "base_yield_weight_g", 14, 4),
    ("bom_lines", "qty_per_batch", 14, 4),
    ("production_runs", "scaling_factor", 14, 4),
    ("stock_ledger", "qty_delta_base", 14, 4),
    ("fifo_cost_layers", "initial_qty_base", 14, 4),
    ("fifo_cost_layers", "remaining_qty_base", 14, 4),
    # Currency: NUMERIC(14,2)
    ("customers", "credit_limit", 14, 2),
    ("production_runs", "labour_cost", 14, 2),
    ("production_runs", "overhead_cost", 14, 2),
    ("production_runs", "total_batch_cost", 14, 2),
    ("production_runs", "cost_per_packet", 14, 2),
    ("invoices", "taxable_amount", 14, 2),
    ("invoices", "cgst_amount", 14, 2),
    ("invoices", "sgst_amount", 14, 2),
    ("invoices", "igst_amount", 14, 2),
    ("invoices", "grand_total", 14, 2),
    # FIFO unit cost: NUMERIC(18,6)
    ("stock_ledger", "unit_cost_base", 18, 6),
    ("fifo_cost_layers", "unit_cost_base", 18, 6),
    ("production_runs", "unit_cost_base", 18, 6),
    ("fifo_layer_consumptions", "unit_cost_base", 18, 6),
    ("batch_dispatch_allocations", "unit_cost_base", 18, 6),
    # Percentages/GST: NUMERIC(9,4)
    ("items", "gst_rate", 9, 4),
    ("bom_versions", "variance_threshold_pct", 9, 4),
    ("production_variances", "variance_pct", 9, 4),
    ("invoice_lines", "gst_rate", 9, 4),
])
def test_numeric_precision(engine, table, column, precision, scale):
    """NUMERIC columns must have exactly the specified precision and scale."""
    col = get_col(engine, table, column)
    assert col is not None, f"Column {table}.{column} not found"
    t = col["type"]
    assert t.precision == precision and t.scale == scale, (
        f"{table}.{column}: expected NUMERIC({precision},{scale}), "
        f"got NUMERIC({t.precision},{t.scale})"
    )


def test_items_has_no_current_stock_column(engine):
    """items table must NOT have a current_stock column (ledger-only design)."""
    col = get_col(engine, "items", "current_stock")
    assert col is None, "items.current_stock column must NOT exist — balance is ledger-derived!"


# ══════════════════════════════════════════════════════════════════════════════
# 3. INDEXES — FIFO and FEFO composite indexes
# ══════════════════════════════════════════════════════════════════════════════
def test_fifo_stock_ledger_index(engine):
    insp = inspect(engine)
    indexes = {ix["name"]: ix for ix in insp.get_indexes("stock_ledger")}
    assert "ix_stock_ledger_fifo" in indexes, "Missing FIFO composite index on stock_ledger"
    cols = indexes["ix_stock_ledger_fifo"]["column_names"]
    assert cols == ["item_id", "created_at", "id"], f"Wrong FIFO index columns: {cols}"


def test_fefo_fifo_cost_layers_index(engine):
    insp = inspect(engine)
    indexes = {ix["name"]: ix for ix in insp.get_indexes("fifo_cost_layers")}
    assert "ix_fifo_layers_fefo" in indexes, "Missing FEFO composite index on fifo_cost_layers"
    cols = indexes["ix_fifo_layers_fefo"]["column_names"]
    assert cols == ["item_id", "expiry_date", "created_at", "id"], \
        f"Wrong FEFO index columns: {cols}"


def test_fifo_cost_layers_fifo_index(engine):
    insp = inspect(engine)
    indexes = {ix["name"]: ix for ix in insp.get_indexes("fifo_cost_layers")}
    assert "ix_fifo_layers_fifo" in indexes, "Missing FIFO composite index on fifo_cost_layers"


# ══════════════════════════════════════════════════════════════════════════════
# 4. CHECK CONSTRAINTS
# ══════════════════════════════════════════════════════════════════════════════
def test_fifo_cost_layer_remaining_qty_nonneg(db):
    """remaining_qty_base >= 0 check constraint must reject negative values."""
    item_id = _create_test_item(db)
    with pytest.raises(Exception) as exc_info:
        db.execute(text("""
            INSERT INTO fifo_cost_layers (id, item_id, initial_qty_base, remaining_qty_base,
                unit_cost_base, created_at)
            VALUES (gen_random_uuid(), :item_id, 100.0000, -1.0000, 1.000000, now())
        """), {"item_id": item_id})
        db.commit()
    db.rollback()
    assert "ck_fcl_remaining_qty_nonneg" in str(exc_info.value) or "violates check" in str(exc_info.value).lower()


def test_items_conversion_factor_must_be_positive(db):
    """items.conversion_factor > 0 check constraint."""
    with pytest.raises(Exception):
        db.execute(text("""
            INSERT INTO items (id, sku, name, item_type, base_unit, display_unit,
                conversion_factor, gst_rate, created_at, updated_at)
            VALUES (gen_random_uuid(), :sku, 'Test Item', 'RAW_MATERIAL', 'g', 'kg',
                0.0000, 5.0000, now(), now())
        """), {"sku": f"TEST-{uuid.uuid4().hex[:6]}"})
        db.commit()
    db.rollback()


def test_stock_ledger_qty_delta_nonzero(db):
    """stock_ledger.qty_delta_base != 0 check constraint."""
    user_id = _create_test_user(db)
    item_id = _create_test_item(db)
    with pytest.raises(Exception):
        db.execute(text("""
            INSERT INTO stock_ledger (id, item_id, qty_delta_base, unit_cost_base,
                txn_type, created_by, created_at)
            VALUES (gen_random_uuid(), :item_id, 0.0000, 1.000000,
                'OPENING_BALANCE', :user_id, now())
        """), {"item_id": item_id, "user_id": user_id})
        db.commit()
    db.rollback()


# ══════════════════════════════════════════════════════════════════════════════
# 5. IMMUTABILITY TRIGGERS
# ══════════════════════════════════════════════════════════════════════════════
def test_stock_ledger_update_blocked(db):
    """BEFORE UPDATE trigger must prevent updating a stock_ledger row."""
    user_id = _create_test_user(db)
    item_id = _create_test_item(db)
    ledger_id = uuid.uuid4()
    db.execute(text("""
        INSERT INTO stock_ledger (id, item_id, qty_delta_base, unit_cost_base,
            txn_type, created_by, created_at)
        VALUES (:id, :item_id, 100.0000, 1.000000, 'OPENING_BALANCE', :user_id, now())
    """), {"id": ledger_id, "item_id": item_id, "user_id": user_id})
    db.commit()

    with pytest.raises(Exception) as exc_info:
        db.execute(text("""
            UPDATE stock_ledger SET qty_delta_base = 999.0000 WHERE id = :id
        """), {"id": ledger_id})
        db.commit()
    db.rollback()
    err = str(exc_info.value).lower()
    assert "immutable" in err or "forbidden" in err or "trigger" in err or "stock_ledger" in err


def test_stock_ledger_delete_blocked(db):
    """BEFORE DELETE trigger must prevent deleting a stock_ledger row."""
    user_id = _create_test_user(db)
    item_id = _create_test_item(db)
    ledger_id = uuid.uuid4()
    db.execute(text("""
        INSERT INTO stock_ledger (id, item_id, qty_delta_base, unit_cost_base,
            txn_type, created_by, created_at)
        VALUES (:id, :item_id, 50.0000, 2.000000, 'PURCHASE_RECEIPT', :user_id, now())
    """), {"id": ledger_id, "item_id": item_id, "user_id": user_id})
    db.commit()

    with pytest.raises(Exception) as exc_info:
        db.execute(text("DELETE FROM stock_ledger WHERE id = :id"), {"id": ledger_id})
        db.commit()
    db.rollback()
    err = str(exc_info.value).lower()
    assert "immutable" in err or "forbidden" in err or "trigger" in err or "stock_ledger" in err


def test_audit_log_update_blocked(db):
    """BEFORE UPDATE trigger must prevent updating an audit_log row."""
    user_id = _create_test_user(db)
    log_id = uuid.uuid4()
    db.execute(text("""
        INSERT INTO audit_logs (id, user_id, role, action, entity_type, entity_id, created_at)
        VALUES (:id, :user_id, 'ADMIN', 'CREATE', 'items', 'test-entity', now())
    """), {"id": log_id, "user_id": user_id})
    db.commit()

    with pytest.raises(Exception) as exc_info:
        db.execute(text("""
            UPDATE audit_logs SET action = 'TAMPERED' WHERE id = :id
        """), {"id": log_id})
        db.commit()
    db.rollback()
    err = str(exc_info.value).lower()
    assert "immutable" in err or "forbidden" in err or "trigger" in err or "audit_log" in err


def test_audit_log_delete_blocked(db):
    """BEFORE DELETE trigger must prevent deleting an audit_log row."""
    user_id = _create_test_user(db)
    log_id = uuid.uuid4()
    db.execute(text("""
        INSERT INTO audit_logs (id, user_id, role, action, entity_type, entity_id, created_at)
        VALUES (:id, :user_id, 'OWNER', 'DELETE', 'users', 'test-entity', now())
    """), {"id": log_id, "user_id": user_id})
    db.commit()

    with pytest.raises(Exception) as exc_info:
        db.execute(text("DELETE FROM audit_logs WHERE id = :id"), {"id": log_id})
        db.commit()
    db.rollback()
    err = str(exc_info.value).lower()
    assert "immutable" in err or "forbidden" in err or "trigger" in err or "audit_log" in err


def test_invoice_delete_blocked(db):
    """BEFORE DELETE trigger must prevent deleting an invoice."""
    user_id = _create_test_user(db)
    customer_id = _create_test_customer(db)
    invoice_id = uuid.uuid4()
    inv_number = f"INV-{uuid.uuid4().hex[:8].upper()}"
    db.execute(text("""
        INSERT INTO invoices (id, customer_id, created_by, invoice_number, invoice_date,
            status, taxable_amount, cgst_amount, sgst_amount, igst_amount,
            grand_total, created_at, updated_at)
        VALUES (:id, :cust_id, :user_id, :inv_no, now()::date,
            'POSTED', 1000.00, 25.00, 25.00, 0.00, 1050.00, now(), now())
    """), {"id": invoice_id, "cust_id": customer_id, "user_id": user_id, "inv_no": inv_number})
    db.commit()

    with pytest.raises(Exception) as exc_info:
        db.execute(text("DELETE FROM invoices WHERE id = :id"), {"id": invoice_id})
        db.commit()
    db.rollback()
    err = str(exc_info.value).lower()
    assert "credit note" in err or "deleted" in err or "trigger" in err or "invoice" in err


def test_invoice_update_allowed(db):
    """Invoices CAN be updated (e.g., status change via Credit Note) — only DELETE is blocked."""
    user_id = _create_test_user(db)
    customer_id = _create_test_customer(db)
    invoice_id = uuid.uuid4()
    inv_number = f"INV-{uuid.uuid4().hex[:8].upper()}"
    db.execute(text("""
        INSERT INTO invoices (id, customer_id, created_by, invoice_number, invoice_date,
            status, taxable_amount, cgst_amount, sgst_amount, igst_amount,
            grand_total, created_at, updated_at)
        VALUES (:id, :cust_id, :user_id, :inv_no, now()::date,
            'POSTED', 500.00, 12.50, 12.50, 0.00, 525.00, now(), now())
    """), {"id": invoice_id, "cust_id": customer_id, "user_id": user_id, "inv_no": inv_number})
    db.commit()

    # This UPDATE must succeed (not blocked)
    db.execute(text("""
        UPDATE invoices SET status = 'CANCELLED_BY_CN' WHERE id = :id
    """), {"id": invoice_id})
    db.commit()

    result = db.execute(text("SELECT status FROM invoices WHERE id = :id"), {"id": invoice_id}).scalar()
    assert result == "CANCELLED_BY_CN"


# ══════════════════════════════════════════════════════════════════════════════
# 6. BUSINESS LOGIC ASSERTIONS
# ══════════════════════════════════════════════════════════════════════════════
def test_stock_balance_is_sum_of_ledger(db):
    """Stock balance must be derived from SUM(qty_delta_base), not a column."""
    user_id = _create_test_user(db)
    item_id = _create_test_item(db)

    # Insert opening + purchase + dispatch
    db.execute(text("""
        INSERT INTO stock_ledger (id, item_id, qty_delta_base, unit_cost_base,
            txn_type, created_by, created_at)
        VALUES
            (gen_random_uuid(), :item_id, 1000.0000, 10.000000, 'OPENING_BALANCE', :uid, now()),
            (gen_random_uuid(), :item_id, 500.0000, 11.000000, 'PURCHASE_RECEIPT', :uid, now()),
            (gen_random_uuid(), :item_id, -200.0000, 10.000000, 'SALE_DISPATCH', :uid, now())
    """), {"item_id": item_id, "uid": user_id})
    db.commit()

    balance = db.execute(text("""
        SELECT SUM(qty_delta_base) FROM stock_ledger WHERE item_id = :item_id
    """), {"item_id": item_id}).scalar()

    assert balance == Decimal("1300.0000"), f"Expected 1300.0000 got {balance}"


def test_shortage_warning_status_accepted(db):
    """Sales orders must accept SHORTAGE_WARNING status with a non-zero shortage_qty."""
    user_id = _create_test_user(db)
    customer_id = _create_test_customer(db)
    order_id = uuid.uuid4()
    db.execute(text("""
        INSERT INTO sales_orders (id, customer_id, created_by, order_date, status,
            shortage_qty, created_at, updated_at)
        VALUES (:id, :cust_id, :user_id, now()::date, 'SHORTAGE_WARNING',
            75.0000, now(), now())
    """), {"id": order_id, "cust_id": customer_id, "user_id": user_id})
    db.commit()

    row = db.execute(text("""
        SELECT status, shortage_qty FROM sales_orders WHERE id = :id
    """), {"id": order_id}).fetchone()
    assert row[0] == "SHORTAGE_WARNING"
    assert Decimal(str(row[1])) == Decimal("75.0000")


def test_gst_split_intrastate(db):
    """For TN→TN: cgst_amount == sgst_amount and igst_amount == 0."""
    user_id = _create_test_user(db)
    # TN customer
    customer_id = _create_test_customer(db, state_code="TN")
    invoice_id = uuid.uuid4()
    db.execute(text("""
        INSERT INTO invoices (id, customer_id, created_by, invoice_number, invoice_date,
            status, taxable_amount, cgst_amount, sgst_amount, igst_amount,
            grand_total, created_at, updated_at)
        VALUES (:id, :cust, :uid, :no, now()::date, 'POSTED',
            1000.00, 25.00, 25.00, 0.00, 1050.00, now(), now())
    """), {"id": invoice_id, "cust": customer_id, "uid": user_id,
           "no": f"INV-TN-{uuid.uuid4().hex[:6].upper()}"})
    db.commit()

    row = db.execute(text("""
        SELECT cgst_amount, sgst_amount, igst_amount FROM invoices WHERE id = :id
    """), {"id": invoice_id}).fetchone()
    assert Decimal(str(row[0])) == Decimal(str(row[1])), "CGST must equal SGST for intra-state"
    assert Decimal(str(row[2])) == Decimal("0.00"), "IGST must be 0 for intra-state"


def test_gst_split_interstate(db):
    """For TN→KA: cgst_amount == 0, sgst_amount == 0, igst_amount > 0."""
    user_id = _create_test_user(db)
    customer_id = _create_test_customer(db, state_code="KA")
    invoice_id = uuid.uuid4()
    db.execute(text("""
        INSERT INTO invoices (id, customer_id, created_by, invoice_number, invoice_date,
            status, taxable_amount, cgst_amount, sgst_amount, igst_amount,
            grand_total, created_at, updated_at)
        VALUES (:id, :cust, :uid, :no, now()::date, 'POSTED',
            1000.00, 0.00, 0.00, 50.00, 1050.00, now(), now())
    """), {"id": invoice_id, "cust": customer_id, "uid": user_id,
           "no": f"INV-KA-{uuid.uuid4().hex[:6].upper()}"})
    db.commit()

    row = db.execute(text("""
        SELECT cgst_amount, sgst_amount, igst_amount FROM invoices WHERE id = :id
    """), {"id": invoice_id}).fetchone()
    assert Decimal(str(row[0])) == Decimal("0.00"), "CGST must be 0 for inter-state"
    assert Decimal(str(row[1])) == Decimal("0.00"), "SGST must be 0 for inter-state"
    assert Decimal(str(row[2])) > Decimal("0.00"), "IGST must be > 0 for inter-state"


def test_bom_version_weight_scaling(db):
    """BOM version stores base_yield_weight_g = 40000.0000 for Murukku batch."""
    bom_id = uuid.uuid4()
    bom_version_id = uuid.uuid4()
    db.execute(text("""
        INSERT INTO boms (id, name, is_active, created_at)
        VALUES (:id, 'Murukku Base BOM', true, now())
    """), {"id": bom_id})
    db.execute(text("""
        INSERT INTO bom_versions (id, bom_id, version_number, base_yield_weight_g,
            variance_threshold_pct, is_active, created_at)
        VALUES (:id, :bom_id, 1, 40000.0000, 3.0000, true, now())
    """), {"id": bom_version_id, "bom_id": bom_id})
    db.commit()

    yield_weight = db.execute(text("""
        SELECT base_yield_weight_g FROM bom_versions WHERE id = :id
    """), {"id": bom_version_id}).scalar()
    assert Decimal(str(yield_weight)) == Decimal("40000.0000")


def test_fifo_cost_layer_6decimal_unit_cost(db):
    """FIFO unit cost must be stored with 6 decimal places (NUMERIC(18,6))."""
    item_id = _create_test_item(db)
    layer_id = uuid.uuid4()
    # unit_cost_base = 30.904255 (as in Section 5 benchmark)
    db.execute(text("""
        INSERT INTO fifo_cost_layers (id, item_id, initial_qty_base, remaining_qty_base,
            unit_cost_base, created_at)
        VALUES (:id, :item_id, 188.0000, 188.0000, 30.904255, now())
    """), {"id": layer_id, "item_id": item_id})
    db.commit()

    cost = db.execute(text("""
        SELECT unit_cost_base FROM fifo_cost_layers WHERE id = :id
    """), {"id": layer_id}).scalar()
    assert Decimal(str(cost)) == Decimal("30.904255"), \
        f"Expected 30.904255 (6dp FIFO cost), got {cost}"


def test_multi_batch_dispatch_allocation(db):
    """batch_dispatch_allocations supports multi-batch FEFO splits per dispatch line."""
    user_id = _create_test_user(db)
    customer_id = _create_test_customer(db)
    item_id = _create_test_item(db)

    # Create invoice → invoice_line → dispatch → dispatch_line → 2x batch_dispatch_allocations
    invoice_id = uuid.uuid4()
    inv_no = f"INV-{uuid.uuid4().hex[:6].upper()}"
    db.execute(text("""
        INSERT INTO invoices (id, customer_id, created_by, invoice_number, invoice_date,
            status, taxable_amount, cgst_amount, sgst_amount, igst_amount,
            grand_total, created_at, updated_at)
        VALUES (:id, :cust, :uid, :no, now()::date, 'POSTED',
            4500.00, 112.50, 112.50, 0.00, 4725.00, now(), now())
    """), {"id": invoice_id, "cust": customer_id, "uid": user_id, "no": inv_no})

    inv_line_id = uuid.uuid4()
    db.execute(text("""
        INSERT INTO invoice_lines (id, invoice_id, item_id, qty, unit_price,
            taxable_amount, gst_rate, cgst_amount, sgst_amount, igst_amount,
            line_total)
        VALUES (:id, :inv_id, :item_id, 150.0000, 30.00,
            4500.00, 5.0000, 112.50, 112.50, 0.00, 4725.00)
    """), {"id": inv_line_id, "inv_id": invoice_id, "item_id": item_id})

    dispatch_id = uuid.uuid4()
    db.execute(text("""
        INSERT INTO dispatches (id, invoice_id, created_by, dispatch_date, created_at)
        VALUES (:id, :inv_id, :uid, now()::date, now())
    """), {"id": dispatch_id, "inv_id": invoice_id, "uid": user_id})

    dl_id = uuid.uuid4()
    db.execute(text("""
        INSERT INTO dispatch_lines (id, dispatch_id, invoice_line_id, item_id, qty_dispatched_base)
        VALUES (:id, :disp_id, :il_id, :item_id, 150.0000)
    """), {"id": dl_id, "disp_id": dispatch_id, "il_id": inv_line_id, "item_id": item_id})

    # Two FIFO layers: Opening stock (50 pkts) + Run 1 (100 pkts)
    layer1_id = uuid.uuid4()
    layer2_id = uuid.uuid4()
    db.execute(text("""
        INSERT INTO fifo_cost_layers (id, item_id, initial_qty_base, remaining_qty_base,
            unit_cost_base, batch_code, created_at)
        VALUES
            (:l1, :item_id, 50.0000, 50.0000, 28.000000, 'OPENING', now()),
            (:l2, :item_id, 100.0000, 100.0000, 30.904255, 'RUN-001', now())
    """), {"l1": layer1_id, "l2": layer2_id, "item_id": item_id})

    db.execute(text("""
        INSERT INTO batch_dispatch_allocations (id, dispatch_line_id, fifo_cost_layer_id,
            batch_code, qty_allocated_base, unit_cost_base, created_at)
        VALUES
            (gen_random_uuid(), :dl_id, :l1, 'OPENING', 50.0000, 28.000000, now()),
            (gen_random_uuid(), :dl_id, :l2, 'RUN-001', 100.0000, 30.904255, now())
    """), {"dl_id": dl_id, "l1": layer1_id, "l2": layer2_id})
    db.commit()

    count = db.execute(text("""
        SELECT COUNT(*) FROM batch_dispatch_allocations WHERE dispatch_line_id = :dl_id
    """), {"dl_id": dl_id}).scalar()
    assert count == 2, f"Expected 2 batch allocations for multi-batch dispatch, got {count}"

    total_allocated = db.execute(text("""
        SELECT SUM(qty_allocated_base) FROM batch_dispatch_allocations WHERE dispatch_line_id = :dl_id
    """), {"dl_id": dl_id}).scalar()
    assert Decimal(str(total_allocated)) == Decimal("150.0000"), \
        f"Total allocated should be 150 pkts, got {total_allocated}"


# ══════════════════════════════════════════════════════════════════════════════
# 7. HELPER FUNCTIONS
# ══════════════════════════════════════════════════════════════════════════════
def _create_test_user(db) -> uuid.UUID:
    uid = uuid.uuid4()
    db.execute(text("""
        INSERT INTO users (id, username, email, hashed_password, full_name, role,
            is_active, created_at, updated_at)
        VALUES (:id, :username, :email, 'hashed', 'Test User', 'ADMIN',
            true, now(), now())
        ON CONFLICT (username) DO NOTHING
    """), {"id": uid, "username": f"test_{uid.hex[:8]}", "email": f"test_{uid.hex[:8]}@ff.com"})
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
        VALUES (:id, 'Test Customer', 'RETAILER', :sc, 10000.00,
            true, now(), now())
    """), {"id": cid, "sc": state_code})
    db.commit()
    return cid
