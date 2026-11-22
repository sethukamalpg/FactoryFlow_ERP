"""
Phase 7: Purchase Service — atomically creates a purchase, records inward stock
movements via Phase 6 inventory_service, and logs a full audit snapshot.

GST Rules (computed in-memory, not stored in separate DB columns):
  - Intra-state (supplier.state_code == OUR_STATE "TN"):
      CGST = taxable * gst_rate / 2 / 100
      SGST = taxable * gst_rate / 2 / 100
      IGST = 0
  - Inter-state (supplier.state_code != "TN"):
      IGST = taxable * gst_rate / 100
      CGST = SGST = 0

FIFO Costing:
  unit_cost_base = rate_per_display_unit / conversion_factor  (ex-tax, 6-decimal)
  qty_base       = qty_display * conversion_factor             (4-decimal)

Atomicity:
  All DB writes use db.flush() exclusively; caller owns the commit.
"""
from __future__ import annotations

import uuid
from datetime import date, datetime, timezone
from decimal import ROUND_HALF_UP, Decimal
from typing import Any

from fastapi import HTTPException, status
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models.master import Item, ItemType, Supplier
from app.models.purchase import Purchase, PurchaseLine, PurchaseStatus
from app.models.users import User
from app.schemas.purchase import (
    PurchaseCreate,
    PurchaseLineGSTDetail,
    PurchaseResponse,
)
from app.services.audit_service import model_to_audit_dict, record_audit_event, serialize_audit_data
from app.services.inventory_service import LedgerTxnType, record_inward_movement

# Our company's home state — determines CGST+SGST vs IGST split
OUR_STATE_CODE: str = "TN"

# Allowed item types for purchases
_PURCHASABLE_TYPES = {ItemType.RAW_MATERIAL, ItemType.PACKAGING}


def _compute_gst_split(
    taxable: Decimal,
    gst_rate: Decimal,
    is_intra_state: bool,
) -> tuple[Decimal, Decimal, Decimal]:
    """Return (cgst, sgst, igst) using exact Decimal arithmetic.
    gst_rate is total % (e.g. 5.0000 = 5%).
    """
    _ZERO = Decimal("0.00")
    _HUNDRED = Decimal("100")
    if is_intra_state:
        half_rate = (gst_rate / _HUNDRED / 2).quantize(Decimal("0.0001"))
        cgst = (taxable * half_rate).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
        sgst = (taxable * half_rate).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
        return cgst, sgst, _ZERO
    else:
        igst = (taxable * gst_rate / _HUNDRED).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
        return _ZERO, _ZERO, igst


