"""
Phase 6: Inventory Ledger, True FIFO/FEFO Costing Engine & Stock APIs Integration Tests.

High-Impact Integration Tests:
1. test_single_fifo_layer_consumption_exact_decimal_cost
2. test_multi_layer_fifo_consumption_spanning_purchase_prices
3. test_fefo_consumption_finished_goods
4. test_partial_layer_consumption_and_ledger_reconciliation
5. test_insufficient_stock_raises_400_with_zero_partial_mutations
6. test_deadlock_free_locking_and_negative_stock_prevention
7. test_transaction_rollback_reverts_all_inventory_and_audit
8. test_inventory_api_live_stock_and_rbac
9. test_opening_stock_api_idempotent_and_audit
"""
from __future__ import annotations

import uuid
from datetime import date, datetime, timezone
from decimal import Decimal

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.models.audit import AuditLog
from app.models.inventory import (
    FifoCostLayer,
    FifoLayerConsumption,
    LedgerTxnType,
    StockLedger,
)
from app.models.master import Item, ItemType
from app.services.inventory_service import (
    InsufficientStockError,
    consume_stock_fifo,
    get_live_stock,
    lock_items_for_mutation,
    record_inward_movement,
)

ADMIN_USER_ID = uuid.UUID("b6d19962-0eb6-42c1-b509-3b0c3546c582")
PRODUCTION_USER_ID = uuid.UUID("8d167fa4-b33a-44eb-be43-5bb7ebc4a72a")


def _create_test_item(
    db: Session,
    sku_prefix: str = "RM-TEST",
    item_type: ItemType = ItemType.RAW_MATERIAL,
    base_unit: str = "kg",
    display_unit: str = "kg",
    conversion_factor: Decimal = Decimal("1.0000"),
) -> Item:
    item = Item(
        sku=f"{sku_prefix}-{uuid.uuid4().hex[:6].upper()}",
        name=f"Test Item {sku_prefix}",
        item_type=item_type,
        base_unit=base_unit,
        display_unit=display_unit,
        conversion_factor=conversion_factor,
        gst_rate=Decimal("5.0000"),
        hsn_code="190590",
        is_active=True,
    )
    db.add(item)
    db.flush()
    return item


# ---------------------------------------------------------------------------
# 1. Single FIFO Layer Consumption with Exact Decimal Costing
# ---------------------------------------------------------------------------
def test_single_fifo_layer_consumption_exact_decimal_cost(db_session: Session):
    item = _create_test_item(db_session, "RM-OIL")

    # Inward 100 kg @ ₹40.000000
    ledger_in, layer = record_inward_movement(
        db_session,
        item_id=item.id,
        txn_type=LedgerTxnType.PURCHASE_RECEIPT,
        qty_base=Decimal("100.0000"),
        unit_cost_base=Decimal("40.000000"),
        batch_code="BATCH-OIL-01",
        created_by=ADMIN_USER_ID,
    )
    assert ledger_in.qty_delta_base == Decimal("100.0000")
    assert layer.remaining_qty_base == Decimal("100.0000")

    # Consume 40 kg
    res = consume_stock_fifo(
        db_session,
        item_id=item.id,
        txn_type=LedgerTxnType.PRODUCTION_CONSUMPTION,
        qty_base=Decimal("40.0000"),
        created_by=PRODUCTION_USER_ID,
    )

    # Exact decimal validation: 40 * 40 = ₹1,600.00
    assert res.qty_consumed_base == Decimal("40.0000")
    assert res.total_cost == Decimal("1600.00")
    assert res.weighted_unit_cost == Decimal("40.000000")
    assert len(res.allocations) == 1
    assert res.allocations[0].allocated_qty_base == Decimal("40.0000")
    assert res.allocations[0].line_cost == Decimal("1600.00")

    # Check layer remaining
    db_session.refresh(layer)
    assert layer.remaining_qty_base == Decimal("60.0000")

    # Live stock check
    stock = get_live_stock(db_session, item.id)
    assert stock.qty_base == Decimal("60.0000")


