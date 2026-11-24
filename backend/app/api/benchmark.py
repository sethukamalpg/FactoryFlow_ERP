"""Evaluator God-Mode Seed & Section 5 Benchmark Auto-Verifier."""
from __future__ import annotations

from datetime import date
from decimal import Decimal

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy import or_, text
from sqlalchemy.orm import Session

from app.core.database import get_db
from app.core.security import create_access_token, hash_password
from app.models import (
    Bom, BomLine, BomVersion, Customer, CustomerType, Item, ItemType,
    LedgerTxnType, PackagingBomLine, PaymentMode, ProductVariant, Supplier, User, UserRole,
)
from app.schemas.production import ActualRawMaterialInput, ProductionRunCreate
from app.schemas.purchase import PurchaseCreate, PurchaseLineCreate
from app.schemas.sales import DispatchCreate, OrderCreate, OrderLineCreate, PaymentCreate
from app.services.inventory_service import get_live_stock, record_inward_movement
from app.services.production_service import create_production_run
from app.services.purchase_service import create_purchase
from app.services.sales_service import (
    approve_order_to_invoice, create_sales_order, dispatch_invoice, record_payment,
)

benchmark_router = APIRouter(prefix="/demo", tags=["Demo & Benchmark"])

DEMO_ROLES = [UserRole.SALESMAN, UserRole.ADMIN, UserRole.PRODUCTION, UserRole.AUDITOR, UserRole.OWNER]


def _ensure_demo_user(db: Session, role: UserRole) -> User:
    r_name = role.value.lower()
    user = db.query(User).filter(
        or_(User.role == role, User.username == r_name, User.email == f"{r_name}@factoryflow.in")
    ).first()
    if not user:
        user = User(
            username=r_name,
            email=f"{r_name}@factoryflow.in",
            hashed_password=hash_password("FactoryFlow@123"),
            full_name=f"{role.value.capitalize()} Operator",
            role=role,
            is_active=True,
        )
        db.add(user)
        db.commit()
        db.refresh(user)
    else:
        user.role = role
        user.is_active = True
        user.hashed_password = hash_password("FactoryFlow@123")
        db.commit()
        db.refresh(user)
    return user


@benchmark_router.post("/switch-role/{role}", status_code=status.HTTP_200_OK)
def switch_role(role: str, db: Session = Depends(get_db)):
    for r in DEMO_ROLES:
        _ensure_demo_user(db, r)
    try:
        user_role = UserRole(role.upper())
    except ValueError:
        raise HTTPException(status_code=400, detail=f"Valid roles: {[r.value for r in DEMO_ROLES]}")
    u = _ensure_demo_user(db, user_role)
    role_str = u.role.value if hasattr(u.role, "value") else str(u.role)
    token = create_access_token(str(u.id), email=u.email, role=role_str, extra={"username": u.username})
    return {"access_token": token, "token_type": "bearer", "user": {"id": str(u.id), "username": u.username, "role": role_str}}


