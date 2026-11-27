"""
Phase 8: BOM Scaling, Variance Alerts, 1-step & 2-step Production, and FIFO Batch Costing Tests.
"""
from __future__ import annotations

import uuid
from decimal import Decimal

from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models.inventory import FifoCostLayer
from app.models.master import Item, ItemType, ProductVariant
from app.models.production import Bom, BomLine, BomVersion, PackagingBomLine, ProductionRunStatus
from app.services.inventory_service import get_live_stock, record_inward_movement


def _setup_snack_factory(db: Session, tag: str) -> dict:
    """Create isolated RM, Packaging, FG items, 200g & 500g variants, BOM, and opening balances."""
    admin_id = uuid.UUID("b6d19962-0eb6-42c1-b509-3b0c3546c582")

    flour = Item(
        sku=f"{tag}-FLOUR", name="Rice & Besan Flour", item_type=ItemType.RAW_MATERIAL,
        base_unit="g", display_unit="kg", conversion_factor=Decimal("1000.0000"),
        gst_rate=Decimal("0.00"), reorder_level=Decimal("50000.0000"), is_active=True,
    )
    oil = Item(
        sku=f"{tag}-OIL", name="Cooking Oil", item_type=ItemType.RAW_MATERIAL,
        base_unit="ml", display_unit="L", conversion_factor=Decimal("1000.0000"),
        gst_rate=Decimal("5.00"), reorder_level=Decimal("15000.0000"), is_active=True,
    )
    spice = Item(
        sku=f"{tag}-SPICE", name="Spice Mix", item_type=ItemType.RAW_MATERIAL,
        base_unit="g", display_unit="kg", conversion_factor=Decimal("1000.0000"),
        gst_rate=Decimal("5.00"), reorder_level=Decimal("2000.0000"), is_active=True,
    )
    pouch200 = Item(
        sku=f"{tag}-P200", name="200g Printed Pouch", item_type=ItemType.PACKAGING,
        base_unit="pcs", display_unit="pcs", conversion_factor=Decimal("1.0000"),
        gst_rate=Decimal("18.00"), is_active=True,
    )
    pouch500 = Item(
        sku=f"{tag}-P500", name="500g Printed Pouch", item_type=ItemType.PACKAGING,
        base_unit="pcs", display_unit="pcs", conversion_factor=Decimal("1.0000"),
        gst_rate=Decimal("18.00"), is_active=True,
    )
    carton = Item(
        sku=f"{tag}-CARTON", name="Master Carton", item_type=ItemType.PACKAGING,
        base_unit="pcs", display_unit="pcs", conversion_factor=Decimal("1.0000"),
        gst_rate=Decimal("18.00"), is_active=True,
    )
    fg200 = Item(
        sku=f"{tag}-FG200", name="Butter Murukku 200g", item_type=ItemType.FINISHED_GOOD,
        base_unit="pkt", display_unit="pkt", conversion_factor=Decimal("1.0000"),
        gst_rate=Decimal("5.00"), hsn_code="190590", is_active=True,
    )
    fg500 = Item(
        sku=f"{tag}-FG500", name="Butter Murukku 500g", item_type=ItemType.FINISHED_GOOD,
        base_unit="pkt", display_unit="pkt", conversion_factor=Decimal("1.0000"),
        gst_rate=Decimal("5.00"), hsn_code="190590", is_active=True,
    )
    db.add_all([flour, oil, spice, pouch200, pouch500, carton, fg200, fg500])
    db.flush()

    bom = Bom(name=f"{tag} Murukku Base", description="Dough recipe", is_active=True)
    db.add(bom)
    db.flush()

    bv = BomVersion(
        bom_id=bom.id, version_number=1, base_yield_weight_g=Decimal("40000.0000"),
        is_active=True,
    )
    db.add(bv)
    db.flush()

    # Standard 200-pkt 200g batch = 40,000g: 40kg flour, 10L oil, 1.2kg spice
    db.add_all([
        BomLine(bom_version_id=bv.id, item_id=flour.id, qty_per_batch=Decimal("40000.0000")),
        BomLine(bom_version_id=bv.id, item_id=oil.id, qty_per_batch=Decimal("10000.0000")),
        BomLine(bom_version_id=bv.id, item_id=spice.id, qty_per_batch=Decimal("1200.0000")),
    ])

    v200 = ProductVariant(
        item_id=fg200.id, bom_id=bom.id, pack_weight_g=Decimal("200.0000"),
        packets_per_carton=Decimal("20.0000"), selling_price=Decimal("50.00"), shelf_life_days=90,
    )
    v500 = ProductVariant(
        item_id=fg500.id, bom_id=bom.id, pack_weight_g=Decimal("500.0000"),
        packets_per_carton=Decimal("12.0000"), selling_price=Decimal("120.00"), shelf_life_days=90,
    )
    db.add_all([v200, v500])
    db.flush()

    # Variant-specific pouch packaging + common carton
    db.add_all([
        PackagingBomLine(
            bom_version_id=bv.id, item_id=pouch200.id,
            product_variant_id=v200.id, qty_per_packet=Decimal("1.0000"),
        ),
        PackagingBomLine(
            bom_version_id=bv.id, item_id=pouch500.id,
            product_variant_id=v500.id, qty_per_packet=Decimal("1.0000"),
        ),
        PackagingBomLine(
            bom_version_id=bv.id, item_id=carton.id,
            product_variant_id=None, qty_per_packet=Decimal("0.0500"),
        ),
    ])

    # Opening stocks: Flour 160kg @42, Oil 30L @130, Spice 5kg @250, Pouches 500 @2, Cartons 30 @25
    record_inward_movement(
        db, item_id=flour.id, qty_base=Decimal("160000.0000"), unit_cost_base=Decimal("0.042000"),
        txn_type="OPENING_BALANCE", created_by=admin_id,
    )
    record_inward_movement(
        db, item_id=oil.id, qty_base=Decimal("30000.0000"), unit_cost_base=Decimal("0.130000"),
        txn_type="OPENING_BALANCE", created_by=admin_id,
    )
    record_inward_movement(
        db, item_id=spice.id, qty_base=Decimal("5000.0000"), unit_cost_base=Decimal("0.250000"),
        txn_type="OPENING_BALANCE", created_by=admin_id,
    )
    record_inward_movement(
        db, item_id=pouch200.id, qty_base=Decimal("500.0000"), unit_cost_base=Decimal("2.000000"),
        txn_type="OPENING_BALANCE", created_by=admin_id,
    )
    record_inward_movement(
        db, item_id=pouch500.id, qty_base=Decimal("500.0000"), unit_cost_base=Decimal("3.000000"),
        txn_type="OPENING_BALANCE", created_by=admin_id,
    )
    record_inward_movement(
        db, item_id=carton.id, qty_base=Decimal("30.0000"), unit_cost_base=Decimal("25.000000"),
        txn_type="OPENING_BALANCE", created_by=admin_id,
    )
    db.commit()

    return {
        "flour": flour, "oil": oil, "spice": spice,
        "pouch200": pouch200, "pouch500": pouch500, "carton": carton,
        "fg200": fg200, "fg500": fg500, "v200": v200, "v500": v500,
    }


