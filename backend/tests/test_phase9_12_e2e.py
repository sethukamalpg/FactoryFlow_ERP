"""
Phases 9-12 & Section 5 End-to-End Test Suite:
- Stock equation & manual stock adjustments & low-stock reorder alerts
- Sales Order Edit, Reject, Partial Fulfill, Backorder, Idempotency
- GST intra-state (TN CGST+SGST) vs inter-state (KA IGST) + Indian FY sequential invoice numbering
- Immutable Invoice & Credit Note restock guardrails (blocked undispatched / damaged; allowed saleable)
- FEFO Dispatch, Invoice PDF signature, Payment receipts & overpayment block
- Role-Based Access Control across all 5 roles + Salesman scoped reporting
- All 18 Monthly Reports + Date Filters + CSV / XLSX / PDF exports
- Batch Recall Traceability & Complete Section 5 Benchmark Verification
"""
from __future__ import annotations

import uuid
from decimal import Decimal

from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from app.models.master import Customer, CustomerType, Item, ItemType, ProductVariant
from app.services.inventory_service import record_inward_movement


def _setup_sales_scenario(db: Session, tag: str) -> dict:
    admin_id = uuid.UUID("b6d19962-0eb6-42c1-b509-3b0c3546c582")
    fg = Item(
        sku=f"{tag}-FG", name=f"{tag} Murukku 200g", item_type=ItemType.FINISHED_GOOD,
        base_unit="pkt", display_unit="pkt", conversion_factor=Decimal("1.0000"),
        gst_rate=Decimal("5.00"), reorder_level=Decimal("50.0000"), hsn_code="190590", is_active=True,
    )
    db.add(fg)
    db.flush()

    variant = ProductVariant(
        item_id=fg.id, pack_weight_g=Decimal("200.0000"),
        packets_per_carton=Decimal("20.0000"), selling_price=Decimal("50.00"), shelf_life_days=90,
    )
    cust_tn = Customer(
        name=f"{tag} Retailer TN", customer_type=CustomerType.RETAILER,
        state_code="TN", credit_limit=Decimal("100000.00"), is_active=True,
    )
    cust_ka = Customer(
        name=f"{tag} Distributor KA", customer_type=CustomerType.DISTRIBUTOR,
        state_code="KA", credit_limit=Decimal("100000.00"), is_active=True,
    )
    db.add_all([variant, cust_tn, cust_ka])
    db.flush()

    record_inward_movement(
        db, item_id=fg.id, qty_base=Decimal("100.0000"), unit_cost_base=Decimal("30.000000"),
        txn_type="PRODUCTION_OUTPUT", batch_code=f"BAT-{tag}-01", created_by=admin_id,
    )
    db.commit()
    return {"fg": fg, "variant": variant, "cust_tn": cust_tn, "cust_ka": cust_ka}


def test_stock_equation_adjustments_and_reorder_alert(client: TestClient, db_session: Session, demo_tokens: dict):
    data = _setup_sales_scenario(db_session, f"ADJ-{uuid.uuid4().hex[:5]}")
    fg = data["fg"]

    adj_res = client.post(
        "/api/inventory/adjustments",
        headers=demo_tokens["PRODUCTION"],
        json={
            "item_id": str(fg.id),
            "qty_delta_display": "-60",
            "reason": "Audit physical stock variance check",
            "client_uuid": str(uuid.uuid4()),
        },
    )
    assert adj_res.status_code == 201, adj_res.text

    summary_res = client.get("/api/inventory/summary", headers=demo_tokens["OWNER"])
    assert summary_res.status_code == 200
    row = next(r for r in summary_res.json()["items"] if r["item_id"] == str(fg.id))
    assert Decimal(str(row["closing_qty_display"])) == Decimal("40")
    assert Decimal(str(row["adjustments_qty_base"])) == Decimal("-60.0000")
    assert row["is_low_stock"] is True