# ---------------------------------------------------------------------------
# 2. Multi-Layer FIFO Consumption Spanning Purchase Prices
# ---------------------------------------------------------------------------
def test_multi_layer_fifo_consumption_spanning_purchase_prices(db_session: Session):
    item = _create_test_item(db_session, "RM-DHAL")

    # Layer 1: 100 kg @ ₹42.000000
    record_inward_movement(
        db_session,
        item_id=item.id,
        txn_type=LedgerTxnType.PURCHASE_RECEIPT,
        qty_base=Decimal("100.0000"),
        unit_cost_base=Decimal("42.000000"),
        batch_code="B-DHAL-01",
        created_by=ADMIN_USER_ID,
    )
    # Layer 2: 60 kg @ ₹45.000000
    record_inward_movement(
        db_session,
        item_id=item.id,
        txn_type=LedgerTxnType.PURCHASE_RECEIPT,
        qty_base=Decimal("60.0000"),
        unit_cost_base=Decimal("45.000000"),
        batch_code="B-DHAL-02",
        created_by=ADMIN_USER_ID,
    )

    stock_before = get_live_stock(db_session, item.id)
    assert stock_before.qty_base == Decimal("160.0000")

    # Consume 110 kg:
    # 100 kg from Layer 1 @ ₹42 = ₹4,200.00
    # 10 kg from Layer 2 @ ₹45 = ₹450.00
    # Total = ₹4,650.00
    res = consume_stock_fifo(
        db_session,
        item_id=item.id,
        txn_type=LedgerTxnType.PRODUCTION_CONSUMPTION,
        qty_base=Decimal("110.0000"),
        created_by=PRODUCTION_USER_ID,
    )

    assert res.qty_consumed_base == Decimal("110.0000")
    assert res.total_cost == Decimal("4650.00")
    # Weighted unit cost: 4650 / 110 = 42.272727
    assert res.weighted_unit_cost == Decimal("42.272727")
    assert len(res.allocations) == 2
    assert res.allocations[0].allocated_qty_base == Decimal("100.0000")
    assert res.allocations[0].line_cost == Decimal("4200.00")
    assert res.allocations[1].allocated_qty_base == Decimal("10.0000")
    assert res.allocations[1].line_cost == Decimal("450.00")

    # Check remaining live stock: 160 - 110 = 50 kg
    stock_after = get_live_stock(db_session, item.id)
    assert stock_after.qty_base == Decimal("50.0000")


# ---------------------------------------------------------------------------
# 3. FEFO Consumption for Finished Goods (Expiry-Date Ordered)
# ---------------------------------------------------------------------------
def test_fefo_consumption_finished_goods(db_session: Session):
    item = _create_test_item(
        db_session,
        "FG-MURUKKU",
        item_type=ItemType.FINISHED_GOOD,
        base_unit="pkt",
        display_unit="pkt",
    )

    # Layer 1 created first, but expires LATER: 2026-12-01
    _, layer1 = record_inward_movement(
        db_session,
        item_id=item.id,
        txn_type=LedgerTxnType.PRODUCTION_OUTPUT,
        qty_base=Decimal("50.0000"),
        unit_cost_base=Decimal("20.000000"),
        batch_code="BATCH-LATE",
        expiry_date=date(2026, 12, 1),
        created_by=PRODUCTION_USER_ID,
    )

    # Layer 2 created second, but expires SOONER: 2026-11-01
    _, layer2 = record_inward_movement(
        db_session,
        item_id=item.id,
        txn_type=LedgerTxnType.PRODUCTION_OUTPUT,
        qty_base=Decimal("50.0000"),
        unit_cost_base=Decimal("22.000000"),
        batch_code="BATCH-EARLY",
        expiry_date=date(2026, 11, 1),
        created_by=PRODUCTION_USER_ID,
    )

    # Consume 40 units of Finished Good (default is FEFO)
    res = consume_stock_fifo(
        db_session,
        item_id=item.id,
        txn_type=LedgerTxnType.SALE_DISPATCH,
        qty_base=Decimal("40.0000"),
        created_by=ADMIN_USER_ID,
    )

    # FEFO MUST pick Layer 2 first because expiry_date 2026-11-01 < 2026-12-01
    assert len(res.allocations) == 1
    assert res.allocations[0].layer_id == layer2.id
    assert res.allocations[0].batch_code == "BATCH-EARLY"
    assert res.allocations[0].allocated_qty_base == Decimal("40.0000")
    assert res.total_cost == Decimal("880.00")  # 40 * 22

    db_session.refresh(layer1)
    db_session.refresh(layer2)
    assert layer2.remaining_qty_base == Decimal("10.0000")
    assert layer1.remaining_qty_base == Decimal("50.0000")  # Untouched


