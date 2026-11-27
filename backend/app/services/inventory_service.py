"""
Inventory Ledger & True FIFO/FEFO Costing Engine.

Core Principles:
1. Dynamic Ledger Stock: Stock balances are always derived via SUM(qty_delta_base) on stock_ledger.
   Never reads or stores a mutable stock column.
2. Deadlock-Free Pessimistic Locking: Sorts item IDs ascending and locks parent Item rows FOR UPDATE.
3. Inward Movements: Atomically records to stock_ledger and creates FIFO/FEFO cost layers.
4. Outward Movements: Strictly prevents negative stock, locks active layers, allocates in pure Decimal
   (FIFO for RM/PKG, FEFO for FG), creates consumption records, and asserts layer-to-ledger reconciliation.
5. Atomic Transaction Control: Uses db.flush() exclusively, never commits internally.
"""
from __future__ import annotations

import dataclasses
import enum
import uuid
from datetime import date, datetime, timezone
from decimal import Decimal, ROUND_HALF_UP
from typing import Any

from fastapi import HTTPException, status
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.models.inventory import (
    FifoCostLayer,
    FifoLayerConsumption,
    LedgerTxnType,
    StockAdjustment,
    StockLedger,
)
from app.models.master import Item, ItemType


# ---------------------------------------------------------------------------
# Custom Exception for Stock Deficit
# ---------------------------------------------------------------------------
class InsufficientStockError(HTTPException):
    """Raised when requested outward quantity exceeds live available ledger stock."""
    def __init__(
        self,
        item_id: uuid.UUID,
        requested_qty: Decimal,
        available_qty: Decimal,
        item_name: str = "",
        unit: str = "base units",
    ):
        deficit = requested_qty - available_qty
        item_label = f"'{item_name}' ({item_id})" if item_name else str(item_id)
        msg = (
            f"Insufficient stock for item {item_label}: requested {requested_qty} {unit}, "
            f"available {available_qty} {unit} (deficit: {deficit} {unit})."
        )
        super().__init__(status_code=status.HTTP_400_BAD_REQUEST, detail=msg)
        self.item_id = item_id
        self.requested_qty = requested_qty
        self.available_qty = available_qty
        self.deficit = deficit


# ---------------------------------------------------------------------------
# Transaction Type Normalization Maps
# ---------------------------------------------------------------------------
INWARD_TXN_MAP: dict[str, LedgerTxnType] = {
    "OPENING": LedgerTxnType.OPENING_BALANCE,
    "OPENING_BALANCE": LedgerTxnType.OPENING_BALANCE,
    "PURCHASE": LedgerTxnType.PURCHASE_RECEIPT,
    "PURCHASE_RECEIPT": LedgerTxnType.PURCHASE_RECEIPT,
    "PROD_OUTPUT": LedgerTxnType.PRODUCTION_OUTPUT,
    "PRODUCTION_OUTPUT": LedgerTxnType.PRODUCTION_OUTPUT,
    "CREDIT_NOTE_RETURN": LedgerTxnType.CREDIT_NOTE_RETURN,
    "RETURN": LedgerTxnType.CREDIT_NOTE_RETURN,
    "ADJUSTMENT_IN": LedgerTxnType.ADJUSTMENT_IN,
}

OUTWARD_TXN_MAP: dict[str, LedgerTxnType] = {
    "PROD_ISSUE": LedgerTxnType.PRODUCTION_CONSUMPTION,
    "PRODUCTION_CONSUMPTION": LedgerTxnType.PRODUCTION_CONSUMPTION,
    "PROD_WASTAGE": LedgerTxnType.ADJUSTMENT_OUT,
    "WASTAGE": LedgerTxnType.ADJUSTMENT_OUT,
    "ADJUSTMENT_OUT": LedgerTxnType.ADJUSTMENT_OUT,
    "DISPATCH": LedgerTxnType.SALE_DISPATCH,
    "SALE_DISPATCH": LedgerTxnType.SALE_DISPATCH,
}


# ---------------------------------------------------------------------------
# Dataclasses for Service Results
# ---------------------------------------------------------------------------
@dataclasses.dataclass(frozen=True)
class LiveStockResult:
    item_id: uuid.UUID
    sku: str
    name: str
    item_type: ItemType
    qty_base: Decimal
    qty_display: Decimal
    base_unit: str
    display_unit: str
    conversion_factor: Decimal


