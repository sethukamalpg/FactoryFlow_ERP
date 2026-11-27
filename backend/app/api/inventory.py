"""Inventory Stock, Equation Summary, Ledger, FIFO Layers & Adjustments API Router."""
from __future__ import annotations

import math
import uuid
from datetime import datetime
from decimal import Decimal

from fastapi import APIRouter, Depends, Header, HTTPException, Query, status
from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session

from app.core.database import get_db
from app.dependencies.auth import auditor_read_only_guard, require_roles
from app.models.inventory import FifoCostLayer, LedgerTxnType, StockAdjustment, StockLedger
from app.models.master import Item, ItemType
from app.models.users import User, UserRole
from app.schemas.inventory import (
    FifoCostLayerResponse,
    LiveStockListResponse,
    LiveStockResponse,
    OpeningStockRequest,
    OpeningStockResponse,
    StockAdjustmentCreate,
    StockAdjustmentResponse,
    StockLedgerListResponse,
    StockLedgerResponse,
    StockSummaryItem,
    StockSummaryResponse,
)
from app.services.audit_service import record_audit_event
from app.services.idempotency_service import check_idempotency, store_idempotency_response
from app.services.inventory_service import get_live_stock, record_inward_movement, record_stock_adjustment

router = APIRouter()

_all_authenticated = require_roles(
    UserRole.ADMIN, UserRole.OWNER, UserRole.PRODUCTION, UserRole.AUDITOR, UserRole.SALESMAN
)
_inventory_readers = require_roles(
    UserRole.ADMIN, UserRole.OWNER, UserRole.PRODUCTION, UserRole.AUDITOR
)
_adjustment_writers = require_roles(UserRole.ADMIN, UserRole.OWNER, UserRole.PRODUCTION)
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
    """Query live dynamically-summed stock balances across items."""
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
        r_level = item.reorder_level or Decimal("0.0000")
        is_low = r_level > Decimal("0.0000") and qty_base <= r_level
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
                reorder_level=r_level,
                is_low_stock=is_low,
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