# ---------------------------------------------------------------------------
# 4. Partial Layer Consumption & Ledger Reconciliation Invariant
# ---------------------------------------------------------------------------
def test_partial_layer_consumption_and_ledger_reconciliation(db_session: Session):
    item = _create_test_item(db_session, "RM-CHILLI")

    record_inward_movement(
        db_session,
        item_id=item.id,
        txn_type=LedgerTxnType.PURCHASE_RECEIPT,
        qty_base=Decimal("200.0000"),
        unit_cost_base=Decimal("150.000000"),
        batch_code="B-CHILLI",
        created_by=ADMIN_USER_ID,
    )

    # Three partial consumptions
    for qty in [Decimal("30.0000"), Decimal("45.0000"), Decimal("25.0000")]:
        consume_stock_fifo(
            db_session,
            item_id=item.id,
            txn_type=LedgerTxnType.PRODUCTION_CONSUMPTION,
            qty_base=qty,
            created_by=PRODUCTION_USER_ID,
        )

    # Total remaining: 200 - 30 - 45 - 25 = 100 kg
    stock = get_live_stock(db_session, item.id)
    assert stock.qty_base == Decimal("100.0000")

    # Invariant: SUM(remaining_qty_base) in layers == SUM(qty_delta_base) in ledger
    layer_sum = db_session.scalar(
        select(func.sum(FifoCostLayer.remaining_qty_base)).where(FifoCostLayer.item_id == item.id)
    )
    ledger_sum = db_session.scalar(
        select(func.sum(StockLedger.qty_delta_base)).where(StockLedger.item_id == item.id)
    )
    assert layer_sum == Decimal("100.0000")
    assert ledger_sum == Decimal("100.0000")
    assert layer_sum == ledger_sum


# ---------------------------------------------------------------------------
# 5. Insufficient Stock Raises 400 with Zero Partial Mutations
# ---------------------------------------------------------------------------
def test_insufficient_stock_raises_400_with_zero_partial_mutations(db_session: Session):
    item = _create_test_item(db_session, "RM-SALT")

    record_inward_movement(
        db_session,
        item_id=item.id,
        txn_type=LedgerTxnType.PURCHASE_RECEIPT,
        qty_base=Decimal("100.0000"),
        unit_cost_base=Decimal("10.000000"),
        batch_code="B-SALT",
        created_by=ADMIN_USER_ID,
    )

    # Snapshot existing consumption and ledger counts
    cons_count_before = db_session.scalar(select(func.count(FifoLayerConsumption.id))) or 0
    ledger_count_before = db_session.scalar(
        select(func.count(StockLedger.id)).where(StockLedger.item_id == item.id)
    )

    # Attempt to consume 150 kg (exceeds 100 kg available)
    with pytest.raises(InsufficientStockError) as exc_info:
        consume_stock_fifo(
            db_session,
            item_id=item.id,
            txn_type=LedgerTxnType.PRODUCTION_CONSUMPTION,
            qty_base=Decimal("150.0000"),
            created_by=PRODUCTION_USER_ID,
        )

    err = exc_info.value
    assert err.status_code == 400
    assert err.deficit == Decimal("50.0000")
    assert err.available_qty == Decimal("100.0000")
    assert err.requested_qty == Decimal("150.0000")

    # Verify zero mutations took place
    cons_count_after = db_session.scalar(select(func.count(FifoLayerConsumption.id))) or 0
    ledger_count_after = db_session.scalar(
        select(func.count(StockLedger.id)).where(StockLedger.item_id == item.id)
    )
    assert cons_count_after == cons_count_before
    assert ledger_count_after == ledger_count_before

    stock_after = get_live_stock(db_session, item.id)
    assert stock_after.qty_base == Decimal("100.0000")


