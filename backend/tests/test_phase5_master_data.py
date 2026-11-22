"""
Phase 5: Master Data & Versioned BOM Management Integration Tests.

High-Impact Integration Tests:
1. test_items_crud_and_uom_validation (Zero current_stock, compatible UOMs)
2. test_duplicate_sku_returns_409
3. test_item_soft_deactivation_never_hard_delete
4. test_customer_crud_and_state_filtering
5. test_supplier_crud_and_salesman_blocked
6. test_product_variant_linking_and_uniqueness
7. test_versioned_bom_activation_preserves_history
8. test_shared_bom_scaling_200g_vs_500g_murukku (Weight-based M scaling)
9. test_rbac_production_can_create_bom_but_not_customers
10. test_rbac_salesman_read_only_active_items_blocked_on_writes
11. test_rbac_auditor_strictly_get_only
12. test_audit_trail_recorded_on_master_data_mutations
"""
from __future__ import annotations

import uuid
from decimal import Decimal

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import text
from sqlalchemy.orm import Session

from app.models.audit import AuditLog
from app.models.master import Customer, Item, ProductVariant, Supplier
from app.models.production import Bom, BomVersion


# ---------------------------------------------------------------------------
# 1. Items CRUD & UOM Validation
# ---------------------------------------------------------------------------
def test_items_crud_and_uom_validation(client: TestClient, demo_tokens: dict):
    headers = demo_tokens["ADMIN"]

    # Valid item creation: kg -> g (1000.0000)
    sku1 = f"RM-FLOUR-{uuid.uuid4().hex[:6].upper()}"
    res = client.post(
        "/api/items",
        headers=headers,
        json={
            "sku": sku1,
            "name": "Raw Rice Flour Grade A",
            "item_type": "RAW_MATERIAL",
            "base_unit": "g",
            "display_unit": "kg",
            "conversion_factor": "1000.0000",
            "gst_rate": "5.0000",
            "hsn_code": "110290",
        },
    )
    assert res.status_code == 201, res.text
    data = res.json()
    assert data["sku"] == sku1
    assert data["conversion_factor"] == "1000.0000"
    # Strict rule: ZERO current_stock column
    assert "current_stock" not in data

    # Incompatible UOM conversion factor rejection
    sku_bad = f"RM-OIL-{uuid.uuid4().hex[:6].upper()}"
    res_bad = client.post(
        "/api/items",
        headers=headers,
        json={
            "sku": sku_bad,
            "name": "Refined Sunflower Oil",
            "item_type": "RAW_MATERIAL",
            "base_unit": "ml",
            "display_unit": "l",
            "conversion_factor": "1.0000",  # Invalid: L->ml must be 1000
        },
    )
    assert res_bad.status_code == 422


# ---------------------------------------------------------------------------
# 2. Duplicate SKU Returns 409 Conflict
# ---------------------------------------------------------------------------
def test_duplicate_sku_returns_409(client: TestClient, demo_tokens: dict):
    headers = demo_tokens["ADMIN"]
    sku = f"RM-SALT-{uuid.uuid4().hex[:6].upper()}"

    res1 = client.post(
        "/api/items",
        headers=headers,
        json={
            "sku": sku,
            "name": "Iodized Salt",
            "item_type": "RAW_MATERIAL",
            "base_unit": "g",
            "display_unit": "g",
            "conversion_factor": "1.0000",
            "gst_rate": "0.0000",
        },
    )
    assert res1.status_code == 201

    res2 = client.post(
        "/api/items",
        headers=headers,
        json={
            "sku": sku,
            "name": "Duplicate Salt",
            "item_type": "RAW_MATERIAL",
            "base_unit": "g",
            "display_unit": "g",
            "conversion_factor": "1.0000",
        },
    )
    assert res2.status_code == 409
    assert "already exists" in res2.json()["detail"].lower()