def test_production_run_rbac(client: TestClient, demo_tokens: dict):
    """PRODUCTION, ADMIN, OWNER can create/patch runs; AUDITOR and SALESMAN get 403."""
    dummy_payload = {
        "product_variant_id": str(uuid.uuid4()),
        "planned_packets": 200,
        "actual_raw_materials": [],
        "good_output_packets": 188,
        "damaged_pouches": 6,
        "cartons_used": 9,
    }
    assert client.post("/api/production-runs", headers=demo_tokens["SALESMAN"], json=dummy_payload).status_code == 403
    assert client.post("/api/production-runs", headers=demo_tokens["AUDITOR"], json=dummy_payload).status_code == 403
    assert client.get("/api/production-runs", headers=demo_tokens["SALESMAN"]).status_code == 403
    assert client.get("/api/production-runs", headers=demo_tokens["AUDITOR"]).status_code == 200


def test_bom_weight_scaling_200g_vs_500g(client: TestClient, db_session: Session, demo_tokens: dict):
    data = _setup_snack_factory(db_session, f"T8S-{uuid.uuid4().hex[:5]}")

    r200 = client.get(
        f"/api/product-variants/{data['v200'].id}/scaled-bom?planned_packets=200",
        headers=demo_tokens["PRODUCTION"],
    )
    assert r200.status_code == 200, r200.text
    j200 = r200.json()
    assert Decimal(str(j200["scaling_factor"])) == Decimal("1")
    flour200 = next(x for x in j200["ingredients"] if x["sku"].endswith("-FLOUR"))
    assert Decimal(str(flour200["scaled_required_qty_display"])) == Decimal("40")
    pkg200_skus = {p["sku"] for p in j200["packaging"]}
    assert data["pouch200"].sku in pkg200_skus
    assert data["pouch500"].sku not in pkg200_skus

    r500 = client.get(
        f"/api/product-variants/{data['v500'].id}/scaled-bom?planned_packets=200",
        headers=demo_tokens["PRODUCTION"],
    )
    assert r500.status_code == 200, r500.text
    j500 = r500.json()
    assert Decimal(str(j500["scaling_factor"])) == Decimal("2.5")
    flour500 = next(x for x in j500["ingredients"] if x["sku"].endswith("-FLOUR"))
    assert Decimal(str(flour500["scaled_required_qty_display"])) == Decimal("100")
    pkg500_skus = {p["sku"] for p in j500["packaging"]}
    assert data["pouch500"].sku in pkg500_skus
    assert data["pouch200"].sku not in pkg500_skus