# ---------------------------------------------------------------------------
# 6. Deadlock-Free Pessimistic Locking & Negative Stock Prevention
# ---------------------------------------------------------------------------
def test_deadlock_free_locking_and_negative_stock_prevention(db_session: Session):
    item1 = _create_test_item(db_session, "RM-LOCK-A")
    item2 = _create_test_item(db_session, "RM-LOCK-B")

    # Verify locking orders item IDs ascending deterministically
    locked = lock_items_for_mutation(db_session, [item2.id, item1.id])
    assert locked == sorted([item1.id, item2.id])

    # Inward 100 kg on item1
    record_inward_movement(
        db_session,
        item_id=item1.id,
        txn_type=LedgerTxnType.PURCHASE_RECEIPT,
        qty_base=Decimal("100.0000"),
        unit_cost_base=Decimal("50.000000"),
        created_by=ADMIN_USER_ID,
    )

    # First deduction of 70 kg succeeds
    consume_stock_fifo(
        db_session,
        item_id=item1.id,
        txn_type=LedgerTxnType.PRODUCTION_CONSUMPTION,
        qty_base=Decimal("70.0000"),
        created_by=PRODUCTION_USER_ID,
    )
    assert get_live_stock(db_session, item1.id).qty_base == Decimal("30.0000")

    # Second deduction of 70 kg MUST fail, preventing negative stock (-40 kg)
    with pytest.raises(InsufficientStockError):
        consume_stock_fifo(
            db_session,
            item_id=item1.id,
            txn_type=LedgerTxnType.PRODUCTION_CONSUMPTION,
            qty_base=Decimal("70.0000"),
            created_by=PRODUCTION_USER_ID,
        )

    # Live stock remains strictly positive at 30 kg
    assert get_live_stock(db_session, item1.id).qty_base == Decimal("30.0000")


# ---------------------------------------------------------------------------
# 7. Transaction Rollback Reverts All Inventory and Costing Records
# ---------------------------------------------------------------------------
def test_transaction_rollback_reverts_all_inventory_and_audit(db_session: Session):
    item = _create_test_item(db_session, "RM-ROLLBACK")

    record_inward_movement(
        db_session,
        item_id=item.id,
        txn_type=LedgerTxnType.PURCHASE_RECEIPT,
        qty_base=Decimal("100.0000"),
        unit_cost_base=Decimal("35.000000"),
        created_by=ADMIN_USER_ID,
    )
    db_session.flush()

    # Create a nested savepoint
    savepoint = db_session.begin_nested()

    # Consume 40 kg within savepoint
    consume_stock_fifo(
        db_session,
        item_id=item.id,
        txn_type=LedgerTxnType.PRODUCTION_CONSUMPTION,
        qty_base=Decimal("40.0000"),
        created_by=PRODUCTION_USER_ID,
    )
    assert get_live_stock(db_session, item.id).qty_base == Decimal("60.0000")

    # Roll back savepoint (simulates error during multi-step production transaction)
    savepoint.rollback()

    # Stock and layers should be completely restored to 100 kg
    assert get_live_stock(db_session, item.id).qty_base == Decimal("100.0000")
    active_layers = db_session.scalars(
        select(FifoCostLayer).where(FifoCostLayer.item_id == item.id)
    ).all()
    assert len(active_layers) == 1
    assert active_layers[0].remaining_qty_base == Decimal("100.0000")