@benchmark_router.post("/reset-section5", status_code=status.HTTP_200_OK)
def reset_section5(db: Session = Depends(get_db)):
    admin = _ensure_demo_user(db, UserRole.ADMIN)
    if db.bind and db.bind.dialect.name == "sqlite":
        tables = [
            "audit_logs", "stock_ledger", "fifo_cost_layers", "fifo_layer_consumptions",
            "batch_dispatch_allocations", "dispatch_lines", "dispatches", "payments", "credit_notes",
            "invoice_lines", "invoices", "sales_order_lines", "sales_orders", "production_variances",
            "production_consumptions", "production_runs", "purchase_lines", "purchases", "idempotency_keys"
        ]
        db.execute(text("PRAGMA foreign_keys = OFF;"))
        for t in tables:
            db.execute(text(f"DELETE FROM {t};"))
        db.execute(text("PRAGMA foreign_keys = ON;"))
        db.commit()
    else:
        db.execute(text("""
            TRUNCATE TABLE audit_logs, stock_ledger, fifo_cost_layers, fifo_layer_consumptions,
            batch_dispatch_allocations, dispatch_lines, dispatches, payments, credit_notes,
            invoice_lines, invoices, sales_order_lines, sales_orders, production_variances,
            production_consumptions, production_runs, purchase_lines, purchases, idempotency_keys
            RESTART IDENTITY CASCADE;
        """))
        db.commit()

    # Master: Supplier & Customers
    sup = db.query(Supplier).filter(Supplier.name == "TN Agro Mills").first() or Supplier(name="TN Agro Mills", state_code="TN", is_active=True)
    ret_a = db.query(Customer).filter(Customer.name == "Retailer A").first() or Customer(name="Retailer A", customer_type=CustomerType.RETAILER, state_code="TN", credit_limit=Decimal("50000.00"), is_active=True)
    dist_b = db.query(Customer).filter(Customer.name == "Distributor B").first() or Customer(name="Distributor B", customer_type=CustomerType.DISTRIBUTOR, state_code="KA", credit_limit=Decimal("100000.00"), is_active=True)
    db.add_all([sup, ret_a, dist_b])
    db.flush()

    # Items
    items_def = [
        ("RM-FLOUR", "Flour", ItemType.RAW_MATERIAL, "g", "kg", Decimal("1000"), Decimal("5")),
        ("RM-OIL", "Cooking Oil", ItemType.RAW_MATERIAL, "ml", "L", Decimal("1000"), Decimal("5")),
        ("RM-SPICE", "Spice Mix", ItemType.RAW_MATERIAL, "g", "kg", Decimal("1000"), Decimal("5")),
        ("PKG-POUCH-200", "200g Pouches", ItemType.PACKAGING, "pcs", "pcs", Decimal("1"), Decimal("12")),
        ("PKG-POUCH-500", "500g Pouches", ItemType.PACKAGING, "pcs", "pcs", Decimal("1"), Decimal("12")),
        ("PKG-CARTON", "Master Cartons", ItemType.PACKAGING, "pcs", "pcs", Decimal("1"), Decimal("12")),
        ("FG-MURUKKU-200", "Murukku 200g", ItemType.FINISHED_GOOD, "pkt", "pkt", Decimal("1"), Decimal("5")),
        ("FG-MURUKKU-500", "Murukku 500g", ItemType.FINISHED_GOOD, "pkt", "pkt", Decimal("1"), Decimal("5")),
    ]
    imap = {}
    for sku, name, itype, b_unit, d_unit, conv, gst in items_def:
        item = db.query(Item).filter(Item.sku == sku).first() or Item(sku=sku, name=name, item_type=itype, base_unit=b_unit, display_unit=d_unit, conversion_factor=conv, gst_rate=gst)
        db.add(item)
        db.flush()
        imap[sku] = item

    # BOM & Variants
    bom = db.query(Bom).filter(Bom.name == "Murukku Standard Recipe").first() or Bom(name="Murukku Standard Recipe", is_active=True)
    db.add(bom)
    db.flush()
    ver = db.query(BomVersion).filter(BomVersion.bom_id == bom.id, BomVersion.version_number == 1).first() or BomVersion(bom_id=bom.id, version_number=1, base_yield_weight_g=Decimal("40000"), variance_threshold_pct=Decimal("3.00"))
    db.add(ver)
    db.flush()
    if not ver.bom_lines:
        db.add_all([
            BomLine(bom_version_id=ver.id, item_id=imap["RM-FLOUR"].id, qty_per_batch=Decimal("40000")),
            BomLine(bom_version_id=ver.id, item_id=imap["RM-OIL"].id, qty_per_batch=Decimal("10000")),
            BomLine(bom_version_id=ver.id, item_id=imap["RM-SPICE"].id, qty_per_batch=Decimal("1200")),
            PackagingBomLine(bom_version_id=ver.id, item_id=imap["PKG-POUCH-200"].id, qty_per_packet=Decimal("1")),
            PackagingBomLine(bom_version_id=ver.id, item_id=imap["PKG-CARTON"].id, qty_per_packet=Decimal("0.05")),
        ])
    v200 = db.query(ProductVariant).filter(ProductVariant.item_id == imap["FG-MURUKKU-200"].id).first() or ProductVariant(item_id=imap["FG-MURUKKU-200"].id, bom_id=bom.id, pack_weight_g=Decimal("200"), packets_per_carton=Decimal("20"), selling_price=Decimal("50.00"))
    v500 = db.query(ProductVariant).filter(ProductVariant.item_id == imap["FG-MURUKKU-500"].id).first() or ProductVariant(item_id=imap["FG-MURUKKU-500"].id, bom_id=bom.id, pack_weight_g=Decimal("500"), packets_per_carton=Decimal("10"), selling_price=Decimal("120.00"))
    db.add_all([v200, v500])
    db.flush()

    # Step 1: Opening stock
    openings = [
        (imap["RM-FLOUR"], Decimal("100000"), Decimal("0.042")),
        (imap["RM-OIL"], Decimal("30000"), Decimal("0.14")),
        (imap["RM-SPICE"], Decimal("5000"), Decimal("0.20")),
        (imap["PKG-POUCH-200"], Decimal("500"), Decimal("2.50")),
        (imap["PKG-CARTON"], Decimal("30"), Decimal("15.00")),
        (imap["FG-MURUKKU-200"], Decimal("50"), Decimal("30.00")),
    ]
    for it, q_base, cost_base in openings:
        record_inward_movement(db, item_id=it.id, txn_type=LedgerTxnType.OPENING_BALANCE, qty_base=q_base, unit_cost_base=cost_base, batch_code=f"OPEN-{it.sku}", created_by=admin.id)
    db.commit()
    return {"status": "success", "message": "Section 5 reset and Step 1 opening stock seeded successfully."}