def test_production_run_1step_variances_and_fifo_cost(client: TestClient, db_session: Session, demo_tokens: dict):
    data = _setup_snack_factory(db_session, f"T8R-{uuid.uuid4().hex[:5]}")

    payload = {
        "product_variant_id": str(data["v200"].id),
        "planned_packets": 200,
        "good_output_packets": 188,
        "damaged_pouches": 6,
        "cartons_used": 9,
        "scrap_qty_base": "2400.0000",
        "labour_cost": "1200.00",
        "overhead_cost": "600.00",
        "actual_raw_materials": [
            {"item_id": str(data["flour"].id), "actual_qty_display": "40.0"},
            {"item_id": str(data["oil"].id), "actual_qty_display": "10.5"},
            {"item_id": str(data["spice"].id), "actual_qty_display": "1.2"},
        ],
    }
    res = client.post("/api/production-runs", headers=demo_tokens["PRODUCTION"], json=payload)
    assert res.status_code == 201, res.text
    body = res.json()
    assert body["status"] == "COMPLETED"
    assert body["batch_code"]
    assert body["expiry_date"]
    assert body["is_flagged"] is True

    # RM = 40*42 (1680) + 10.5*130 (1365) + 1.2*250 (300) = 3345
    # Pkg = (188+6)*2 (388) + 9*25 (225) = 613; Overheads = 1800 -> Total = 5758; /188 = 30.63
    assert Decimal(str(body["total_batch_cost"])) == Decimal("5758.00")
    assert Decimal(str(body["cost_per_packet"])) == Decimal("30.63")

    v_map = {v["variance_type"]: v for v in body["variances"]}
    assert Decimal(str(v_map["OUTPUT_YIELD"]["variance_pct"])) == Decimal("-6.00")
    assert v_map["OUTPUT_YIELD"]["is_flagged"] is True

    oil_var = next(v for v in body["variances"] if v["item_id"] == str(data["oil"].id))
    assert Decimal(str(oil_var["variance_pct"])) == Decimal("5.00")
    assert oil_var["is_flagged"] is True

    # Cartons: floor(188 / 20) = 9 -> 0% variance -> NOT flagged
    carton_var = v_map["PACKAGING_CARTON"]
    assert Decimal(str(carton_var["variance_pct"])) == Decimal("0.00")
    assert carton_var["is_flagged"] is False

    # Stock ledger check: Pouches = 500 - 188 - 6 = 306; FG = 188
    db_session.expire_all()
    assert get_live_stock(db_session, data["pouch200"].id).qty_base == Decimal("306.0000")
    assert get_live_stock(db_session, data["fg200"].id).qty_base == Decimal("188.0000")


