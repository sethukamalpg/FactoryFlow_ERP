"""Evaluator Demo Seed & Section 5 Benchmark Auto-Verifier."""
from __future__ import annotations

from datetime import date
from decimal import Decimal

from fastapi import APIRouter, Depends, HTTPException, Request, status
from sqlalchemy import or_, text
from sqlalchemy.orm import Session

from app.core.config import settings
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


def _guard_demo_endpoint(request: Request, require_admin_in_prod: bool = False, db: Session | None = None) -> None:
    """Prevent anonymous role switching or benchmark DB resets in production."""
    if settings.ENVIRONMENT.lower() == "production":
        if not require_admin_in_prod:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Demo role switching is disabled in production.",
            )
        auth_header = request.headers.get("Authorization", "")
        if not auth_header.startswith("Bearer ") or db is None:
            raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Admin token required in production.")
        from fastapi.security import HTTPAuthorizationCredentials
        from app.dependencies.auth import get_current_user
        user = get_current_user(HTTPAuthorizationCredentials(scheme="Bearer", credentials=auth_header[7:]), db)
        if user.role not in (UserRole.ADMIN, UserRole.OWNER):
            raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Admin role required in production.")


def _ensure_demo_user(db: Session, role: UserRole) -> User:
    r_name = role.value.lower()
    user = db.query(User).filter(
        or_(User.username == r_name, User.email == f"{r_name}@factoryflow.in")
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
        user.username = r_name
        user.hashed_password = hash_password("FactoryFlow@123")
        user.role = role
        user.is_active = True
        db.commit()
        db.refresh(user)
    return user


def seed_section5_masters_and_opening(db: Session) -> dict[str, object]:
    """Idempotently seed Section 5 master data, shared BOM, variants, and opening stock."""
    admin = _ensure_demo_user(db, UserRole.ADMIN)
    for role in DEMO_ROLES:
        _ensure_demo_user(db, role)

    sup = db.query(Supplier).filter(Supplier.name == "TN Agro Mills").first()
    if not sup:
        sup = Supplier(
            name="TN Agro Mills",
            state_code="TN",
            gstin="33AABCT0001D1Z2",
            contact_name="Sundararajan (Demo)",
            is_active=True,
        )
        db.add(sup)

    ret_a = db.query(Customer).filter(Customer.name == "Retailer A").first()
    if not ret_a:
        ret_a = Customer(
            name="Retailer A",
            customer_type=CustomerType.RETAILER,
            state_code="TN",
            gstin="33AABCR0001E1Z9",
            credit_limit=Decimal("50000.00"),
            is_active=True,
        )
        db.add(ret_a)

    dist_b = db.query(Customer).filter(Customer.name == "Distributor B").first()
    if not dist_b:
        dist_b = Customer(
            name="Distributor B",
            customer_type=CustomerType.DISTRIBUTOR,
            state_code="KA",
            gstin="29AABCD0002F1Z4",
            credit_limit=Decimal("100000.00"),
            is_active=True,
        )
        db.add(dist_b)
    db.flush()

    items_def = [
        ("RM-FLOUR", "Flour", ItemType.RAW_MATERIAL, "g", "kg", Decimal("1000"), Decimal("5"), "110290", Decimal("50000.0000")),
        ("RM-OIL", "Cooking Oil", ItemType.RAW_MATERIAL, "ml", "L", Decimal("1000"), Decimal("5"), "151211", Decimal("15000.0000")),
        ("RM-SPICE", "Spice Mix", ItemType.RAW_MATERIAL, "g", "kg", Decimal("1000"), Decimal("5"), "091091", Decimal("2000.0000")),
        ("PKG-POUCH-200", "200g Pouches", ItemType.PACKAGING, "pcs", "pcs", Decimal("1"), Decimal("12"), "392321", Decimal("200.0000")),
        ("PKG-POUCH-500", "500g Pouches", ItemType.PACKAGING, "pcs", "pcs", Decimal("1"), Decimal("12"), "392321", Decimal("100.0000")),
        ("PKG-CARTON", "Master Cartons", ItemType.PACKAGING, "pcs", "pcs", Decimal("1"), Decimal("12"), "481910", Decimal("15.0000")),
        ("FG-MURUKKU-200", "Murukku 200g", ItemType.FINISHED_GOOD, "pkt", "pkt", Decimal("1"), Decimal("5"), "190590", Decimal("50.0000")),
        ("FG-MURUKKU-500", "Murukku 500g", ItemType.FINISHED_GOOD, "pkt", "pkt", Decimal("1"), Decimal("5"), "190590", Decimal("25.0000")),
    ]
    imap: dict[str, Item] = {}
    for sku, name, itype, b_unit, d_unit, conv, gst, hsn, reorder in items_def:
        item = db.query(Item).filter(Item.sku == sku).first()
        if not item:
            item = Item(
                sku=sku,
                name=name,
                item_type=itype,
                base_unit=b_unit,
                display_unit=d_unit,
                conversion_factor=conv,
                gst_rate=gst,
                hsn_code=hsn,
                reorder_level=reorder,
            )
            db.add(item)
            db.flush()
        else:
            if not item.hsn_code:
                item.hsn_code = hsn
            if (item.reorder_level or Decimal("0")) == Decimal("0"):
                item.reorder_level = reorder
            db.flush()
        imap[sku] = item

    bom = db.query(Bom).filter(Bom.name == "Murukku Standard Recipe").first()
    if not bom:
        bom = Bom(name="Murukku Standard Recipe", description="Shared Murukku dough BOM (40 kg flour -> 200 x 200g pkts)", is_active=True)
        db.add(bom)
        db.flush()

    ver = db.query(BomVersion).filter(BomVersion.bom_id == bom.id, BomVersion.version_number == 1).first()
    if not ver:
        ver = BomVersion(bom_id=bom.id, version_number=1, base_yield_weight_g=Decimal("40000"), variance_threshold_pct=Decimal("3.00"))
        db.add(ver)
        db.flush()

    v200 = db.query(ProductVariant).filter(ProductVariant.item_id == imap["FG-MURUKKU-200"].id).first()
    if not v200:
        v200 = ProductVariant(
            item_id=imap["FG-MURUKKU-200"].id,
            bom_id=bom.id,
            pack_weight_g=Decimal("200"),
            packets_per_carton=Decimal("20"),
            selling_price=Decimal("50.00"),
        )
        db.add(v200)

    v500 = db.query(ProductVariant).filter(ProductVariant.item_id == imap["FG-MURUKKU-500"].id).first()
    if not v500:
        v500 = ProductVariant(
            item_id=imap["FG-MURUKKU-500"].id,
            bom_id=bom.id,
            pack_weight_g=Decimal("500"),
            packets_per_carton=Decimal("10"),
            selling_price=Decimal("120.00"),
        )
        db.add(v500)
    db.flush()

    if not ver.bom_lines:
        db.add_all([
            BomLine(bom_version_id=ver.id, item_id=imap["RM-FLOUR"].id, qty_per_batch=Decimal("40000")),
            BomLine(bom_version_id=ver.id, item_id=imap["RM-OIL"].id, qty_per_batch=Decimal("10000")),
            BomLine(bom_version_id=ver.id, item_id=imap["RM-SPICE"].id, qty_per_batch=Decimal("1200")),
        ])
    if not ver.packaging_bom_lines:
        db.add_all([
            PackagingBomLine(bom_version_id=ver.id, product_variant_id=v200.id, item_id=imap["PKG-POUCH-200"].id, qty_per_packet=Decimal("1")),
            PackagingBomLine(bom_version_id=ver.id, product_variant_id=v500.id, item_id=imap["PKG-POUCH-500"].id, qty_per_packet=Decimal("1")),
            PackagingBomLine(bom_version_id=ver.id, product_variant_id=None, item_id=imap["PKG-CARTON"].id, qty_per_packet=Decimal("0.05")),
        ])
    db.flush()

    openings = [
        (imap["RM-FLOUR"], Decimal("100000"), Decimal("0.042")),
        (imap["RM-OIL"], Decimal("30000"), Decimal("0.14")),
        (imap["RM-SPICE"], Decimal("5000"), Decimal("0.20")),
        (imap["PKG-POUCH-200"], Decimal("500"), Decimal("2.50")),
        (imap["PKG-CARTON"], Decimal("30"), Decimal("15.00")),
        (imap["FG-MURUKKU-200"], Decimal("50"), Decimal("30.00")),
    ]
    seeded_openings = 0
    for it, q_base, cost_base in openings:
        current = get_live_stock(db, it.id).qty_base
        if current == Decimal("0.0000"):
            record_inward_movement(
                db,
                item_id=it.id,
                txn_type=LedgerTxnType.OPENING_BALANCE,
                qty_base=q_base,
                unit_cost_base=cost_base,
                batch_code=f"OPEN-{it.sku}",
                created_by=admin.id,
            )
            seeded_openings += 1

    db.commit()
    return {
        "supplier": sup,
        "retailer_a": ret_a,
        "distributor_b": dist_b,
        "items": imap,
        "v200": v200,
        "v500": v500,
        "seeded_openings": seeded_openings,
    }


@benchmark_router.post("/switch-role/{role}", status_code=status.HTTP_200_OK)
def switch_role(role: str, request: Request, db: Session = Depends(get_db)):
    _guard_demo_endpoint(request, require_admin_in_prod=False)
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
def reset_section5(request: Request, db: Session = Depends(get_db)):
    _guard_demo_endpoint(request, require_admin_in_prod=True, db=db)
    _ensure_demo_user(db, UserRole.ADMIN)
    if db.bind and db.bind.dialect.name == "sqlite":
        tables = [
            "audit_logs", "stock_adjustments", "stock_ledger", "fifo_cost_layers", "fifo_layer_consumptions",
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
            TRUNCATE TABLE audit_logs, stock_adjustments, stock_ledger, fifo_cost_layers, fifo_layer_consumptions,
            batch_dispatch_allocations, dispatch_lines, dispatches, payments, credit_notes,
            invoice_lines, invoices, sales_order_lines, sales_orders, production_variances,
            production_consumptions, production_runs, purchase_lines, purchases, idempotency_keys
            RESTART IDENTITY CASCADE;
        """))
        db.commit()

    seed_section5_masters_and_opening(db)
    return {"status": "success", "message": "Section 5 reset and Step 1 opening stock seeded successfully."}


def execute_section5_benchmark(db: Session) -> dict[str, object]:
    """Execute the full Section 5 benchmark scenario end-to-end against current DB."""
    if db.bind and db.bind.dialect.name == "sqlite":
        tables = [
            "audit_logs", "stock_adjustments", "stock_ledger", "fifo_cost_layers", "fifo_layer_consumptions",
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
            TRUNCATE TABLE audit_logs, stock_adjustments, stock_ledger, fifo_cost_layers, fifo_layer_consumptions,
            batch_dispatch_allocations, dispatch_lines, dispatches, payments, credit_notes,
            invoice_lines, invoices, sales_order_lines, sales_orders, production_variances,
            production_consumptions, production_runs, purchase_lines, purchases, idempotency_keys
            RESTART IDENTITY CASCADE;
        """))
        db.commit()

    seeded = seed_section5_masters_and_opening(db)
    admin = _ensure_demo_user(db, UserRole.ADMIN)
    sales = _ensure_demo_user(db, UserRole.SALESMAN)
    prod = _ensure_demo_user(db, UserRole.PRODUCTION)

    sup: Supplier = seeded["supplier"]  # type: ignore[assignment]
    ret_a: Customer = seeded["retailer_a"]  # type: ignore[assignment]
    dist_b: Customer = seeded["distributor_b"]  # type: ignore[assignment]
    imap: dict[str, Item] = seeded["items"]  # type: ignore[assignment]
    var200: ProductVariant = seeded["v200"]  # type: ignore[assignment]

    flour = imap["RM-FLOUR"]
    oil = imap["RM-OIL"]
    spice = imap["RM-SPICE"]
    pouches = imap["PKG-POUCH-200"]
    cartons = imap["PKG-CARTON"]
    fg = imap["FG-MURUKKU-200"]

    # Step 1: Purchase 60 kg Flour @ Rs. 45/kg -> Stock becomes 160 kg
    create_purchase(
        db,
        purchase_in=PurchaseCreate(
            supplier_id=sup.id,
            purchase_date=date.today(),
            reference_no="SEC5-PUR-001",
            lines=[PurchaseLineCreate(item_id=flour.id, qty_display=Decimal("60"), rate_per_display_unit=Decimal("45.00"))],
        ),
        current_user=admin,
    )
    db.commit()
    flour_after_purchase = get_live_stock(db, flour.id).qty_display

    # Step 2 & 3 & 8: Production Run (200 planned, actual 40 kg flour, 10.5 L oil, 1.2 kg spice, 188 good pkts, 6 damaged, 9 cartons, Labour 1200, Overhead 600)
    p_run = create_production_run(
        db,
        payload=ProductionRunCreate(
            product_variant_id=var200.id,
            planned_packets=200,
            good_output_packets=188,
            damaged_pouches=6,
            cartons_used=9,
            actual_raw_materials=[
                ActualRawMaterialInput(item_id=flour.id, actual_qty_display=Decimal("40")),
                ActualRawMaterialInput(item_id=oil.id, actual_qty_display=Decimal("10.5")),
                ActualRawMaterialInput(item_id=spice.id, actual_qty_display=Decimal("1.2")),
            ],
            labour_cost=Decimal("1200.00"),
            overhead_cost=Decimal("600.00"),
        ),
        current_user=prod,
    )
    db.commit()
    fg_after_production = get_live_stock(db, fg.id).qty_display

    # Step 4 & 5: Retailer A order (150 pkts) -> GST invoice (CGST 187.50 + SGST 187.50 = 7875) -> FEFO dispatch
    so_a = create_sales_order(
        db,
        payload=OrderCreate(customer_id=ret_a.id, lines=[OrderLineCreate(item_id=fg.id, ordered_qty=Decimal("150"), unit_price=Decimal("50.00"))]),
        current_user=sales,
    )
    inv_a = approve_order_to_invoice(db, order_id=so_a.id, current_user=admin)
    dispatch_invoice(
        db,
        invoice_id=inv_a.id,
        payload=DispatchCreate(vehicle_number="TN-45-A-1234", driver_name="Ravi Kumar"),
        current_user=admin,
    )
    db.commit()

    # Step 6: Distributor B order (120 pkts -> Shortage of 32, KA inter-state IGST applies)
    so_b = create_sales_order(
        db,
        payload=OrderCreate(customer_id=dist_b.id, lines=[OrderLineCreate(item_id=fg.id, ordered_qty=Decimal("120"), unit_price=Decimal("50.00"))]),
        current_user=sales,
    )
    db.commit()

    # Step 7: Payment Rs. 4000 from Retailer A -> Outstanding Rs. 3875
    pay_a = record_payment(
        db,
        payload=PaymentCreate(invoice_id=inv_a.id, amount=Decimal("4000.00"), mode=PaymentMode.BANK_TRANSFER, reference_no="NEFT-SEC5-001"),
        current_user=admin,
    )
    db.commit()

    st_flour = get_live_stock(db, flour.id).qty_display
    st_oil = get_live_stock(db, oil.id).qty_display
    st_spice = get_live_stock(db, spice.id).qty_display
    st_pouches = get_live_stock(db, pouches.id).qty_display
    st_cartons = get_live_stock(db, cartons.id).qty_display
    st_fg = get_live_stock(db, fg.id).qty_display

    yield_var = next((v for v in p_run.variances if v.variance_type == "OUTPUT_YIELD"), None)
    oil_var = next((v for v in p_run.variances if v.item_id == oil.id), None)

    checks = [
        {"step": "Step 1: Flour after 60kg Purchase", "expected": 160.0, "actual": float(flour_after_purchase)},
        {"step": "Step 3: Flour closing stock (kg)", "expected": 120.0, "actual": float(st_flour)},
        {"step": "Step 3: Cooking Oil closing stock (L)", "expected": 19.5, "actual": float(st_oil)},
        {"step": "Step 3: Spice Mix closing stock (kg)", "expected": 3.8, "actual": float(st_spice)},
        {"step": "Step 3: 200g Pouches closing stock (pcs)", "expected": 306.0, "actual": float(st_pouches)},
        {"step": "Step 3: Master Cartons closing stock (pcs)", "expected": 21.0, "actual": float(st_cartons)},
        {"step": "Step 3: Yield variance % (-6% flagged)", "expected": -6.0, "actual": float(yield_var.variance_pct) if yield_var else 0.0, "flagged": bool(yield_var and yield_var.is_flagged)},
        {"step": "Step 3: Oil consumption variance % (+5% flagged)", "expected": 5.0, "actual": float(oil_var.variance_pct) if oil_var else 0.0, "flagged": bool(oil_var and oil_var.is_flagged)},
        {"step": "Step 3: FG stock after Production (pkt)", "expected": 238.0, "actual": float(fg_after_production)},
        {"step": "Step 5: Retailer A Invoice Taxable (Rs.)", "expected": 7500.0, "actual": float(inv_a.taxable_amount)},
        {"step": "Step 5: Retailer A CGST 2.5% (Rs.)", "expected": 187.50, "actual": float(inv_a.cgst_amount)},
        {"step": "Step 5: Retailer A SGST 2.5% (Rs.)", "expected": 187.50, "actual": float(inv_a.sgst_amount)},
        {"step": "Step 5: Retailer A Invoice Grand Total (Rs.)", "expected": 7875.0, "actual": float(inv_a.grand_total)},
        {"step": "Step 5: FG stock after Dispatch (pkt)", "expected": 88.0, "actual": float(st_fg)},
        {"step": "Step 6: Distributor B Shortage Deficit (pkt)", "expected": 32.0, "actual": float(so_b.shortage_qty)},
        {"step": "Step 6: Distributor B Inter-State IGST Preview (Rs.)", "expected": 300.0, "actual": float(so_b.gst_preview.igst_amount) if so_b.gst_preview else 0.0},
        {"step": "Step 7: Retailer A Balance Due after Rs.4000 (Rs.)", "expected": 3875.0, "actual": float(pay_a.invoice_balance_due_after)},
        {"step": "Step 8: FIFO Cost per Good Packet (Rs.)", "expected": 30.90, "actual": float(p_run.cost_per_packet)},
    ]
    for c in checks:
        matches_num = round(float(c["actual"]), 2) == round(float(c["expected"]), 2)
        if "flagged" in c:
            c["passed"] = matches_num and bool(c["flagged"])
        else:
            c["passed"] = matches_num

    return {
        "status": "PASSED" if all(c["passed"] for c in checks) else "FAILED",
        "costing_method": "FIFO (RM/Pkg) + Actual Overhead Allocation per Good Packet",
        "checks": checks,
    }


@benchmark_router.post("/run-section5-benchmark", status_code=status.HTTP_200_OK)
def run_benchmark(request: Request, db: Session = Depends(get_db)):
    _guard_demo_endpoint(request, require_admin_in_prod=True, db=db)
    return execute_section5_benchmark(db)