@dataclasses.dataclass(frozen=True)
class LayerAllocation:
    layer_id: uuid.UUID
    batch_code: str | None
    expiry_date: date | None
    allocated_qty_base: Decimal
    unit_cost_base: Decimal
    line_cost: Decimal
    consumption_id: uuid.UUID


@dataclasses.dataclass(frozen=True)
class FifoConsumptionResult:
    item_id: uuid.UUID
    qty_consumed_base: Decimal
    total_cost: Decimal
    weighted_unit_cost: Decimal
    allocations: list[LayerAllocation]
    ledger_entry: StockLedger


# ---------------------------------------------------------------------------
# 1. LIVE LEDGER STOCK QUERY
# ---------------------------------------------------------------------------
def get_live_stock(db: Session, item_id: uuid.UUID) -> LiveStockResult:
    """Dynamically query live stock by summing qty_delta_base from stock_ledger.

    STRICT RULE: Never reads or stores a mutable stock column.
    Returns exact Decimal values with display conversions.
    """
    item = db.get(Item, item_id)
    if item is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=f"Item {item_id} not found.")

    qty_base = db.scalar(
        select(func.coalesce(func.sum(StockLedger.qty_delta_base), Decimal("0.0000")))
        .where(StockLedger.item_id == item_id)
    ) or Decimal("0.0000")

    conversion = item.conversion_factor if item.conversion_factor > 0 else Decimal("1.0000")
    qty_display = (qty_base / conversion).quantize(Decimal("0.0001"))

    return LiveStockResult(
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


# ---------------------------------------------------------------------------
# 2. DEADLOCK-FREE PESSIMISTIC LOCKING
# ---------------------------------------------------------------------------
def lock_items_for_mutation(db: Session, item_ids: list[uuid.UUID] | set[uuid.UUID]) -> list[uuid.UUID]:
    """Acquire pessimistic row-level locks on Item rows in deterministic ascending order.

    Deadlock Prevention Guarantee:
    All concurrent operations touch items in the exact same order (sorted(set(item_ids))),
    guaranteeing cycle-free lock acquisition across distributed threads.
    """
    sorted_ids = sorted(set(item_ids))
    if not sorted_ids:
        return []

    stmt = (
        select(Item.id)
        .where(Item.id.in_(sorted_ids))
        .order_by(Item.id.asc())
        .with_for_update()
    )
    locked_ids = db.scalars(stmt).all()
    return list(locked_ids)


# ---------------------------------------------------------------------------
# 3. INWARD STOCK & LAYER CREATION
# ---------------------------------------------------------------------------
def record_inward_movement(
    db: Session,
    *,
    item_id: uuid.UUID,
    txn_type: str | LedgerTxnType,
    qty_display: Decimal | None = None,
    qty_base: Decimal | None = None,
    unit_cost_display: Decimal | None = None,
    unit_cost_base: Decimal | None = None,
    batch_code: str | None = None,
    expiry_date: date | None = None,
    ref_type: str | None = None,
    ref_id: uuid.UUID | None = None,
    created_by: uuid.UUID,
) -> tuple[StockLedger, FifoCostLayer]:
    """Record an inward stock movement (OPENING, PURCHASE, PROD_OUTPUT, RETURN).

    - Converts display inputs to exact Decimal base values.
    - Appends a positive entry to stock_ledger.
    - Inserts a new FifoCostLayer with initial_qty_base = remaining_qty_base.
    - Uses db.flush() exclusively (no internal db.commit()).
    """
    item = db.get(Item, item_id)
    if item is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=f"Item {item_id} not found.")

    # Determine LedgerTxnType
    if isinstance(txn_type, LedgerTxnType):
        resolved_type = txn_type
    else:
        norm_key = str(txn_type).upper().strip()
        if norm_key not in INWARD_TXN_MAP:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=f"Invalid inward transaction type: '{txn_type}'. Valid: {list(INWARD_TXN_MAP.keys())}",
            )
        resolved_type = INWARD_TXN_MAP[norm_key]

    # Resolve Quantity in base units
    if qty_base is None:
        if qty_display is None:
            raise ValueError("Either qty_base or qty_display must be provided.")
        resolved_qty_base = (qty_display * item.conversion_factor).quantize(Decimal("0.0001"))
    else:
        resolved_qty_base = Decimal(str(qty_base)).quantize(Decimal("0.0001"))

    if resolved_qty_base <= Decimal("0.0000"):
        raise ValueError("Inward quantity must be strictly positive.")

    # Resolve Unit Cost in base units (6 decimals)
    if unit_cost_base is None:
        if unit_cost_display is None:
            resolved_unit_cost_base = Decimal("0.000001")
        else:
            resolved_unit_cost_base = (Decimal(str(unit_cost_display)) / item.conversion_factor).quantize(Decimal("0.000001"))
    else:
        resolved_unit_cost_base = Decimal(str(unit_cost_base)).quantize(Decimal("0.000001"))

    if resolved_unit_cost_base <= Decimal("0.000000"):
        resolved_unit_cost_base = Decimal("0.000001")

    # 1. Append to stock_ledger
    ledger_entry = StockLedger(
        item_id=item.id,
        qty_delta_base=resolved_qty_base,
        unit_cost_base=resolved_unit_cost_base,
        txn_type=resolved_type,
        batch_code=batch_code,
        ref_type=ref_type or resolved_type.value,
        ref_id=ref_id,
        created_by=created_by,
        created_at=datetime.now(timezone.utc),
    )
    db.add(ledger_entry)

    # 2. Insert into fifo_cost_layers
    cost_layer = FifoCostLayer(
        item_id=item.id,
        initial_qty_base=resolved_qty_base,
        remaining_qty_base=resolved_qty_base,
        unit_cost_base=resolved_unit_cost_base,
        batch_code=batch_code,
        expiry_date=expiry_date,
        ref_type=ref_type or resolved_type.value,
        ref_id=ref_id,
        created_at=datetime.now(timezone.utc),
    )
    db.add(cost_layer)

    db.flush()
    return ledger_entry, cost_layer


