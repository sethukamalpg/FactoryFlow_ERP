"""
Phase 7: Raw Material & Packaging Purchases, Supplier Ledger & Input GST Tracking.

Integration tests running against live Supabase PostgreSQL 16.

Test plan:
1. test_purchase_exact_fifo_layer_proof  — Section 5 Step 2: opening 100 kg @ ₹42 + purchase
   60 kg @ ₹45 → layer1 intact @ ₹0.042000/g, new layer2 @ ₹0.045000/g, live stock 160 kg.
2. test_duplicate_supplier_bill_returns_409  — same (supplier_id, reference_no) → 409.
3. test_idempotency_key_replay_no_duplicate_stock  — repeat POST with same Idempotency-Key
   returns cached 201, zero duplicate ledger/FIFO rows.
4. test_finished_good_purchase_rejected  — FINISHED_GOOD item → 422.
5. test_inactive_item_purchase_rejected  — inactive item → 422.
6. test_inactive_supplier_purchase_rejected  — inactive supplier → 422.
7. test_intrastate_gst_split_decimal_exact  — TN supplier, 5% GST → CGST=SGST=2.5% each.
8. test_interstate_igst_decimal_exact  — KA supplier, 12% GST → IGST=12%, CGST=SGST=0.
9. test_rbac_production_201_auditor_salesman_403  — RBAC enforcement.
10. test_supplier_purchase_history_endpoint  — GET /api/suppliers/{id}/purchases summary.
"""
from __future__ import annotations

import uuid
from datetime import date, datetime, timezone
from decimal import Decimal

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.models.inventory import FifoCostLayer, StockLedger
from app.models.master import Item, ItemType, Supplier
from app.models.purchase import Purchase, PurchaseLine
from app.services.inventory_service import (
    get_live_stock,
    record_inward_movement,
    LedgerTxnType,
)

ADMIN_USER_ID = uuid.UUID("b6d19962-0eb6-42c1-b509-3b0c3546c582")
PRODUCTION_USER_ID = uuid.UUID("8d167fa4-b33a-44eb-be43-5bb7ebc4a72a")


# ---------------------------------------------------------------------------
# Shared helpers
# ---------------------------------------------------------------------------

def _make_supplier(
    db: Session,
    state_code: str = "TN",
    name_prefix: str = "Supp",
) -> Supplier:
    s = Supplier(
        name=f"{name_prefix}-{uuid.uuid4().hex[:6].upper()}",
        state_code=state_code,
        is_active=True,
    )
    db.add(s)
    db.flush()
    return s


def _make_item(
    db: Session,
    item_type: ItemType = ItemType.RAW_MATERIAL,
    base_unit: str = "g",
    display_unit: str = "kg",
    conversion_factor: Decimal = Decimal("1000.0000"),
    gst_rate: Decimal = Decimal("5.0000"),
    is_active: bool = True,
) -> Item:
    item = Item(
        sku=f"RM-{uuid.uuid4().hex[:8].upper()}",
        name=f"Test Item {uuid.uuid4().hex[:4]}",
        item_type=item_type,
        base_unit=base_unit,
        display_unit=display_unit,
        conversion_factor=conversion_factor,
        gst_rate=gst_rate,
        hsn_code="190590",
        is_active=is_active,
    )
    db.add(item)
    db.flush()
    return item


def _purchase_payload(
    supplier_id: uuid.UUID,
    lines: list[dict],
    reference_no: str | None = None,
) -> dict:
    return {
        "supplier_id": str(supplier_id),
        "purchase_date": str(date.today()),
        "reference_no": reference_no or f"INV-{uuid.uuid4().hex[:8].upper()}",
        "lines": lines,
    }