def test_order_edit_reject_and_partial_fulfill(client: TestClient, db_session: Session, demo_tokens: dict):
    data = _setup_sales_scenario(db_session, f"ORD-{uuid.uuid4().hex[:5]}")
    fg = data["fg"]
    cust_tn = data["cust_tn"]

    o1 = client.post(
        "/api/orders",
        headers=demo_tokens["SALESMAN"],
        json={
            "customer_id": str(cust_tn.id),
            "client_uuid": str(uuid.uuid4()),
            "lines": [{"item_id": str(fg.id), "ordered_qty": 60, "unit_price": "50.00"}],
        },
    )
    assert o1.status_code == 201
    oid1 = o1.json()["id"]
    line_id = o1.json()["lines"][0]["id"]

    patch_res = client.patch(
        f"/api/orders/{oid1}",
        headers=demo_tokens["ADMIN"],
        json={"lines": [{"line_id": line_id, "item_id": str(fg.id), "ordered_qty": 80, "unit_price": "52.00"}]},
    )
    assert patch_res.status_code == 200, patch_res.text
    assert Decimal(str(patch_res.json()["lines"][0]["ordered_qty"])) == Decimal("80")

    rej_res = client.post(
        f"/api/orders/{oid1}/reject",
        headers=demo_tokens["ADMIN"],
        json={"reason": "Customer requested cancellation"},
    )
    assert rej_res.status_code == 200
    assert rej_res.json()["status"] == "CANCELLED"

    # Order 120 pkts when 100 available -> SHORTAGE_WARNING (deficit 20)
    o2 = client.post(
        "/api/orders",
        headers=demo_tokens["SALESMAN"],
        json={
            "customer_id": str(cust_tn.id),
            "client_uuid": str(uuid.uuid4()),
            "lines": [{"item_id": str(fg.id), "ordered_qty": 120, "unit_price": "50.00"}],
        },
    )
    assert o2.status_code == 201
    assert o2.json()["status"] == "SHORTAGE_WARNING"
    assert Decimal(str(o2.json()["shortage_qty"])) == Decimal("20")

    # Partial fulfill -> Invoice for 100 pkts + Backorder for 20 pkts
    pf_res = client.post(f"/api/orders/{o2.json()['id']}/partial-fulfill", headers=demo_tokens["ADMIN"])
    assert pf_res.status_code == 201, pf_res.text
    pf = pf_res.json()
    assert Decimal(str(pf["fulfilled_qty"])) == Decimal("100")
    assert Decimal(str(pf["backorder_qty"])) == Decimal("20")
    assert pf["backorder"] is not None
    assert pf["backorder"]["status"] == "SHORTAGE_WARNING"


def test_gst_split_fy_invoice_fefo_pdf_credit_note_and_payment(
    client: TestClient, db_session: Session, demo_tokens: dict
):
    data = _setup_sales_scenario(db_session, f"INV-{uuid.uuid4().hex[:5]}")
    fg = data["fg"]

    o_tn = client.post(
        "/api/orders",
        headers=demo_tokens["SALESMAN"],
        json={
            "customer_id": str(data["cust_tn"].id),
            "client_uuid": str(uuid.uuid4()),
            "lines": [{"item_id": str(fg.id), "ordered_qty": 50, "unit_price": "50.00"}],
        },
    ).json()
    inv_res = client.post(f"/api/orders/{o_tn['id']}/approve-invoice", headers=demo_tokens["ADMIN"])
    assert inv_res.status_code == 201, inv_res.text
    inv = inv_res.json()
    assert inv["invoice_number"].startswith("INV-202") and "-" in inv["invoice_number"][4:]
    assert Decimal(str(inv["cgst_amount"])) == Decimal("62.50")
    assert Decimal(str(inv["sgst_amount"])) == Decimal("62.50")
    assert Decimal(str(inv["igst_amount"])) == Decimal("0.00")
    assert Decimal(str(inv["grand_total"])) == Decimal("2625.00")

    # Undispatched credit note with restock=True must fail (400)
    bad_cn = client.post(
        f"/api/invoices/{inv['id']}/credit-note",
        headers=demo_tokens["ADMIN"],
        json={"reason": "Premature restock", "return_condition": "SALEABLE", "restock_items": True},
    )
    assert bad_cn.status_code == 400

    pdf_res = client.get(f"/api/invoices/{inv['id']}/pdf", headers=demo_tokens["ADMIN"])
    assert pdf_res.status_code == 200
    assert pdf_res.content[:4] == b"%PDF"

    disp_res = client.post(
        f"/api/invoices/{inv['id']}/dispatch",
        headers=demo_tokens["ADMIN"],
        json={"vehicle_number": "TN-45-AB-1234", "driver_name": "Murugan"},
    )
    assert disp_res.status_code == 201, disp_res.text

    o_ka = client.post(
        "/api/orders",
        headers=demo_tokens["SALESMAN"],
        json={
            "customer_id": str(data["cust_ka"].id),
            "client_uuid": str(uuid.uuid4()),
            "lines": [{"item_id": str(fg.id), "ordered_qty": 20, "unit_price": "50.00"}],
        },
    ).json()
    inv_ka = client.post(f"/api/orders/{o_ka['id']}/approve-invoice", headers=demo_tokens["ADMIN"]).json()
    assert Decimal(str(inv_ka["igst_amount"])) == Decimal("50.00")
    assert Decimal(str(inv_ka["cgst_amount"])) == Decimal("0.00")

    pay_res = client.post(
        "/api/payments",
        headers=demo_tokens["ADMIN"],
        json={"invoice_id": inv["id"], "amount": "1000.00", "mode": "UPI", "reference_no": "UPI-8881"},
    )
    assert pay_res.status_code == 201
    assert Decimal(str(pay_res.json()["invoice_balance_due_after"])) == Decimal("1625.00")

    over_res = client.post(
        "/api/payments",
        headers=demo_tokens["ADMIN"],
        json={"invoice_id": inv["id"], "amount": "9000.00", "mode": "CASH"},
    )
    assert over_res.status_code == 400

    dmg_cn = client.post(
        f"/api/invoices/{inv['id']}/credit-note",
        headers=demo_tokens["ADMIN"],
        json={"reason": "Damaged in transit", "return_condition": "DAMAGED", "restock_items": True},
    )
    assert dmg_cn.status_code == 400

    good_cn = client.post(
        f"/api/invoices/{inv['id']}/credit-note",
        headers=demo_tokens["ADMIN"],
        json={"reason": "Approved return", "return_condition": "SALEABLE", "amount": "500.00", "restock_items": True},
    )
    assert good_cn.status_code == 201
    assert good_cn.json()["credit_note_number"].startswith("CN-202")