def test_production_run_2step_and_patch_costs(client: TestClient, db_session: Session, demo_tokens: dict):
    data = _setup_snack_factory(db_session, f"T82-{uuid.uuid4().hex[:5]}")

    start_res = client.post(
        "/api/production-runs/start",
        headers=demo_tokens["PRODUCTION"],
        json={
            "product_variant_id": str(data["v200"].id),
            "planned_packets": 200,
            "actual_raw_materials": [
                {"item_id": str(data["flour"].id), "actual_qty_display": "40.0"},
                {"item_id": str(data["oil"].id), "actual_qty_display": "10.0"},
                {"item_id": str(data["spice"].id), "actual_qty_display": "1.2"},
            ],
        },
    )
    assert start_res.status_code == 201, start_res.text
    run_id = start_res.json()["id"]
    assert start_res.json()["status"] == ProductionRunStatus.IN_PROGRESS.value

    # RM issued right away; FG still 0 until completion
    db_session.expire_all()
    assert get_live_stock(db_session, data["flour"].id).qty_base == Decimal("120000.0000")
    assert get_live_stock(db_session, data["fg200"].id).qty_base == Decimal("0.0000")

    comp_res = client.post(
        f"/api/production-runs/{run_id}/complete",
        headers=demo_tokens["PRODUCTION"],
        json={
            "good_output_packets": 200,
            "damaged_pouches": 0,
            "cartons_used": 10,
            "scrap_qty_base": "0.0",
            "labour_cost": "1000.00",
            "overhead_cost": "500.00",
        },
    )
    assert comp_res.status_code == 200, comp_res.text
    comp_body = comp_res.json()
    assert comp_body["status"] == ProductionRunStatus.COMPLETED.value
    old_unit_cost = Decimal(str(comp_body["unit_cost_base"]))

    db_session.expire_all()
    assert get_live_stock(db_session, data["fg200"].id).qty_base == Decimal("200.0000")

    # Patch labour + overhead -> +600 total over 200 packets = +3.000000/pkt
    patch_res = client.patch(
        f"/api/production-runs/{run_id}/costs",
        headers=demo_tokens["ADMIN"],
        json={"labour_cost": "1400.00", "overhead_cost": "700.00"},
    )
    assert patch_res.status_code == 200, patch_res.text
    patched = patch_res.json()
    new_unit_cost = Decimal(str(patched["unit_cost_base"]))
    assert new_unit_cost == old_unit_cost + Decimal("3.000000")

    layer = db_session.scalar(select(FifoCostLayer).where(FifoCostLayer.batch_code == comp_body["batch_code"]))
    assert layer is not None
    assert Decimal(str(layer.unit_cost_base)) == new_unit_cost


def test_production_run_idempotency_replay(client: TestClient, db_session: Session, demo_tokens: dict):
    data = _setup_snack_factory(db_session, f"T8I-{uuid.uuid4().hex[:5]}")
    idem_key = f"prod-idem-{uuid.uuid4()}"

    payload = {
        "product_variant_id": str(data["v200"].id),
        "planned_packets": 100,
        "good_output_packets": 100,
        "damaged_pouches": 0,
        "cartons_used": 5,
        "labour_cost": "500.00",
        "overhead_cost": "250.00",
        "actual_raw_materials": [
            {"item_id": str(data["flour"].id), "actual_qty_display": "20.0"},
            {"item_id": str(data["oil"].id), "actual_qty_display": "5.0"},
            {"item_id": str(data["spice"].id), "actual_qty_display": "0.6"},
        ],
    }
    headers = {**demo_tokens["PRODUCTION"], "Idempotency-Key": idem_key}
    r1 = client.post("/api/production-runs", headers=headers, json=payload)
    r2 = client.post("/api/production-runs", headers=headers, json=payload)
    assert r1.status_code == 201
    assert r2.status_code == 201
    assert r1.json()["id"] == r2.json()["id"]

    db_session.expire_all()
    assert get_live_stock(db_session, data["fg200"].id).qty_base == Decimal("100.0000")
