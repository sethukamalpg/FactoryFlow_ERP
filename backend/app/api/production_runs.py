"""Phase 8: Production Runs API — POST /api/production-runs,
PATCH /api/production-runs/{id}/costs, GET /api/production-runs,
GET /api/production-runs/{id}.
"""
from __future__ import annotations

import uuid
from datetime import date

from fastapi import APIRouter, Depends, Header, Query, status
from sqlalchemy.orm import Session

from app.core.database import get_db
from app.dependencies.auth import auditor_read_only_guard, require_roles
from app.models.users import User, UserRole
from app.schemas.production import (
    ProductionDemandPlanResponse,
    ProductionRunComplete,
    ProductionRunCostUpdate,
    ProductionRunCreate,
    ProductionRunListResponse,
    ProductionRunResponse,
    ProductionRunStart,
)
from app.services.audit_service import serialize_audit_data
from app.services.idempotency_service import check_idempotency, store_idempotency_response
from app.services.production_service import (
    complete_production_run,
    create_production_run,
    get_production_demand_plan,
    get_production_run_by_id,
    list_production_runs,
    start_production_run,
    update_production_run_costs,
)

router = APIRouter()

# RBAC:
# Writers: PRODUCTION, ADMIN, OWNER (403 for SALESMAN and AUDITOR)
# Readers: PRODUCTION, ADMIN, AUDITOR, OWNER (403 for SALESMAN)
_prod_writers = require_roles(UserRole.PRODUCTION, UserRole.ADMIN, UserRole.OWNER)
_prod_readers = require_roles(
    UserRole.PRODUCTION, UserRole.ADMIN, UserRole.AUDITOR, UserRole.OWNER
)


# ---------------------------------------------------------------------------
# 1. POST /api/production-runs — Create Production Run
# ---------------------------------------------------------------------------
@router.post("", response_model=ProductionRunResponse, status_code=status.HTTP_201_CREATED)
def create_production_run_endpoint(
    payload: ProductionRunCreate,
    idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
    db: Session = Depends(get_db),
    current_user: User = Depends(_prod_writers),
    _auditor_check: User = Depends(auditor_read_only_guard),
) -> ProductionRunResponse:
    """Create a new production run batch.
    - Scales dough recipe by M = (planned_packets * pack_weight_g) / base_yield_weight_g.
    - Locks involved items in ascending ID order (deadlock-free).
    - Depletes raw materials via FIFO (PROD_ISSUE).
    - Depletes good pouches (PROD_ISSUE) and damaged pouches (PROD_WASTAGE).
    - Depletes cartons used (PROD_ISSUE).
    - Checks variances against tolerance threshold:
        - raw material variance: ((actual - planned) / planned) * 100
        - yield variance: ((good_output - planned) / planned) * 100
        - pouch variance: (total_pouches - good_output) / good_output * 100
        - carton variance: (cartons_used - floor(good_output/ppc)) / floor(...) * 100
    - Calculates exact 6-decimal unit_cost_base and 2-decimal cost_per_packet.
    - Records finished goods inward movement into stock ledger & FIFO cost layers.
    - Supports Idempotency-Key header for duplicate-safe execution.
    """
    if idempotency_key:
        check_res = check_idempotency(
            db,
            client_uuid=idempotency_key,
            endpoint="/api/production-runs",
            payload=serialize_audit_data(payload.model_dump()),
            user_id=current_user.id,
        )
        if check_res.is_replayed and check_res.cached_body:
            return ProductionRunResponse.model_validate(check_res.cached_body)

    resp = create_production_run(db, payload=payload, current_user=current_user)

    if idempotency_key:
        store_idempotency_response(
            db,
            client_uuid=idempotency_key,
            response_status=201,
            response_body=resp.model_dump(),
        )

    db.commit()
    return resp


# ---------------------------------------------------------------------------
# 1b. POST /api/production-runs/start & /{id}/complete (Two-Step Floor Flow)
# ---------------------------------------------------------------------------
@router.post("/start", response_model=ProductionRunResponse, status_code=status.HTTP_201_CREATED)
def start_production_run_endpoint(
    payload: ProductionRunStart,
    idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
    db: Session = Depends(get_db),
    current_user: User = Depends(_prod_writers),
    _auditor_check: User = Depends(auditor_read_only_guard),
) -> ProductionRunResponse:
    """Start an IN_PROGRESS production run: issues raw materials from FIFO stock immediately."""
    if idempotency_key:
        check_res = check_idempotency(
            db,
            client_uuid=idempotency_key,
            endpoint="/api/production-runs/start",
            payload=serialize_audit_data(payload.model_dump()),
            user_id=current_user.id,
        )
        if check_res.is_replayed and check_res.cached_body:
            return ProductionRunResponse.model_validate(check_res.cached_body)

    resp = start_production_run(db, payload=payload, current_user=current_user)
    if idempotency_key:
        store_idempotency_response(
            db,
            client_uuid=idempotency_key,
            response_status=201,
            response_body=resp.model_dump(),
        )
    db.commit()
    return resp


@router.post("/{id}/complete", response_model=ProductionRunResponse, status_code=status.HTTP_200_OK)
def complete_production_run_endpoint(
    id: uuid.UUID,
    payload: ProductionRunComplete,
    db: Session = Depends(get_db),
    current_user: User = Depends(_prod_writers),
    _auditor_check: User = Depends(auditor_read_only_guard),
) -> ProductionRunResponse:
    """Complete an IN_PROGRESS production run with actual good output, damaged pouches, cartons & overheads."""
    resp = complete_production_run(db, run_id=id, payload=payload, current_user=current_user)
    db.commit()
    return resp