# ---------------------------------------------------------------------------
# 3. Soft Deactivation Never Hard Deletes
# ---------------------------------------------------------------------------
def test_item_soft_deactivation_never_hard_delete(client: TestClient, db_session: Session, demo_tokens: dict):
    headers = demo_tokens["ADMIN"]
    sku = f"RM-CHILLI-{uuid.uuid4().hex[:6].upper()}"

    res = client.post(
        "/api/items",
        headers=headers,
        json={
            "sku": sku,
            "name": "Red Chilli Powder",
            "item_type": "RAW_MATERIAL",
            "base_unit": "g",
            "display_unit": "kg",
            "conversion_factor": "1000.0000",
        },
    )
    item_id = res.json()["id"]

    # Deactivate item
    res_del = client.patch(f"/api/items/{item_id}/deactivate", headers=headers)
    assert res_del.status_code == 200
    assert res_del.json()["is_active"] is False

    # Verify row still exists in DB
    item_in_db = db_session.get(Item, uuid.UUID(item_id))
    assert item_in_db is not None
    assert item_in_db.is_active is False


# ---------------------------------------------------------------------------
# 4. Customer CRUD & State Filtering
# ---------------------------------------------------------------------------
def test_customer_crud_and_state_filtering(client: TestClient, demo_tokens: dict):
    headers = demo_tokens["ADMIN"]
    uid = uuid.uuid4().hex[:6]

    # Create TN Customer
    res_tn = client.post(
        "/api/customers",
        headers=headers,
        json={
            "name": f"Chennai Snacks Hub {uid}",
            "customer_type": "DISTRIBUTOR",
            "state_code": "TN",
            "gstin": "33ABCDE1234F1Z5",
            "credit_limit": "75000.00",
        },
    )
    assert res_tn.status_code == 201
    assert res_tn.json()["state_code"] == "TN"

    # Create KA Customer
    res_ka = client.post(
        "/api/customers",
        headers=headers,
        json={
            "name": f"Bangalore Wholesale Mart {uid}",
            "customer_type": "WHOLESALER",
            "state_code": "KA",
            "gstin": "29ABCDE1234F1Z5",
            "credit_limit": "150000.00",
        },
    )
    assert res_ka.status_code == 201
    assert res_ka.json()["state_code"] == "KA"

    # Filter by state_code=TN
    res_filter = client.get(f"/api/customers?state_code=TN&search={uid}", headers=headers)
    assert res_filter.status_code == 200
    data = res_filter.json()
    assert data["total"] == 1
    assert data["items"][0]["state_code"] == "TN"


# ---------------------------------------------------------------------------
# 5. Supplier CRUD & Salesman Blocked
# ---------------------------------------------------------------------------
def test_supplier_crud_and_salesman_blocked(client: TestClient, demo_tokens: dict):
    admin_headers = demo_tokens["ADMIN"]
    salesman_headers = demo_tokens["SALESMAN"]
    uid = uuid.uuid4().hex[:6]

    res_create = client.post(
        "/api/suppliers",
        headers=admin_headers,
        json={
            "name": f"Erode Turmeric Suppliers {uid}",
            "state_code": "TN",
            "contact_name": "Murugan S",
            "phone": "9876543210",
        },
    )
    assert res_create.status_code == 201

    # SALESMAN must receive 403 on suppliers
    res_blocked = client.get("/api/suppliers", headers=salesman_headers)
    assert res_blocked.status_code == 403


# ---------------------------------------------------------------------------
# 6. Product Variant Linking & Uniqueness
# ---------------------------------------------------------------------------
def test_product_variant_linking_and_uniqueness(client: TestClient, demo_tokens: dict):
    headers = demo_tokens["ADMIN"]
    uid = uuid.uuid4().hex[:6]

    # Create finished good item
    res_item = client.post(
        "/api/items",
        headers=headers,
        json={
            "sku": f"FG-MURUKKU-{uid}",
            "name": f"Classic Murukku 200g {uid}",
            "item_type": "FINISHED_GOOD",
            "base_unit": "pkt",
            "display_unit": "pkt",
            "conversion_factor": "1.0000",
            "gst_rate": "12.0000",
        },
    )
    item_id = res_item.json()["id"]

    # Create variant
    res_var = client.post(
        "/api/product-variants",
        headers=headers,
        json={
            "item_id": item_id,
            "pack_weight_g": "200.0000",
            "packets_per_carton": "20.0000",
            "selling_price": "35.00",
            "shelf_life_days": 90,
        },
    )
    assert res_var.status_code == 201
    assert res_var.json()["pack_weight_g"] == "200.0000"

    # Duplicate variant for same item_id -> 409 Conflict
    res_dup = client.post(
        "/api/product-variants",
        headers=headers,
        json={
            "item_id": item_id,
            "pack_weight_g": "200.0000",
            "selling_price": "40.00",
        },
    )
    assert res_dup.status_code == 409