# ---------------------------------------------------------------------------
# 4. OUTWARD STOCK, NEGATIVE-STOCK PREVENTION & TRUE FIFO/FEFO DEPLETION
# ---------------------------------------------------------------------------
def consume_stock_fifo(
    db: Session,
    *,
    item_id: uuid.UUID,
    txn_type: str | LedgerTxnType,
    qty_display: Decimal | None = None,
    qty_base: Decimal | None = None,
    ref_type: str | None = None,
    ref_id: uuid.UUID | None = None,
    created_by: uuid.UUID,
    use_fefo: bool | None = None,
) -> FifoConsumptionResult:
    """Consume inventory via true FIFO/FEFO depletion with deadlock-free pessimistic locking.

    Invariants Enforced:
    1. Parent Item row is locked FOR UPDATE first.
    2. Available live ledger stock >= requested qty_base (raises InsufficientStockError if deficit).
    3. Active cost layers are ordered deterministically:
       - Raw Materials / Packaging (FIFO): ORDER BY created_at ASC, id ASC FOR UPDATE
       - Finished Goods (FEFO): ORDER BY expiry_date ASC NULLS LAST, created_at ASC, id ASC FOR UPDATE
    4. Exact Decimal costing with ROUND_HALF_UP rounding on line costs.
    5. Reconciliation Assert: SUM(remaining_qty_base) across active layers == SUM(qty_delta_base) in stock_ledger.
    """
    # Step 1: Pessimistic lock on parent Item row
    lock_items_for_mutation(db, [item_id])

    item = db.get(Item, item_id)
    if item is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=f"Item {item_id} not found.")

    # Determine LedgerTxnType
    if isinstance(txn_type, LedgerTxnType):
        resolved_type = txn_type
    else:
        norm_key = str(txn_type).upper().strip()
        if norm_key not in OUTWARD_TXN_MAP:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=f"Invalid outward transaction type: '{txn_type}'. Valid: {list(OUTWARD_TXN_MAP.keys())}",
            )
        resolved_type = OUTWARD_TXN_MAP[norm_key]

    # Resolve Quantity in base units
    if qty_base is None:
        if qty_display is None:
            raise ValueError("Either qty_base or qty_display must be provided.")
        resolved_qty_base = (qty_display * item.conversion_factor).quantize(Decimal("0.0001"))
    else:
        resolved_qty_base = Decimal(str(qty_base)).quantize(Decimal("0.0001"))

    if resolved_qty_base <= Decimal("0.0000"):
        raise ValueError("Outward quantity must be strictly positive.")

    # Step 2: Negative stock prevention check against live ledger balance
    live_balance = get_live_stock(db, item_id)
    if live_balance.qty_base < resolved_qty_base:
        raise InsufficientStockError(
            item_id=item.id,
            requested_qty=resolved_qty_base,
            available_qty=live_balance.qty_base,
            item_name=item.name,
            unit=item.base_unit,
        )

    # Step 3: Determine FEFO vs FIFO ordering
    # Finished goods default to FEFO unless overridden; raw materials/packaging default to FIFO
    is_fefo = use_fefo if use_fefo is not None else (item.item_type == ItemType.FINISHED_GOOD)

    layers_stmt = (
        select(FifoCostLayer)
        .where(
            FifoCostLayer.item_id == item_id,
            FifoCostLayer.remaining_qty_base > Decimal("0.0000"),
        )
    )

    if is_fefo:
        layers_stmt = layers_stmt.order_by(
            FifoCostLayer.expiry_date.asc().nullslast(),
            FifoCostLayer.created_at.asc(),
            FifoCostLayer.id.asc(),
        )
    else:
        layers_stmt = layers_stmt.order_by(
            FifoCostLayer.created_at.asc(),
            FifoCostLayer.id.asc(),
        )

    layers_stmt = layers_stmt.with_for_update()
    active_layers = db.scalars(layers_stmt).all()

    # Step 4: Deplete layers sequentially in pure Decimal
    needed = resolved_qty_base
    total_cost = Decimal("0.00")
    allocations: list[LayerAllocation] = []
    used_batch_codes: list[str] = []

    for layer in active_layers:
        available_in_layer = layer.remaining_qty_base
        take = min(needed, available_in_layer)

        # Decrement remaining quantity
        layer.remaining_qty_base = (layer.remaining_qty_base - take).quantize(Decimal("0.0001"))

        # Exact line cost rounded HALF_UP
        line_cost = (take * layer.unit_cost_base).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
        total_cost += line_cost

        # Insert FifoLayerConsumption record
        cons_record = FifoLayerConsumption(
            fifo_cost_layer_id=layer.id,
            ref_type=ref_type or resolved_type.value,
            ref_id=ref_id or uuid.uuid4(),
            qty_consumed_base=take,
            unit_cost_base=layer.unit_cost_base,
            created_at=datetime.now(timezone.utc),
        )
        db.add(cons_record)
        db.flush()

        allocations.append(
            LayerAllocation(
                layer_id=layer.id,
                batch_code=layer.batch_code,
                expiry_date=layer.expiry_date,
                allocated_qty_base=take,
                unit_cost_base=layer.unit_cost_base,
                line_cost=line_cost,
                consumption_id=cons_record.id,
            )
        )

        if layer.batch_code and layer.batch_code not in used_batch_codes:
            used_batch_codes.append(layer.batch_code)

        needed -= take
        if needed == Decimal("0.0000"):
            break

    if needed > Decimal("0.0000"):
        # Cost layer underflow safety check
        raise InsufficientStockError(
            item_id=item.id,
            requested_qty=resolved_qty_base,
            available_qty=resolved_qty_base - needed,
            item_name=item.name,
            unit=item.base_unit,
        )

    # Weighted unit cost for the outward movement (6 decimals)
    weighted_unit_cost = (total_cost / resolved_qty_base).quantize(Decimal("0.000001"))

    # Step 5: Append negative row to stock_ledger
    ledger_entry = StockLedger(
        item_id=item.id,
        qty_delta_base=-resolved_qty_base,
        unit_cost_base=weighted_unit_cost,
        txn_type=resolved_type,
        batch_code=",".join(used_batch_codes) if used_batch_codes else None,
        ref_type=ref_type or resolved_type.value,
        ref_id=ref_id,
        created_by=created_by,
        created_at=datetime.now(timezone.utc),
    )
    db.add(ledger_entry)
    db.flush()

    # Step 6: Reconciliation Invariant Check
    # Total remaining_qty_base across active layers MUST equal total qty_delta_base in stock_ledger
    total_layer_remaining = db.scalar(
        select(func.coalesce(func.sum(FifoCostLayer.remaining_qty_base), Decimal("0.0000")))
        .where(FifoCostLayer.item_id == item_id)
    ) or Decimal("0.0000")

    total_ledger_qty = db.scalar(
        select(func.coalesce(func.sum(StockLedger.qty_delta_base), Decimal("0.0000")))
        .where(StockLedger.item_id == item_id)
    ) or Decimal("0.0000")

    if total_layer_remaining != total_ledger_qty:
        raise RuntimeError(
            f"Inventory Invariant Broken for item {item.sku}: "
            f"Active layers remaining ({total_layer_remaining}) != Ledger balance ({total_ledger_qty})"
        )

    return FifoConsumptionResult(
        item_id=item.id,
        qty_consumed_base=resolved_qty_base,
        total_cost=total_cost,
        weighted_unit_cost=weighted_unit_cost,
        allocations=allocations,
        ledger_entry=ledger_entry,
    )