@router.get("/summary", response_model=StockSummaryResponse, status_code=status.HTTP_200_OK)
def get_stock_equation_summary(
    item_type: ItemType | None = None,
    db: Session = Depends(get_db),
    current_user: User = Depends(_inventory_readers),
) -> StockSummaryResponse:
    """Per-item perpetual stock equation:
    Closing = Opening + Receipts + ProductionOutput + Returns - Issues - Dispatch + Adjustments.
    """
    stmt = select(Item).where(Item.is_active == True)  # noqa: E712
    if item_type is not None:
        stmt = stmt.where(Item.item_type == item_type)
    items = db.scalars(stmt.order_by(Item.item_type.asc(), Item.sku.asc())).all()

    ledger_rows = db.execute(
        select(
            StockLedger.item_id,
            StockLedger.txn_type,
            func.coalesce(func.sum(StockLedger.qty_delta_base), Decimal("0.0000")),
        ).group_by(StockLedger.item_id, StockLedger.txn_type)
    ).all()

    by_item: dict[uuid.UUID, dict[LedgerTxnType, Decimal]] = {}
    for iid, ttype, tot in ledger_rows:
        by_item.setdefault(iid, {})[ttype] = Decimal(str(tot or "0.0000"))

    val_rows = db.execute(
        select(
            FifoCostLayer.item_id,
            func.coalesce(func.sum(FifoCostLayer.remaining_qty_base * FifoCostLayer.unit_cost_base), Decimal("0.00")),
        ).group_by(FifoCostLayer.item_id)
    ).all()
    val_map = {iid: Decimal(str(v or "0.00")).quantize(Decimal("0.01")) for iid, v in val_rows}

    result_items: list[StockSummaryItem] = []
    for item in items:
        conv = item.conversion_factor if item.conversion_factor > 0 else Decimal("1.0000")
        txs = by_item.get(item.id, {})
        opening = txs.get(LedgerTxnType.OPENING_BALANCE, Decimal("0.0000"))
        receipts = txs.get(LedgerTxnType.PURCHASE_RECEIPT, Decimal("0.0000"))
        prod_out = txs.get(LedgerTxnType.PRODUCTION_OUTPUT, Decimal("0.0000"))
        returns = txs.get(LedgerTxnType.CREDIT_NOTE_RETURN, Decimal("0.0000"))
        issues = abs(txs.get(LedgerTxnType.PRODUCTION_CONSUMPTION, Decimal("0.0000")))
        dispatch = abs(txs.get(LedgerTxnType.SALE_DISPATCH, Decimal("0.0000")))
        adj_in = txs.get(LedgerTxnType.ADJUSTMENT_IN, Decimal("0.0000"))
        adj_out = txs.get(LedgerTxnType.ADJUSTMENT_OUT, Decimal("0.0000"))
        adjustments = adj_in + adj_out
        closing = (opening + receipts + prod_out + returns - issues - dispatch + adjustments).quantize(Decimal("0.0001"))

        r_base = item.reorder_level or Decimal("0.0000")
        is_low = r_base > Decimal("0.0000") and closing <= r_base

        result_items.append(
            StockSummaryItem(
                item_id=item.id,
                sku=item.sku,
                name=item.name,
                item_type=item.item_type,
                base_unit=item.base_unit,
                display_unit=item.display_unit,
                conversion_factor=conv,
                opening_qty_base=opening,
                receipts_qty_base=receipts,
                production_output_qty_base=prod_out,
                returns_qty_base=returns,
                issues_qty_base=issues,
                dispatch_qty_base=dispatch,
                adjustments_qty_base=adjustments,
                closing_qty_base=closing,
                opening_qty_display=(opening / conv).quantize(Decimal("0.0001")),
                closing_qty_display=(closing / conv).quantize(Decimal("0.0001")),
                reorder_level_base=r_base,
                reorder_level_display=(r_base / conv).quantize(Decimal("0.0001")),
                is_low_stock=is_low,
                valuation=val_map.get(item.id, Decimal("0.00")),
            )
        )

    return StockSummaryResponse(items=result_items, total=len(result_items))