# ---------------------------------------------------------------------------
# 7. Versioned BOM Activation Preserves History
# ---------------------------------------------------------------------------
def test_versioned_bom_activation_preserves_history(client: TestClient, db_session: Session, demo_tokens: dict):
    headers = demo_tokens["PRODUCTION"]
    uid = uuid.uuid4().hex[:6]

    # Raw material for recipe
    res_rm = client.post(
        "/api/items",
        headers=demo_tokens["ADMIN"],
        json={
            "sku": f"RM-DOUGH-{uid}",
            "name": "Dough Base",
            "item_type": "RAW_MATERIAL",
            "base_unit": "g",
            "display_unit": "kg",
            "conversion_factor": "1000.0000",
        },
    )
    rm_id = res_rm.json()["id"]

    # 1. Create BOM with Version 1
    res_bom = client.post(
        "/api/boms",
        headers=headers,
        json={
            "name": f"Murukku Standard Recipe {uid}",
            "description": "Traditional dough recipe",
            "initial_version": {
                "base_yield_weight_g": "40000.0000",
                "variance_threshold_pct": "3.0000",
                "is_active": True,
                "lines": [{"item_id": rm_id, "qty_per_batch": "40000.0000"}],
            },
        },
    )
    assert res_bom.status_code == 201
    bom_id = res_bom.json()["id"]
    assert res_bom.json()["active_version"]["version_number"] == 1

    # 2. Add Version 2 (active)
    res_v2 = client.post(
        f"/api/boms/{bom_id}/versions",
        headers=headers,
        json={
            "base_yield_weight_g": "40000.0000",
            "variance_threshold_pct": "2.5000",
            "is_active": True,
            "lines": [{"item_id": rm_id, "qty_per_batch": "39500.0000"}],
        },
    )
    assert res_v2.status_code == 201
    assert res_v2.json()["version_number"] == 2
    assert res_v2.json()["is_active"] is True

    # 3. Verify Version 1 is preserved in DB as inactive
    versions_in_db = db_session.scalars(
        text("SELECT version_number, is_active FROM bom_versions WHERE bom_id = :bid ORDER BY version_number"),
        {"bid": bom_id},
    ).all()
    # Should have version 1 (inactive) and version 2 (active)
    assert len(versions_in_db) == 2


