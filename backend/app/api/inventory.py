"""Inventory Stock & Ledger API Router."""
from __future__ import annotations

import math
import uuid
from datetime import datetime
from decimal import Decimal
from typing import Annotated

from fastapi import APIRouter, Depends, Header, HTTPException, Query, status
from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session

from app.core.database import get_db
from app.dependencies.auth import auditor_read_only_guard, get_current_user, require_roles
from app.models.inventory import FifoCostLayer, LedgerTxnType, StockLedger
from app.models.master import Item, ItemType
from app.models.users import User, UserRole
from app.schemas.inventory import (
    FifoCostLayerResponse,
    LiveStockListResponse,
    LiveStockResponse,
    OpeningStockRequest,
    OpeningStockResponse,
    StockLedgerListResponse,
    StockLedgerResponse,
)
from app.services.audit_service import model_to_audit_dict, record_audit_event
from app.services.idempotency_service import check_idempotency, store_idempotency_response
from app.services.inventory_service import get_live_stock, record_inward_movement

router = APIRouter()

# Role permissions
_all_authenticated = require_roles(
    UserRole.ADMIN, UserRole.OWNER, UserRole.PRODUCTION, UserRole.AUDITOR, UserRole.SALESMAN
)
_inventory_readers = require_roles(
    UserRole.ADMIN, UserRole.OWNER, UserRole.PRODUCTION, UserRole.AUDITOR
)
_inventory_writers = require_roles(UserRole.ADMIN, UserRole.OWNER)


# ---------------------------------------------------------------------------
# 1. LIVE STOCK QUERIES
# ---------------------------------------------------------------------------
@router.get("/stock", response_model=LiveStockListResponse, status_code=status.HTTP_200_OK)
def list_live_stock(
    item_type: ItemType | None = None,
    search: str | None = None,
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=50, ge=1, le=200),
    db: Session = Depends(get_db),
    current_user: User = Depends(_all_authenticated),
) -> LiveStockListResponse:
    """Query live dynamically-summed stock balances across items. Accessible by all roles."""
    # Subquery: sum qty_delta_base per item
    sum_subq = (
        select(
            StockLedger.item_id,
            func.coalesce(func.sum(StockLedger.qty_delta_base), Decimal("0.0000")).label("stock_qty_base"),
        )
        .group_by(StockLedger.item_id)
        .subquery()
    )

    stmt = (
        select(
            Item,
            func.coalesce(sum_subq.c.stock_qty_base, Decimal("0.0000")).label("total_qty_base"),
        )
        .outerjoin(sum_subq, Item.id == sum_subq.c.item_id)
    )

    if current_user.role == UserRole.SALESMAN:
        stmt = stmt.where(Item.is_active == True)  # noqa: E712

    if item_type is not None:
        stmt = stmt.where(Item.item_type == item_type)

    if search:
        term = f"%{search.strip()}%"
        stmt = stmt.where(or_(Item.sku.ilike(term), Item.name.ilike(term)))

    count_stmt = select(func.count()).select_from(stmt.subquery())
    total = db.scalar(count_stmt) or 0

    offset = (page - 1) * page_size
    items_stmt = stmt.order_by(Item.sku.asc()).offset(offset).limit(page_size)
    rows = db.execute(items_stmt).all()

    stock_items = []
    for item, qty_base in rows:
        conversion = item.conversion_factor if item.conversion_factor > 0 else Decimal("1.0000")
        qty_display = (qty_base / conversion).quantize(Decimal("0.0001"))
        stock_items.append(
            LiveStockResponse(
                item_id=item.id,
                sku=item.sku,
                name=item.name,
                item_type=item.item_type,
                qty_base=qty_base,
                qty_display=qty_display,
                base_unit=item.base_unit,
                display_unit=item.display_unit,
                conversion_factor=item.conversion_factor,
            )
        )

    total_pages = math.ceil(total / page_size) if total > 0 else 0

    return LiveStockListResponse(
        items=stock_items,
        total=total,
        page=page,
        page_size=page_size,
        total_pages=total_pages,
    )


@router.get("/stock/{item_id}", response_model=LiveStockResponse, status_code=status.HTTP_200_OK)
def get_item_stock(
    item_id: uuid.UUID,
    db: Session = Depends(get_db),
    current_user: User = Depends(_all_authenticated),
) -> LiveStockResponse:
    """Get live dynamically-summed stock balance for a single item."""
    res = get_live_stock(db, item_id)
    return LiveStockResponse(
        item_id=res.item_id,
        sku=res.sku,
        name=res.name,
        item_type=res.item_type,
        qty_base=res.qty_base,
        qty_display=res.qty_display,
        base_unit=res.base_unit,
        display_unit=res.display_unit,
        conversion_factor=res.conversion_factor,
    )