# ---------------------------------------------------------------------------
# 1. Section 5 Step 2 exact FIFO proof
# ---------------------------------------------------------------------------
def test_purchase_exact_fifo_layer_proof(
    client: TestClient, db_session: Session, demo_tokens: dict
):
    """Opening 100 kg @ ₹42/kg then POST purchase of 60 kg @ ₹45/kg.

    Expected:
    - Layer 1 (opening): unit_cost_base = ₹0.042000/g, remaining = 100000.0000 g, UNTOUCHED.
    - Layer 2 (purchase): unit_cost_base = ₹0.045000/g, qty_base = 60000.0000 g.
    - Live Flour stock = 160000.0000 g (160.0000 kg).
    """
    supplier = _make_supplier(db_session, "TN", "FlourSupp")
    flour = _make_item(db_session, gst_rate=Decimal("0.0000"))  # zero GST for clean math

    # Opening balance 100 kg = 100000 g @ ₹42/kg = ₹0.042000/g
    _, layer1 = record_inward_movement(
        db_session,
        item_id=flour.id,
        txn_type=LedgerTxnType.OPENING_BALANCE,
        qty_base=Decimal("100000.0000"),
        unit_cost_base=Decimal("0.042000"),
        batch_code="OPENING-FLOUR",
        created_by=ADMIN_USER_ID,
    )
    db_session.flush()
    assert layer1.unit_cost_base == Decimal("0.042000")
    assert layer1.remaining_qty_base == Decimal("100000.0000")

    # Purchase 60 kg @ ₹45/kg
    payload = _purchase_payload(
        supplier.id,
        lines=[{
            "item_id": str(flour.id),
            "qty_display": "60",
            "rate_per_display_unit": "45",
            "batch_code": "BATCH-FLOUR-45",
        }],
        reference_no=f"INV-{uuid.uuid4().hex[:8].upper()}",
    )
    res = client.post("/api/purchases", headers=demo_tokens["ADMIN"], json=payload)
    assert res.status_code == 201, res.text
    data = res.json()

    # Validate response amounts
    assert data["grand_total"] == "2700.00"  # 60 * 45 = ₹2700 (0 GST)
    line = data["lines"][0]
    assert line["qty_base"] == "60000.0000"
    assert line["unit_cost_base"] == "0.045000"  # 45 / 1000
    assert line["taxable_value"] == "2700.00"
    assert line["cgst_amount"] == "0.00"
    assert line["sgst_amount"] == "0.00"
    assert line["igst_amount"] == "0.00"

    # Layer 1 must remain UNTOUCHED
    db_session.refresh(layer1)
    assert layer1.remaining_qty_base == Decimal("100000.0000")
    assert layer1.unit_cost_base == Decimal("0.042000")

    # Layer 2 must exist with correct cost
    layer2 = db_session.scalar(
        select(FifoCostLayer)
        .where(FifoCostLayer.item_id == flour.id, FifoCostLayer.unit_cost_base == Decimal("0.045000"))
        .order_by(FifoCostLayer.created_at.desc())
    )
    assert layer2 is not None
    assert layer2.remaining_qty_base == Decimal("60000.0000")
    assert layer2.initial_qty_base == Decimal("60000.0000")

    # Live stock = 100000 + 60000 = 160000 g
    stock = get_live_stock(db_session, flour.id)
    assert stock.qty_base == Decimal("160000.0000")


# ---------------------------------------------------------------------------
# 2. Duplicate (supplier_id, reference_no) → 409 Conflict
# ---------------------------------------------------------------------------
def test_duplicate_supplier_bill_returns_409(
    client: TestClient, db_session: Session, demo_tokens: dict
):
    supplier = _make_supplier(db_session, "TN", "DupSupp")
    item = _make_item(db_session)
    ref_no = f"INV-DUP-{uuid.uuid4().hex[:8].upper()}"

    payload = _purchase_payload(supplier.id, [{
        "item_id": str(item.id),
        "qty_display": "10",
        "rate_per_display_unit": "30",
    }], reference_no=ref_no)

    res1 = client.post("/api/purchases", headers=demo_tokens["ADMIN"], json=payload)
    assert res1.status_code == 201, res1.text

    # Second POST with same (supplier_id, reference_no) must 409
    res2 = client.post("/api/purchases", headers=demo_tokens["ADMIN"], json=payload)
    assert res2.status_code == 409
    assert "Duplicate supplier bill" in res2.json()["detail"] or "already exists" in res2.json()["detail"]


# ---------------------------------------------------------------------------
# 3. Idempotency-Key replay creates zero duplicate stock / FIFO rows
# ---------------------------------------------------------------------------
def test_idempotency_key_replay_no_duplicate_stock(
    client: TestClient, db_session: Session, demo_tokens: dict
):
    supplier = _make_supplier(db_session, "TN", "IdempSupp")
    item = _make_item(db_session)
    idem_key = str(uuid.uuid4())

    payload = _purchase_payload(supplier.id, [{
        "item_id": str(item.id),
        "qty_display": "20",
        "rate_per_display_unit": "50",
    }])

    headers = {**demo_tokens["ADMIN"], "Idempotency-Key": idem_key}
    res1 = client.post("/api/purchases", headers=headers, json=payload)
    assert res1.status_code == 201, res1.text
    purchase_id = res1.json()["id"]

    # Replay — must return 201 with same purchase ID
    res2 = client.post("/api/purchases", headers=headers, json=payload)
    assert res2.status_code == 201
    assert res2.json()["id"] == purchase_id

    # Exactly one stock_ledger row (not two)
    ledger_count = db_session.scalar(
        select(func.count(StockLedger.id)).where(
            StockLedger.item_id == item.id,
            StockLedger.ref_id == uuid.UUID(purchase_id),
        )
    )
    assert ledger_count == 1

    # Exactly one FIFO layer for this purchase
    layer_count = db_session.scalar(
        select(func.count(FifoCostLayer.id)).where(
            FifoCostLayer.item_id == item.id,
            FifoCostLayer.ref_id == uuid.UUID(purchase_id),
        )
    )
    assert layer_count == 1