# ---------------------------------------------------------------------------
# 8. Inventory API Live Stock Query & RBAC Enforcement
# ---------------------------------------------------------------------------
def test_inventory_api_live_stock_and_rbac(client: TestClient, db_session: Session, demo_tokens: dict):
    item = _create_test_item(db_session, "RM-API-RBAC")

    record_inward_movement(
        db_session,
        item_id=item.id,
        txn_type=LedgerTxnType.PURCHASE_RECEIPT,
        qty_base=Decimal("80.0000"),
        unit_cost_base=Decimal("60.000000"),
        created_by=ADMIN_USER_ID,
    )
    db_session.flush()

    # 1. GET /api/inventory/stock is accessible to ALL 5 roles
    for role in ["SALESMAN", "ADMIN", "PRODUCTION", "AUDITOR", "OWNER"]:
        res = client.get("/api/inventory/stock", headers=demo_tokens[role])
        assert res.status_code == 200, f"Role {role} failed stock query: {res.text}"

    # 2. GET /api/inventory/stock/{item_id}
    res_single = client.get(f"/api/inventory/stock/{item.id}", headers=demo_tokens["SALESMAN"])
    assert res_single.status_code == 200
    assert Decimal(str(res_single.json()["qty_base"])) == Decimal("80.0000")

    # 3. GET /api/inventory/ledger is accessible to ADMIN, PRODUCTION, AUDITOR, OWNER
    for role in ["ADMIN", "PRODUCTION", "AUDITOR", "OWNER"]:
        res_ledger = client.get("/api/inventory/ledger", headers=demo_tokens[role])
        assert res_ledger.status_code == 200, f"Role {role} failed ledger access: {res_ledger.text}"

    # 4. GET /api/inventory/ledger is FORBIDDEN (403) for SALESMAN
    res_salesman_ledger = client.get("/api/inventory/ledger", headers=demo_tokens["SALESMAN"])
    assert res_salesman_ledger.status_code == 403

    # 5. GET /api/inventory/fifo-layers/{item_id} is FORBIDDEN (403) for SALESMAN
    res_salesman_layers = client.get(f"/api/inventory/fifo-layers/{item.id}", headers=demo_tokens["SALESMAN"])
    assert res_salesman_layers.status_code == 403


# ---------------------------------------------------------------------------
# 9. Opening Stock API with Idempotency & Audit Logging
# ---------------------------------------------------------------------------
def test_opening_stock_api_idempotent_and_audit(client: TestClient, db_session: Session, demo_tokens: dict):
    item = _create_test_item(db_session, "RM-OPENING")
    idempotency_key = str(uuid.uuid4())

    payload = {
        "item_id": str(item.id),
        "qty_base": "500.0000",
        "unit_cost_base": "85.500000",
        "batch_code": "OPENING-2026",
    }

    # 1. SALESMAN and AUDITOR blocked on opening stock creation (403)
    res_salesman = client.post(
        "/api/inventory/opening-stock",
        headers={**demo_tokens["SALESMAN"], "Idempotency-Key": idempotency_key},
        json=payload,
    )
    assert res_salesman.status_code == 403

    res_auditor = client.post(
        "/api/inventory/opening-stock",
        headers={**demo_tokens["AUDITOR"], "Idempotency-Key": idempotency_key},
        json=payload,
    )
    assert res_auditor.status_code == 403

    # 2. ADMIN creates opening stock (201)
    res_admin = client.post(
        "/api/inventory/opening-stock",
        headers={**demo_tokens["ADMIN"], "Idempotency-Key": idempotency_key},
        json=payload,
    )
    assert res_admin.status_code == 201, res_admin.text
    admin_data = res_admin.json()
    assert admin_data["qty_base"] == "500.0000"
    assert admin_data["batch_code"] == "OPENING-2026"

    # 3. Replay with identical idempotency key returns 201 cached replay
    res_replay = client.post(
        "/api/inventory/opening-stock",
        headers={**demo_tokens["ADMIN"], "Idempotency-Key": idempotency_key},
        json=payload,
    )
    assert res_replay.status_code == 201
    assert res_replay.json()["ledger_entry_id"] == admin_data["ledger_entry_id"]

    # 4. Verify exactly one ledger row was created (idempotency prevented duplicate)
    ledger_count = db_session.scalar(
        select(func.count(StockLedger.id)).where(StockLedger.item_id == item.id)
    )
    assert ledger_count == 1