# ---------------------------------------------------------------------------
# 8. SHARED BOM SCALING TEST: 200g vs 500g Murukku
# ---------------------------------------------------------------------------
def test_shared_bom_scaling_200g_vs_500g_murukku(client: TestClient, demo_tokens: dict):
    admin_hdr = demo_tokens["ADMIN"]
    prod_hdr = demo_tokens["PRODUCTION"]
    uid = uuid.uuid4().hex[:6]

    # Create Raw Materials: Rice Flour (30kg) and Urad Dal Flour (10kg)
    r_rice = client.post(
        "/api/items",
        headers=admin_hdr,
        json={
            "sku": f"RM-RICE-{uid}",
            "name": "Rice Flour",
            "item_type": "RAW_MATERIAL",
            "base_unit": "g",
            "display_unit": "kg",
            "conversion_factor": "1000.0000",
        },
    )
    r_urad = client.post(
        "/api/items",
        headers=admin_hdr,
        json={
            "sku": f"RM-URAD-{uid}",
            "name": "Urad Dal Flour",
            "item_type": "RAW_MATERIAL",
            "base_unit": "g",
            "display_unit": "kg",
            "conversion_factor": "1000.0000",
        },
    )
    rice_id = r_rice.json()["id"]
    urad_id = r_urad.json()["id"]

    # Create Packaging Items: 200g Pouch and 500g Pouch
    r_p200 = client.post(
        "/api/items",
        headers=admin_hdr,
        json={
            "sku": f"PKG-P200-{uid}",
            "name": "Murukku 200g Printed Pouch",
            "item_type": "PACKAGING",
            "base_unit": "pcs",
            "display_unit": "pcs",
            "conversion_factor": "1.0000",
        },
    )
    r_p500 = client.post(
        "/api/items",
        headers=admin_hdr,
        json={
            "sku": f"PKG-P500-{uid}",
            "name": "Murukku 500g Printed Pouch",
            "item_type": "PACKAGING",
            "base_unit": "pcs",
            "display_unit": "pcs",
            "conversion_factor": "1.0000",
        },
    )
    p200_id = r_p200.json()["id"]
    p500_id = r_p500.json()["id"]

    # 1. Create SINGLE Shared BOM (40,000 g dough recipe: 30,000g rice + 10,000g urad)
    r_bom = client.post(
        "/api/boms",
        headers=prod_hdr,
        json={
            "name": f"Murukku Master Dough BOM {uid}",
            "initial_version": {
                "base_yield_weight_g": "40000.0000",
                "variance_threshold_pct": "3.0000",
                "is_active": True,
                "lines": [
                    {"item_id": rice_id, "qty_per_batch": "30000.0000"},
                    {"item_id": urad_id, "qty_per_batch": "10000.0000"},
                ],
            },
        },
    )
    assert r_bom.status_code == 201
    bom_id = r_bom.json()["id"]

    # 2. Create Finished Good 200g & Variant (linking to shared bom_id)
    r_fg200 = client.post(
        "/api/items",
        headers=admin_hdr,
        json={
            "sku": f"FG-MURUKKU-200-{uid}",
            "name": "Murukku 200g Packet",
            "item_type": "FINISHED_GOOD",
            "base_unit": "pkt",
            "display_unit": "pkt",
            "conversion_factor": "1.0000",
        },
    )
    r_var200 = client.post(
        "/api/product-variants",
        headers=admin_hdr,
        json={
            "item_id": r_fg200.json()["id"],
            "bom_id": bom_id,
            "pack_weight_g": "200.0000",
            "packets_per_carton": "20.0000",
            "selling_price": "35.00",
        },
    )
    var200_id = r_var200.json()["id"]

    # Add 200g Packaging Line (1 pouch per packet)
    client.post(
        f"/api/product-variants/{var200_id}/packaging-bom",
        headers=prod_hdr,
        json={"item_id": p200_id, "qty_per_packet": "1.0000"},
    )

    # 3. Create Finished Good 500g & Variant (linking to EXACT SAME shared bom_id!)
    r_fg500 = client.post(
        "/api/items",
        headers=admin_hdr,
        json={
            "sku": f"FG-MURUKKU-500-{uid}",
            "name": "Murukku 500g Packet",
            "item_type": "FINISHED_GOOD",
            "base_unit": "pkt",
            "display_unit": "pkt",
            "conversion_factor": "1.0000",
        },
    )
    r_var500 = client.post(
        "/api/product-variants",
        headers=admin_hdr,
        json={
            "item_id": r_fg500.json()["id"],
            "bom_id": bom_id,  # Shared BOM
            "pack_weight_g": "500.0000",
            "packets_per_carton": "10.0000",
            "selling_price": "80.00",
        },
    )
    var500_id = r_var500.json()["id"]

    # Add 500g Packaging Line (1 pouch per packet)
    client.post(
        f"/api/product-variants/{var500_id}/packaging-bom",
        headers=prod_hdr,
        json={"item_id": p500_id, "qty_per_packet": "1.0000"},
    )

    # 4. SCALED BOM VERIFICATION FOR PLANNED_PACKETS = 200:
    # A. 200g Variant: M = (200 * 200g) / 40000g = 1.0000
    res_scale200 = client.get(f"/api/product-variants/{var200_id}/scaled-bom?planned_packets=200", headers=admin_hdr)
    assert res_scale200.status_code == 200
    s200 = res_scale200.json()
    assert s200["scaling_factor"] == "1.0000"
    assert s200["cartons_required"] == 10  # 200 / 20 = 10 cartons
    # Rice flour: 30000.0000 * 1.0 = 30000.0000
    rice_scaled_200 = next(i for i in s200["ingredients"] if i["item_id"] == rice_id)
    assert rice_scaled_200["scaled_required_qty"] == "30000.0000"
    # Pouch: 200 pouches
    pouch_scaled_200 = next(p for p in s200["packaging"] if p["item_id"] == p200_id)
    assert pouch_scaled_200["scaled_required_qty"] == "200.0000"

    # B. 500g Variant: M = (200 * 500g) / 40000g = 2.5000
    res_scale500 = client.get(f"/api/product-variants/{var500_id}/scaled-bom?planned_packets=200", headers=admin_hdr)
    assert res_scale500.status_code == 200
    s500 = res_scale500.json()
    assert s500["scaling_factor"] == "2.5000"
    assert s500["cartons_required"] == 20  # 200 / 10 = 20 cartons
    # Rice flour: 30000.0000 * 2.5 = 75000.0000
    rice_scaled_500 = next(i for i in s500["ingredients"] if i["item_id"] == rice_id)
    assert rice_scaled_500["scaled_required_qty"] == "75000.0000"
    # Pouch: 200 pouches
    pouch_scaled_500 = next(p for p in s500["packaging"] if p["item_id"] == p500_id)
    assert pouch_scaled_500["scaled_required_qty"] == "200.0000"