# ---------------------------------------------------------------------------
# 5. STOCK ADJUSTMENT (AUTHORIZED POSITIVE OR NEGATIVE CORRECTION)
# ---------------------------------------------------------------------------
@dataclasses.dataclass(frozen=True)
class StockAdjustmentResult:
    adjustment: StockAdjustment
    ledger_entry: StockLedger
    item: Item
    qty_delta_base: Decimal
    qty_delta_display: Decimal


def record_stock_adjustment(
    db: Session,
    *,
    item_id: uuid.UUID,
    reason: str,
    created_by: uuid.UUID,
    qty_delta_display: Decimal | None = None,
    qty_delta_base: Decimal | None = None,
    unit_cost_display: Decimal | None = None,
) -> StockAdjustmentResult:
    """Create an authorized stock adjustment (+in / -out), ledger entry, and FIFO layer sync."""
    lock_items_for_mutation(db, [item_id])
    item = db.get(Item, item_id)
    if item is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=f"Item {item_id} not found.")

    conv = item.conversion_factor if item.conversion_factor > Decimal("0.0000") else Decimal("1.0000")
    if qty_delta_base is None:
        if qty_delta_display is None:
            raise HTTPException(status_code=400, detail="Provide qty_delta_display or qty_delta_base.")
        resolved_delta_base = (Decimal(str(qty_delta_display)) * conv).quantize(Decimal("0.0001"))
    else:
        resolved_delta_base = Decimal(str(qty_delta_base)).quantize(Decimal("0.0001"))

    if resolved_delta_base == Decimal("0.0000"):
        raise HTTPException(status_code=400, detail="Adjustment quantity must be non-zero.")

    adj = StockAdjustment(
        item_id=item.id,
        created_by=created_by,
        qty_delta_base=resolved_delta_base,
        reason=reason.strip(),
        created_at=datetime.now(timezone.utc),
    )
    db.add(adj)
    db.flush()

    if resolved_delta_base > Decimal("0.0000"):
        # Positive adjustment creates inward ledger row + FIFO layer
        if unit_cost_display is not None:
            resolved_cost_base = (Decimal(str(unit_cost_display)) / conv).quantize(Decimal("0.000001"))
        else:
            last_layer = db.scalars(
                select(FifoCostLayer)
                .where(FifoCostLayer.item_id == item.id)
                .order_by(FifoCostLayer.created_at.desc())
            ).first()
            resolved_cost_base = last_layer.unit_cost_base if last_layer else Decimal("0.000001")

        ledger_entry, _ = record_inward_movement(
            db,
            item_id=item.id,
            txn_type=LedgerTxnType.ADJUSTMENT_IN,
            qty_base=resolved_delta_base,
            unit_cost_base=resolved_cost_base,
            batch_code=f"ADJ-{adj.id.hex[:6].upper()}",
            ref_type="STOCK_ADJUSTMENT",
            ref_id=adj.id,
            created_by=created_by,
        )
    else:
        # Negative adjustment uses strict FIFO consumption + negative-stock block
        cons = consume_stock_fifo(
            db,
            item_id=item.id,
            txn_type=LedgerTxnType.ADJUSTMENT_OUT,
            qty_base=abs(resolved_delta_base),
            ref_type="STOCK_ADJUSTMENT",
            ref_id=adj.id,
            created_by=created_by,
        )
        ledger_entry = cons.ledger_entry

    qty_delta_display_out = (resolved_delta_base / conv).quantize(Decimal("0.0001"))
    return StockAdjustmentResult(
        adjustment=adj,
        ledger_entry=ledger_entry,
        item=item,
        qty_delta_base=resolved_delta_base,
        qty_delta_display=qty_delta_display_out,
    )