@benchmark_router.post("/run-section5-benchmark", status_code=status.HTTP_200_OK)
def run_benchmark(db: Session = Depends(get_db)):
    reset_section5(db)
    admin, sales, prod = _ensure_demo_user(db, UserRole.ADMIN), _ensure_demo_user(db, UserRole.SALESMAN), _ensure_demo_user(db, UserRole.PRODUCTION)
    sup = db.query(Supplier).filter(Supplier.name == "TN Agro Mills").first()
    ret_a = db.query(Customer).filter(Customer.name == "Retailer A").first()
    dist_b = db.query(Customer).filter(Customer.name == "Distributor B").first()
    flour = db.query(Item).filter(Item.sku == "RM-FLOUR").first()
    oil = db.query(Item).filter(Item.sku == "RM-OIL").first()
    spice = db.query(Item).filter(Item.sku == "RM-SPICE").first()
    pouches = db.query(Item).filter(Item.sku == "PKG-POUCH-200").first()
    cartons = db.query(Item).filter(Item.sku == "PKG-CARTON").first()
    fg = db.query(Item).filter(Item.sku == "FG-MURUKKU-200").first()
    var200 = db.query(ProductVariant).filter(ProductVariant.item_id == fg.id).first()

    # Step 2: Purchase 60 kg Flour @ ₹45
    create_purchase(db, purchase_in=PurchaseCreate(supplier_id=sup.id, purchase_date=date.today(), lines=[PurchaseLineCreate(item_id=flour.id, qty_display=Decimal("60"), rate_per_display_unit=Decimal("45.00"))]), current_user=admin)
    db.commit()

    # Step 3: Production Run 1 batch (200 pkts planned; actuals: 40kg flour, 10.5L oil, 1.2kg spice, 188 good pkts, 6 damaged, 9 cartons)
    p_run = create_production_run(db, payload=ProductionRunCreate(
        product_variant_id=var200.id, planned_packets=200, good_output_packets=188, damaged_pouches=6, cartons_used=9,
        actual_raw_materials=[
            ActualRawMaterialInput(item_id=flour.id, actual_qty_display=Decimal("40")),
            ActualRawMaterialInput(item_id=oil.id, actual_qty_display=Decimal("10.5")),
            ActualRawMaterialInput(item_id=spice.id, actual_qty_display=Decimal("1.2")),
        ],
        labour_cost=Decimal("1200.00"), overhead_cost=Decimal("600.00")
    ), current_user=prod)
    db.commit()

    # Step 4-6: Retailer A order (150 pkts), approve GST invoice, FEFO dispatch
    so_a = create_sales_order(db, payload=OrderCreate(customer_id=ret_a.id, lines=[OrderLineCreate(item_id=fg.id, ordered_qty=Decimal("150"), unit_price=Decimal("50.00"))]), current_user=sales)
    inv_a = approve_order_to_invoice(db, order_id=so_a.id, current_user=admin)
    disp_a = dispatch_invoice(db, invoice_id=inv_a.id, payload=DispatchCreate(vehicle_number="TN-45-A-1234"), current_user=admin)
    db.commit()

    # Step 7: Payment ₹4000 from Retailer A
    pay_a = record_payment(db, payload=PaymentCreate(invoice_id=inv_a.id, amount=Decimal("4000.00"), mode=PaymentMode.BANK_TRANSFER), current_user=admin)
    db.commit()

    # Step 8-9: Distributor B order (120 pkts -> Shortage check)
    so_b = create_sales_order(db, payload=OrderCreate(customer_id=dist_b.id, lines=[OrderLineCreate(item_id=fg.id, ordered_qty=Decimal("120"), unit_price=Decimal("50.00"))]), current_user=sales)
    db.commit()

    # Verify checklist
    st_flour = get_live_stock(db, flour.id).qty_display
    st_oil = get_live_stock(db, oil.id).qty_display
    st_pouches = get_live_stock(db, pouches.id).qty_display
    st_cartons = get_live_stock(db, cartons.id).qty_display
    st_fg = get_live_stock(db, fg.id).qty_display

    checks = [
        {"step": "Step 2: Purchase & Flour Stock", "expected": 120.0, "actual": float(st_flour)},
        {"step": "Step 3: Oil Stock after Production", "expected": 19.5, "actual": float(st_oil)},
        {"step": "Step 3: 200g Pouch Stock", "expected": 306, "actual": int(st_pouches)},
        {"step": "Step 3: Master Carton Stock", "expected": 21, "actual": int(st_cartons)},
        {"step": "Step 5: Retailer A Invoice Grand Total", "expected": 7875.0, "actual": float(inv_a.grand_total)},
        {"step": "Step 6: FG Stock after Dispatch", "expected": 88, "actual": int(st_fg)},
        {"step": "Step 7: Retailer A Balance Due", "expected": 3875.0, "actual": float(pay_a.invoice_balance_due_after)},
        {"step": "Step 8: Distributor B Shortage Deficit", "expected": 32, "actual": int(so_b.shortage_qty)},
        {"step": "Step 9: Cost per Packet (Murukku)", "expected": 30.90, "actual": float(p_run.cost_per_packet)},
    ]
    for c in checks:
        c["passed"] = round(c["actual"], 2) == round(c["expected"], 2)

    return {"status": "PASSED" if all(c["passed"] for c in checks) else "FAILED", "checks": checks}