# ---------------------------------------------------------------------------
# 4. FINISHED_GOOD purchase rejected 422
# ---------------------------------------------------------------------------
def test_finished_good_purchase_rejected(
    client: TestClient, db_session: Session, demo_tokens: dict
):
    supplier = _make_supplier(db_session, "TN")
    fg_item = _make_item(db_session, item_type=ItemType.FINISHED_GOOD, base_unit="pkt", display_unit="pkt", conversion_factor=Decimal("1.0000"))

    payload = _purchase_payload(supplier.id, [{
        "item_id": str(fg_item.id),
        "qty_display": "5",
        "rate_per_display_unit": "100",
    }])
    res = client.post("/api/purchases", headers=demo_tokens["ADMIN"], json=payload)
    assert res.status_code == 422
    assert "FINISHED_GOOD" in res.json()["detail"] or "RAW_MATERIAL" in res.json()["detail"] or "PACKAGING" in res.json()["detail"]


# ---------------------------------------------------------------------------
# 5. Inactive item → 422
# ---------------------------------------------------------------------------
def test_inactive_item_purchase_rejected(
    client: TestClient, db_session: Session, demo_tokens: dict
):
    supplier = _make_supplier(db_session, "TN")
    inactive_item = _make_item(db_session, is_active=False)

    payload = _purchase_payload(supplier.id, [{
        "item_id": str(inactive_item.id),
        "qty_display": "5",
        "rate_per_display_unit": "20",
    }])
    res = client.post("/api/purchases", headers=demo_tokens["ADMIN"], json=payload)
    assert res.status_code == 422
    assert "inactive" in res.json()["detail"].lower()


# ---------------------------------------------------------------------------
# 6. Inactive supplier → 422
# ---------------------------------------------------------------------------
def test_inactive_supplier_purchase_rejected(
    client: TestClient, db_session: Session, demo_tokens: dict
):
    supplier = _make_supplier(db_session, "TN")
    supplier.is_active = False
    db_session.flush()

    item = _make_item(db_session)
    payload = _purchase_payload(supplier.id, [{
        "item_id": str(item.id),
        "qty_display": "5",
        "rate_per_display_unit": "20",
    }])
    res = client.post("/api/purchases", headers=demo_tokens["ADMIN"], json=payload)
    assert res.status_code == 422
    assert "inactive" in res.json()["detail"].lower()


# ---------------------------------------------------------------------------
# 7. Intra-state GST split (TN supplier, 5% GST)
# ---------------------------------------------------------------------------
def test_intrastate_gst_split_decimal_exact(
    client: TestClient, db_session: Session, demo_tokens: dict
):
    """TN supplier, item with 5% GST, purchase 100 kg @ ₹100/kg.

    taxable = 100 * 100 = ₹10,000.00
    CGST 2.5% = ₹250.00
    SGST 2.5% = ₹250.00
    IGST = ₹0.00
    grand_total = ₹10,500.00
    """
    supplier = _make_supplier(db_session, "TN", "TNSupp")
    item = _make_item(db_session, gst_rate=Decimal("5.0000"))

    payload = _purchase_payload(supplier.id, [{
        "item_id": str(item.id),
        "qty_display": "100",
        "rate_per_display_unit": "100",
    }])
    res = client.post("/api/purchases", headers=demo_tokens["ADMIN"], json=payload)
    assert res.status_code == 201, res.text
    data = res.json()

    assert data["total_taxable"] == "10000.00"
    assert data["total_cgst"] == "250.00"
    assert data["total_sgst"] == "250.00"
    assert data["total_igst"] == "0.00"
    assert data["total_gst"] == "500.00"
    assert data["grand_total"] == "10500.00"

    line = data["lines"][0]
    assert line["cgst_amount"] == "250.00"
    assert line["sgst_amount"] == "250.00"
    assert line["igst_amount"] == "0.00"
    # unit_cost_base must be ex-tax: 100 / 1000 = 0.100000
    assert line["unit_cost_base"] == "0.100000"