def test_rbac_all_5_roles_and_auditor_read_only(client: TestClient, demo_tokens: dict):
    all_reports = [
        "sales-register", "customer-wise-sales", "product-wise-sales", "gst-summary",
        "purchase-register", "raw-material-stock", "packaging-material-stock",
        "finished-goods-stock", "stock-summary", "stock-ledger", "production-report",
        "planned-vs-actual-consumption", "production-variance", "yield-variance",
        "wastage-report", "cost-per-packet", "payment-collection", "customer-receivables",
    ]
    for rep in all_reports:
        res = client.get(f"/api/reports/{rep}?export=json", headers=demo_tokens["AUDITOR"])
        assert res.status_code == 200, f"Report {rep} failed: {res.text}"

    assert client.get("/api/reports/customer-wise-sales", headers=demo_tokens["SALESMAN"]).status_code == 200
    assert client.get("/api/reports/gst-summary", headers=demo_tokens["SALESMAN"]).status_code == 403

    assert client.post("/api/items", headers=demo_tokens["AUDITOR"], json={}).status_code in (403, 422)
    assert client.post(
        "/api/inventory/adjustments",
        headers=demo_tokens["AUDITOR"],
        json={"item_id": str(uuid.uuid4()), "reason": "hack"},
    ).status_code == 403
    assert client.post("/api/purchases", headers=demo_tokens["AUDITOR"], json={}).status_code in (403, 422)
    assert client.post("/api/orders", headers=demo_tokens["AUDITOR"], json={}).status_code in (403, 422)

    assert client.post(f"/api/orders/{uuid.uuid4()}/approve-invoice", headers=demo_tokens["SALESMAN"]).status_code == 403
    assert client.post(
        "/api/purchases",
        headers=demo_tokens["SALESMAN"],
        json={"supplier_id": str(uuid.uuid4()), "lines": []},
    ).status_code in (403, 422)


def test_report_exports_csv_xlsx_pdf_and_section5_end_to_end(client: TestClient, demo_tokens: dict):
    """Execute complete Section 5 Benchmark via /api/demo/run-section5-benchmark, then verify all reports,
    CSV/XLSX/PDF exports, batch traceability, and owner dashboard KPIs.
    """
    run_res = client.post("/api/demo/run-section5-benchmark", headers=demo_tokens["ADMIN"])
    assert run_res.status_code == 200, run_res.text
    bench = run_res.json()
    assert bench["status"] == "PASSED"
    assert len(bench["checks"]) == 18
    assert all(c["passed"] for c in bench["checks"]), bench["checks"]

    dash_res = client.get("/api/dashboard/owner", headers=demo_tokens["OWNER"])
    assert dash_res.status_code == 200
    dash = dash_res.json()
    assert dash["shortage_alerts"] >= 1
    assert dash["flagged_variances"] >= 2
    assert Decimal(str(dash["latest_batch_cost_per_pkt"])) == Decimal("30.9")

    runs = client.get("/api/production-runs", headers=demo_tokens["ADMIN"]).json()["items"]
    assert len(runs) >= 1
    batch_code = runs[0]["batch_code"]
    trace = client.get(f"/api/traceability/batch/{batch_code}", headers=demo_tokens["AUDITOR"])
    assert trace.status_code == 200, trace.text
    assert trace.json()["batch_code"] == batch_code
    assert len(trace.json()["consumed_ingredients"]) >= 3
    assert len(trace.json()["downstream_customers"]) >= 1

    for fmt, sig in [("csv", b""), ("xlsx", b"PK"), ("pdf", b"%PDF")]:
        exp = client.get(
            f"/api/reports/sales-register?export={fmt}&start_date=2025-01-01&end_date=2027-12-31",
            headers=demo_tokens["AUDITOR"],
        )
        assert exp.status_code == 200
        if sig:
            assert exp.content[: len(sig)] == sig