# ---------------------------------------------------------------------------
# 2. PATCH /api/production-runs/{id}/costs — Update Labour & Overhead
# ---------------------------------------------------------------------------
@router.patch("/{id}/costs", response_model=ProductionRunResponse, status_code=status.HTTP_200_OK)
def update_production_costs_endpoint(
    id: uuid.UUID,
    payload: ProductionRunCostUpdate,
    db: Session = Depends(get_db),
    current_user: User = Depends(_prod_writers),
    _auditor_check: User = Depends(auditor_read_only_guard),
) -> ProductionRunResponse:
    """Attaches or updates labour_cost and overhead_cost for Section 5 Step 8.
    Atomically recomputes total_batch_cost, 6-decimal unit_cost_base, 2-decimal cost_per_packet,
    updates the batch's PROD_OUTPUT row in fifo_cost_layers, and logs an audit trail event.
    """
    resp = update_production_run_costs(db, run_id=id, payload=payload, current_user=current_user)
    db.commit()
    return resp


# ---------------------------------------------------------------------------
# 1b. POST /api/production-runs/start & /{id}/complete (Two-Step Floor Flow)
# ---------------------------------------------------------------------------
@router.post("/start", response_model=ProductionRunResponse, status_code=status.HTTP_201_CREATED)
def start_production_run_endpoint(
    payload: ProductionRunStart,
    idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
    db: Session = Depends(get_db),
    current_user: User = Depends(_prod_writers),
    _auditor_check: User = Depends(auditor_read_only_guard),
) -> ProductionRunResponse:
    """Start an IN_PROGRESS production run: issues raw materials from FIFO stock immediately."""
    if idempotency_key:
        check_res = check_idempotency(
            db,
            client_uuid=idempotency_key,
            endpoint="/api/production-runs/start",
            payload=serialize_audit_data(payload.model_dump()),
            user_id=current_user.id,
        )
        if check_res.is_replayed and check_res.cached_body:
            return ProductionRunResponse.model_validate(check_res.cached_body)

    resp = start_production_run(db, payload=payload, current_user=current_user)
    if idempotency_key:
        store_idempotency_response(
            db,
            client_uuid=idempotency_key,
            response_status=201,
            response_body=resp.model_dump(),
        )
    db.commit()
    return resp


@router.post("/{id}/complete", response_model=ProductionRunResponse, status_code=status.HTTP_200_OK)
def complete_production_run_endpoint(
    id: uuid.UUID,
    payload: ProductionRunComplete,
    db: Session = Depends(get_db),
    current_user: User = Depends(_prod_writers),
    _auditor_check: User = Depends(auditor_read_only_guard),
) -> ProductionRunResponse:
    """Complete an IN_PROGRESS production run with actual good output, damaged pouches, cartons & overheads."""
    resp = complete_production_run(db, run_id=id, payload=payload, current_user=current_user)
    db.commit()
    return resp


# ---------------------------------------------------------------------------
# 3. GET /api/production-runs — List Production Runs (Paginated & Filterable)
# ---------------------------------------------------------------------------
@router.get("", response_model=ProductionRunListResponse, status_code=status.HTTP_200_OK)
def list_production_runs_endpoint(
    product_variant_id: uuid.UUID | None = None,
    status: str | None = None,
    batch_code: str | None = None,
    is_flagged: bool | None = None,
    start_date: date | None = None,
    end_date: date | None = None,
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=50, ge=1, le=200),
    db: Session = Depends(get_db),
    current_user: User = Depends(_prod_readers),
) -> ProductionRunListResponse:
    """List all production runs with filters by variant, status, batch code,
    flagged variance, and date range.
    """
    return list_production_runs(
        db,
        product_variant_id=product_variant_id,
        status_filter=status,
        batch_code=batch_code,
        is_flagged=is_flagged,
        start_date=start_date,
        end_date=end_date,
        page=page,
        page_size=page_size,
    )


# ---------------------------------------------------------------------------
# 3b. GET /api/production-runs/demand-plan — Pending Order Demand Planner
# ---------------------------------------------------------------------------
@router.get("/demand-plan", response_model=ProductionDemandPlanResponse, status_code=status.HTTP_200_OK)
def get_production_demand_plan_endpoint(
    db: Session = Depends(get_db),
    current_user: User = Depends(_prod_readers),
) -> ProductionDemandPlanResponse:
    """Calculate recommended production batches from open pending orders minus live FG stock."""
    return get_production_demand_plan(db)


# ---------------------------------------------------------------------------
# 4. GET /api/production-runs/{id} — Retrieve Full Batch Sheet
# ---------------------------------------------------------------------------
@router.get("/{id}", response_model=ProductionRunResponse, status_code=status.HTTP_200_OK)
def get_production_run_endpoint(
    id: uuid.UUID,
    db: Session = Depends(get_db),
    current_user: User = Depends(_prod_readers),
) -> ProductionRunResponse:
    """Retrieve full batch sheet for a production run including consumed inputs,
    FIFO cost breakdown, variances, flags, batch code, expiry date, unit cost, and gross margin %.
    """
    return get_production_run_by_id(db, run_id=id)