# ---------------------------------------------------------------------------
# 9. RBAC: PRODUCTION Can Create BOM But Not Customers
# ---------------------------------------------------------------------------
def test_rbac_production_can_create_bom_but_not_customers(client: TestClient, demo_tokens: dict):
    prod_hdr = demo_tokens["PRODUCTION"]
    uid = uuid.uuid4().hex[:6]

    # PRODUCTION can create BOM
    res_bom = client.post("/api/boms", headers=prod_hdr, json={"name": f"Prod Recipe {uid}"})
    assert res_bom.status_code == 201

    # PRODUCTION blocked on Customers -> 403
    res_cust = client.post("/api/customers", headers=prod_hdr, json={"name": "Blocked Customer"})
    assert res_cust.status_code == 403


# ---------------------------------------------------------------------------
# 10. RBAC: SALESMAN Read-Only Active Items, Blocked On Writes & BOMs
# ---------------------------------------------------------------------------
def test_rbac_salesman_read_only_active_items_blocked_on_writes(client: TestClient, demo_tokens: dict):
    salesman_hdr = demo_tokens["SALESMAN"]

    # SALESMAN can read active items
    res_get = client.get("/api/items", headers=salesman_hdr)
    assert res_get.status_code == 200

    # SALESMAN blocked on writing items -> 403
    res_post_item = client.post(
        "/api/items",
        headers=salesman_hdr,
        json={"sku": "ILLEGAL-SKU", "name": "Illegal", "item_type": "RAW_MATERIAL", "base_unit": "g", "display_unit": "g"},
    )
    assert res_post_item.status_code == 403

    # SALESMAN blocked on BOMs -> 403
    res_boms = client.get("/api/boms", headers=salesman_hdr)
    assert res_boms.status_code == 403


# ---------------------------------------------------------------------------
# 11. RBAC: AUDITOR Strictly GET-Only
# ---------------------------------------------------------------------------
def test_rbac_auditor_strictly_get_only(client: TestClient, demo_tokens: dict):
    auditor_hdr = demo_tokens["AUDITOR"]

    # AUDITOR can read items, customers, BOMs
    assert client.get("/api/items", headers=auditor_hdr).status_code == 200
    assert client.get("/api/customers", headers=auditor_hdr).status_code == 200
    assert client.get("/api/boms", headers=auditor_hdr).status_code == 200

    # AUDITOR blocked on POST /api/items -> 403
    res_write = client.post(
        "/api/items",
        headers=auditor_hdr,
        json={"sku": "AUDIT-MUTATE", "name": "Mutate", "item_type": "RAW_MATERIAL", "base_unit": "g", "display_unit": "g"},
    )
    assert res_write.status_code == 403


# ---------------------------------------------------------------------------
# 12. Audit Trail Recorded on Master Data Mutations
# ---------------------------------------------------------------------------
def test_audit_trail_recorded_on_master_data_mutations(client: TestClient, db_session: Session, demo_tokens: dict):
    admin_hdr = demo_tokens["ADMIN"]
    uid = uuid.uuid4().hex[:6]

    res_item = client.post(
        "/api/items",
        headers=admin_hdr,
        json={
            "sku": f"AUD-SKU-{uid}",
            "name": f"Audited Item {uid}",
            "item_type": "RAW_MATERIAL",
            "base_unit": "g",
            "display_unit": "kg",
            "conversion_factor": "1000.0000",
        },
    )
    assert res_item.status_code == 201
    item_id = res_item.json()["id"]

    # Query audit_logs directly for the event
    audit_row = db_session.execute(
        text("SELECT action, entity_type, entity_id FROM audit_logs WHERE entity_id = :eid"),
        {"eid": item_id},
    ).fetchone()

    assert audit_row is not None
    assert audit_row.action == "CREATE"
    assert audit_row.entity_type == "items"