def create_purchase(
    db: Session,
    *,
    purchase_in: PurchaseCreate,
    current_user: User,
) -> PurchaseResponse:
    """Create a purchase order with all lines atomically.

    Steps per line:
      1. Validate item exists, is active, and is RAW_MATERIAL or PACKAGING.
      2. Compute qty_base and ex-tax unit_cost_base (strict Decimal, no float).
      3. Compute GST split (CGST+SGST intra-state | IGST inter-state).
      4. Create PurchaseLine.
      5. Call record_inward_movement() to append stock_ledger + fifo_cost_layers.

    Returns a fully hydrated PurchaseResponse with per-line and header GST totals.
    Uses db.flush() exclusively — caller commits.
    """
    # --- Validate supplier ---
    supplier: Supplier | None = db.get(Supplier, purchase_in.supplier_id)
    if supplier is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Supplier {purchase_in.supplier_id} not found.",
        )
    if not supplier.is_active:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail=f"Supplier '{supplier.name}' is inactive.",
        )

    # --- Duplicate bill check: (supplier_id, reference_no) must be unique ---
    if purchase_in.reference_no:
        existing = db.scalar(
            select(Purchase).where(
                Purchase.supplier_id == purchase_in.supplier_id,
                Purchase.reference_no == purchase_in.reference_no,
            )
        )
        if existing is not None:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail=(
                    f"Purchase with reference_no '{purchase_in.reference_no}' already exists "
                    f"for supplier '{supplier.name}'. Duplicate supplier bill rejected."
                ),
            )

    is_intra = supplier.state_code.upper() == OUR_STATE_CODE.upper()

    # --- Create Purchase header (totals computed below) ---
    purchase = Purchase(
        supplier_id=purchase_in.supplier_id,
        created_by=current_user.id,
        purchase_date=purchase_in.purchase_date,
        status=PurchaseStatus.RECEIVED,
        reference_no=purchase_in.reference_no,
        notes=purchase_in.notes,
        total_amount=Decimal("0.00"),
        created_at=datetime.now(timezone.utc),
        updated_at=datetime.now(timezone.utc),
    )
    db.add(purchase)
    db.flush()  # get purchase.id

    # --- Process each line ---
    line_details: list[PurchaseLineGSTDetail] = []
    total_taxable = Decimal("0.00")
    total_cgst = Decimal("0.00")
    total_sgst = Decimal("0.00")
    total_igst = Decimal("0.00")
    grand_total = Decimal("0.00")

    for line_in in purchase_in.lines:
        item: Item | None = db.get(Item, line_in.item_id)
        if item is None:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail=f"Item {line_in.item_id} not found.",
            )
        if not item.is_active:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                detail=f"Item '{item.sku}' is inactive and cannot be purchased.",
            )
        if item.item_type not in _PURCHASABLE_TYPES:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                detail=(
                    f"Item '{item.sku}' has type '{item.item_type.value}'. "
                    "Only RAW_MATERIAL and PACKAGING items can be purchased."
                ),
            )

        # --- Exact Decimal conversions (zero float) ---
        qty_display = Decimal(str(line_in.qty_display)).quantize(Decimal("0.0001"))
        rate = Decimal(str(line_in.rate_per_display_unit)).quantize(Decimal("0.000001"))
        conv = item.conversion_factor  # NUMERIC(14,4) already Decimal from ORM

        qty_base = (qty_display * conv).quantize(Decimal("0.0001"), rounding=ROUND_HALF_UP)
        # ex-tax FIFO cost per base unit: rate / conversion_factor  (6 decimals)
        unit_cost_base = (rate / conv).quantize(Decimal("0.000001"), rounding=ROUND_HALF_UP)

        # --- GST computation ---
        taxable_value = (qty_display * rate).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
        cgst, sgst, igst = _compute_gst_split(taxable_value, item.gst_rate, is_intra)
        gst_total = cgst + sgst + igst
        line_total = taxable_value + gst_total

        # --- PurchaseLine DB record ---
        pl = PurchaseLine(
            purchase_id=purchase.id,
            item_id=item.id,
            qty_base=qty_base,
            unit_cost_base=unit_cost_base,
            line_total=line_total,
            batch_code=line_in.batch_code,
            expiry_date=line_in.expiry_date,
        )
        db.add(pl)
        db.flush()

        # --- Record inward stock movement + FIFO layer ---
        record_inward_movement(
            db,
            item_id=item.id,
            txn_type=LedgerTxnType.PURCHASE_RECEIPT,
            qty_base=qty_base,
            unit_cost_base=unit_cost_base,
            batch_code=line_in.batch_code,
            expiry_date=line_in.expiry_date,
            ref_type="PURCHASE",
            ref_id=purchase.id,
            created_by=current_user.id,
        )

        # Accumulate header totals
        total_taxable += taxable_value
        total_cgst += cgst
        total_sgst += sgst
        total_igst += igst
        grand_total += line_total

        line_details.append(PurchaseLineGSTDetail(
            item_id=item.id,
            sku=item.sku,
            item_name=item.name,
            qty_display=qty_display,
            display_unit=item.display_unit,
            qty_base=qty_base,
            rate_per_display_unit=rate,
            unit_cost_base=unit_cost_base,
            taxable_value=taxable_value,
            cgst_amount=cgst,
            sgst_amount=sgst,
            igst_amount=igst,
            gst_total=gst_total,
            line_total=line_total,
            batch_code=line_in.batch_code,
            expiry_date=line_in.expiry_date,
        ))

    # --- Update header grand total ---
    purchase.total_amount = grand_total.quantize(Decimal("0.01"))
    purchase.updated_at = datetime.now(timezone.utc)
    db.flush()

    # --- Audit log ---
    audit_snapshot: dict[str, Any] = {
        "purchase_id": str(purchase.id),
        "supplier_id": str(purchase.supplier_id),
        "supplier_name": supplier.name,
        "reference_no": purchase.reference_no,
        "purchase_date": purchase.purchase_date.isoformat(),
        "status": purchase.status.value,
        "total_taxable": str(total_taxable),
        "total_cgst": str(total_cgst),
        "total_sgst": str(total_sgst),
        "total_igst": str(total_igst),
        "grand_total": str(purchase.total_amount),
        "line_count": len(line_details),
    }
    record_audit_event(
        db,
        action="CREATE",
        entity_type="purchases",
        entity_id=str(purchase.id),
        user_id=current_user.id,
        role=current_user.role.value,
        after_json=audit_snapshot,
    )

    return PurchaseResponse(
        id=purchase.id,
        supplier_id=purchase.supplier_id,
        supplier_name=supplier.name,
        supplier_state_code=supplier.state_code,
        created_by=purchase.created_by,
        purchase_date=purchase.purchase_date,
        status=purchase.status.value,
        reference_no=purchase.reference_no,
        notes=purchase.notes,
        total_taxable=total_taxable,
        total_cgst=total_cgst,
        total_sgst=total_sgst,
        total_igst=total_igst,
        total_gst=total_cgst + total_sgst + total_igst,
        grand_total=purchase.total_amount,
        lines=line_details,
        created_at=purchase.created_at,
        updated_at=purchase.updated_at,
    )