# ---------------------------------------------------------------------------
# 2. STOCK LEDGER AUDIT TRAIL
# ---------------------------------------------------------------------------
@router.get("/ledger", response_model=StockLedgerListResponse, status_code=status.HTTP_200_OK)
def list_stock_ledger(
    item_id: uuid.UUID | None = None,
    txn_type: LedgerTxnType | None = None,
    start_date: datetime | None = None,
    end_date: datetime | None = None,
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=50, ge=1, le=200),
    db: Session = Depends(get_db),
    current_user: User = Depends(_inventory_readers),
) -> StockLedgerListResponse:
    """Query append-only stock ledger entries. Blocked for SALESMAN (403)."""
    stmt = select(StockLedger)

    if item_id is not None:
        stmt = stmt.where(StockLedger.item_id == item_id)
    if txn_type is not None:
        stmt = stmt.where(StockLedger.txn_type == txn_type)
    if start_date is not None:
        stmt = stmt.where(StockLedger.created_at >= start_date)
    if end_date is not None:
        stmt = stmt.where(StockLedger.created_at <= end_date)

    count_stmt = select(func.count()).select_from(stmt.subquery())
    total = db.scalar(count_stmt) or 0

    offset = (page - 1) * page_size
    entries = (
        db.scalars(stmt.order_by(StockLedger.created_at.desc()).offset(offset).limit(page_size))
        .all()
    )

    total_pages = math.ceil(total / page_size) if total > 0 else 0

    return StockLedgerListResponse(
        items=[StockLedgerResponse.model_validate(e) for e in entries],
        total=total,
        page=page,
        page_size=page_size,
        total_pages=total_pages,
    )


# ---------------------------------------------------------------------------
# 3. FIFO COST LAYERS
# ---------------------------------------------------------------------------
@router.get("/fifo-layers/{item_id}", response_model=list[FifoCostLayerResponse], status_code=status.HTTP_200_OK)
def list_fifo_layers(
    item_id: uuid.UUID,
    db: Session = Depends(get_db),
    current_user: User = Depends(_inventory_readers),
) -> list[FifoCostLayerResponse]:
    """List cost layers for an item. Blocked for SALESMAN (403)."""
    item = db.get(Item, item_id)
    if item is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Item not found")

    stmt = (
        select(FifoCostLayer)
        .where(FifoCostLayer.item_id == item_id)
        .order_by(FifoCostLayer.created_at.desc())
    )
    layers = db.scalars(stmt).all()
    return [FifoCostLayerResponse.model_validate(l) for l in layers]


# ---------------------------------------------------------------------------
# 4. OPENING STOCK INGESTION
# ---------------------------------------------------------------------------
@router.post("/opening-stock", response_model=OpeningStockResponse, status_code=status.HTTP_201_CREATED)
def record_opening_stock(
    req: OpeningStockRequest,
    idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
    db: Session = Depends(get_db),
    current_user: User = Depends(_inventory_writers),
    _auditor_check: User = Depends(auditor_read_only_guard),
) -> OpeningStockResponse:
    """Record opening stock balance for an item with idempotency and audit logging."""
    client_uuid = idempotency_key or req.client_uuid

    # If idempotency key provided, evaluate replay / conflict
    if client_uuid:
        check_res = check_idempotency(
            db,
            client_uuid=client_uuid,
            endpoint="/api/inventory/opening-stock",
            payload=req.model_dump(),
            user_id=current_user.id,
        )
        if check_res.is_replayed and check_res.cached_body:
            return OpeningStockResponse.model_validate(check_res.cached_body)

    # Inward movement
    ledger_entry, layer = record_inward_movement(
        db,
        item_id=req.item_id,
        txn_type=LedgerTxnType.OPENING_BALANCE,
        qty_display=req.qty_display,
        qty_base=req.qty_base,
        unit_cost_display=req.unit_cost_display,
        unit_cost_base=req.unit_cost_base,
        batch_code=req.batch_code or "OPENING",
        expiry_date=req.expiry_date,
        ref_type="OPENING_BALANCE",
        ref_id=None,
        created_by=current_user.id,
    )

    resp_data = OpeningStockResponse(
        item_id=req.item_id,
        qty_base=ledger_entry.qty_delta_base,
        unit_cost_base=layer.unit_cost_base,
        batch_code=layer.batch_code,
        ledger_entry_id=ledger_entry.id,
        layer_id=layer.id,
    )

    # Atomic audit log
    record_audit_event(
        db,
        action="CREATE",
        entity_type="stock_ledger",
        entity_id=str(ledger_entry.id),
        user_id=current_user.id,
        role=current_user.role.value,
        after_json={
            "item_id": str(req.item_id),
            "qty_base": str(ledger_entry.qty_delta_base),
            "unit_cost_base": str(layer.unit_cost_base),
            "batch_code": layer.batch_code,
            "txn_type": "OPENING_BALANCE",
        },
    )

    if client_uuid:
        store_idempotency_response(
            db,
            client_uuid=client_uuid,
            response_status=201,
            response_body=resp_data.model_dump(),
        )

    db.commit()
    return resp_data