@router.get("/stock/{item_id}", response_model=LiveStockResponse, status_code=status.HTTP_200_OK)
def get_item_stock(
    item_id: uuid.UUID,
    db: Session = Depends(get_db),
    current_user: User = Depends(_all_authenticated),
) -> LiveStockResponse:
    """Get live dynamically-summed stock balance for a single item."""
    res = get_live_stock(db, item_id)
    item = db.get(Item, item_id)
    r_level = item.reorder_level if item else Decimal("0.0000")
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
        reorder_level=r_level,
        is_low_stock=r_level > Decimal("0.0000") and res.qty_base <= r_level,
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
    """Query append-only stock ledger entries enriched with item & user metadata."""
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
        db.scalars(stmt.order_by(StockLedger.created_at.desc(), StockLedger.id.desc()).offset(offset).limit(page_size))
        .all()
    )

    items_map = {it.id: it for it in db.scalars(select(Item)).all()}
    users_map = {u.id: u.username for u in db.scalars(select(User)).all()}

    enriched: list[StockLedgerResponse] = []
    for e in entries:
        it = items_map.get(e.item_id)
        conv = it.conversion_factor if (it and it.conversion_factor > 0) else Decimal("1.0000")
        enriched.append(
            StockLedgerResponse(
                id=e.id,
                item_id=e.item_id,
                item_sku=it.sku if it else None,
                item_name=it.name if it else None,
                base_unit=it.base_unit if it else None,
                display_unit=it.display_unit if it else None,
                qty_delta_base=e.qty_delta_base,
                qty_delta_display=(e.qty_delta_base / conv).quantize(Decimal("0.0001")),
                unit_cost_base=e.unit_cost_base,
                txn_type=e.txn_type,
                batch_code=e.batch_code,
                ref_type=e.ref_type,
                ref_id=e.ref_id,
                created_by=e.created_by,
                created_by_username=users_map.get(e.created_by),
                created_at=e.created_at,
            )
        )

    total_pages = math.ceil(total / page_size) if total > 0 else 0

    return StockLedgerListResponse(
        items=enriched,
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


# ---------------------------------------------------------------------------
# 5. AUTHORIZED STOCK ADJUSTMENTS
# ---------------------------------------------------------------------------
@router.post("/adjustments", response_model=StockAdjustmentResponse, status_code=status.HTTP_201_CREATED)
def create_stock_adjustment_endpoint(
    req: StockAdjustmentCreate,
    idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
    db: Session = Depends(get_db),
    current_user: User = Depends(_adjustment_writers),
    _auditor_check: User = Depends(auditor_read_only_guard),
) -> StockAdjustmentResponse:
    """Authorized stock adjustment (+in or -out) creating audit and ledger rows atomically."""
    client_uuid = idempotency_key or req.client_uuid
    if client_uuid:
        check_res = check_idempotency(
            db,
            client_uuid=client_uuid,
            endpoint="/api/inventory/adjustments",
            payload=req.model_dump(),
            user_id=current_user.id,
        )
        if check_res.is_replayed and check_res.cached_body:
            return StockAdjustmentResponse.model_validate(check_res.cached_body)

    res = record_stock_adjustment(
        db,
        item_id=req.item_id,
        reason=req.reason,
        created_by=current_user.id,
        qty_delta_display=req.qty_delta_display,
        qty_delta_base=req.qty_delta_base,
        unit_cost_display=req.unit_cost_display,
    )

    resp_data = StockAdjustmentResponse(
        id=res.adjustment.id,
        item_id=res.item.id,
        item_sku=res.item.sku,
        item_name=res.item.name,
        qty_delta_base=res.qty_delta_base,
        qty_delta_display=res.qty_delta_display,
        reason=res.adjustment.reason,
        ledger_entry_id=res.ledger_entry.id,
        created_by=res.adjustment.created_by,
        created_at=res.adjustment.created_at,
    )

    record_audit_event(
        db,
        action="CREATE",
        entity_type="stock_adjustments",
        entity_id=str(res.adjustment.id),
        user_id=current_user.id,
        role=current_user.role.value,
        after_json={
            "item_sku": res.item.sku,
            "qty_delta_base": str(res.qty_delta_base),
            "reason": res.adjustment.reason,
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


@router.get("/adjustments", response_model=list[StockAdjustmentResponse], status_code=status.HTTP_200_OK)
def list_stock_adjustments(
    item_id: uuid.UUID | None = None,
    db: Session = Depends(get_db),
    current_user: User = Depends(_inventory_readers),
) -> list[StockAdjustmentResponse]:
    stmt = select(StockAdjustment)
    if item_id is not None:
        stmt = stmt.where(StockAdjustment.item_id == item_id)
    adjs = db.scalars(stmt.order_by(StockAdjustment.created_at.desc()).limit(100)).all()
    items_map = {it.id: it for it in db.scalars(select(Item)).all()}
    ledger_by_adj = {
        le.ref_id: le.id
        for le in db.scalars(
            select(StockLedger).where(StockLedger.ref_type == "STOCK_ADJUSTMENT")
        ).all()
    }
    res: list[StockAdjustmentResponse] = []
    for a in adjs:
        it = items_map.get(a.item_id)
        conv = it.conversion_factor if (it and it.conversion_factor > 0) else Decimal("1.0000")
        res.append(
            StockAdjustmentResponse(
                id=a.id,
                item_id=a.item_id,
                item_sku=it.sku if it else "",
                item_name=it.name if it else "",
                qty_delta_base=a.qty_delta_base,
                qty_delta_display=(a.qty_delta_base / conv).quantize(Decimal("0.0001")),
                reason=a.reason,
                ledger_entry_id=ledger_by_adj.get(a.id, a.id),
                created_by=a.created_by,
                created_at=a.created_at,
            )
        )
    return res