# ---------------------------------------------------------------------------
# 8. Inter-state IGST (KA supplier, 12% GST)
# ---------------------------------------------------------------------------
def test_interstate_igst_decimal_exact(
    client: TestClient, db_session: Session, demo_tokens: dict
):
    """KA supplier, item with 12% GST, purchase 50 kg @ ₹200/kg.

    taxable = 50 * 200 = ₹10,000.00
    IGST 12% = ₹1,200.00
    CGST = SGST = ₹0.00
    grand_total = ₹11,200.00
    """
    supplier = _make_supplier(db_session, "KA", "KASupp")
    item = _make_item(db_session, gst_rate=Decimal("12.0000"))

    payload = _purchase_payload(supplier.id, [{
        "item_id": str(item.id),
        "qty_display": "50",
        "rate_per_display_unit": "200",
    }])
    res = client.post("/api/purchases", headers=demo_tokens["ADMIN"], json=payload)
    assert res.status_code == 201, res.text
    data = res.json()

    assert data["total_taxable"] == "10000.00"
    assert data["total_cgst"] == "0.00"
    assert data["total_sgst"] == "0.00"
    assert data["total_igst"] == "1200.00"
    assert data["total_gst"] == "1200.00"
    assert data["grand_total"] == "11200.00"
    # Confirm supplier state code is KA
    assert data["supplier_state_code"] == "KA"
    # unit_cost_base must be ex-tax: 200 / 1000 = 0.200000
    assert data["lines"][0]["unit_cost_base"] == "0.200000"


# ---------------------------------------------------------------------------
# 9. RBAC: PRODUCTION → 201; AUDITOR → 403; SALESMAN → 403
# ---------------------------------------------------------------------------
def test_rbac_production_201_auditor_salesman_403(
    client: TestClient, db_session: Session, demo_tokens: dict
):
    supplier = _make_supplier(db_session, "TN", "RBACSupp")
    item = _make_item(db_session, item_type=ItemType.PACKAGING,
                      base_unit="pcs", display_unit="pcs", conversion_factor=Decimal("1.0000"))

    def _payload():
        return _purchase_payload(supplier.id, [{
            "item_id": str(item.id),
            "qty_display": "100",
            "rate_per_display_unit": "5",
        }])

    # PRODUCTION → 201
    res_prod = client.post("/api/purchases", headers=demo_tokens["PRODUCTION"], json=_payload())
    assert res_prod.status_code == 201, res_prod.text

    # AUDITOR → 403
    res_aud = client.post("/api/purchases", headers=demo_tokens["AUDITOR"], json=_payload())
    assert res_aud.status_code == 403

    # SALESMAN → 403
    res_sales = client.post("/api/purchases", headers=demo_tokens["SALESMAN"], json=_payload())
    assert res_sales.status_code == 403

    # GET /api/purchases → all allowed except SALESMAN
    res_list_admin = client.get("/api/purchases", headers=demo_tokens["ADMIN"])
    assert res_list_admin.status_code == 200
    res_list_auditor = client.get("/api/purchases", headers=demo_tokens["AUDITOR"])
    assert res_list_auditor.status_code == 200
    res_list_salesman = client.get("/api/purchases", headers=demo_tokens["SALESMAN"])
    assert res_list_salesman.status_code == 403


# ---------------------------------------------------------------------------
# 10. Supplier purchase history endpoint
# ---------------------------------------------------------------------------
def test_supplier_purchase_history_endpoint(
    client: TestClient, db_session: Session, demo_tokens: dict
):
    supplier = _make_supplier(db_session, "TN", "HistSupp")
    item = _make_item(db_session, gst_rate=Decimal("5.0000"))

    # Create 2 purchases
    for i in range(2):
        payload = _purchase_payload(supplier.id, [{
            "item_id": str(item.id),
            "qty_display": "10",
            "rate_per_display_unit": "40",
        }], reference_no=f"INV-HIST-{i:03d}-{uuid.uuid4().hex[:4]}")
        res = client.post("/api/purchases", headers=demo_tokens["ADMIN"], json=payload)
        assert res.status_code == 201, res.text

    # GET /api/suppliers/{id}/purchases
    res = client.get(f"/api/suppliers/{supplier.id}/purchases", headers=demo_tokens["ADMIN"])
    assert res.status_code == 200, res.text
    data = res.json()

    assert data["supplier_id"] == str(supplier.id)
    assert data["total_purchases"] >= 2
    assert Decimal(data["total_grand_total"]) > Decimal("0")
    assert len(data["purchases"]) >= 2

    # SALESMAN blocked (403)
    res_sales = client.get(f"/api/suppliers/{supplier.id}/purchases", headers=demo_tokens["SALESMAN"])
    assert res_sales.status_code == 403
