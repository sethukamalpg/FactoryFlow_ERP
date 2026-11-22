"""Suppliers API router: CRUD + soft-deactivate + filtering + purchase history."""
from __future__ import annotations

import math
import uuid
from datetime import date

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session

from app.core.database import get_db
from app.dependencies.auth import auditor_read_only_guard, require_roles
from app.models.master import Supplier
from app.models.purchase import Purchase
from app.models.users import User, UserRole
from app.schemas.master import (
    SupplierCreate,
    SupplierListResponse,
    SupplierResponse,
    SupplierUpdate,
)
from app.schemas.purchase import SupplierPurchaseSummary
from app.services.audit_service import model_to_audit_dict, record_audit_event

router = APIRouter()

# SALESMAN has NO access to suppliers -> 403
_read_users = require_roles(UserRole.ADMIN, UserRole.OWNER, UserRole.PRODUCTION, UserRole.AUDITOR)
_write_users = require_roles(UserRole.ADMIN, UserRole.OWNER)


@router.post("", response_model=SupplierResponse, status_code=status.HTTP_201_CREATED)
def create_supplier(
    supp_in: SupplierCreate,
    db: Session = Depends(get_db),
    current_user: User = Depends(_write_users),
    _auditor_check: User = Depends(auditor_read_only_guard),
) -> SupplierResponse:
    supplier = Supplier(
        name=supp_in.name,
        gstin=supp_in.gstin,
        state_code=supp_in.state_code.upper(),
        contact_name=supp_in.contact_name,
        phone=supp_in.phone,
        email=supp_in.email,
        address=supp_in.address,
        is_active=supp_in.is_active,
    )
    db.add(supplier)
    db.flush()

    record_audit_event(
        db,
        action="CREATE",
        entity_type="suppliers",
        entity_id=str(supplier.id),
        user_id=current_user.id,
        role=current_user.role.value,
        after_json=model_to_audit_dict(supplier),
    )
    db.commit()
    db.refresh(supplier)
    return SupplierResponse.model_validate(supplier)


@router.get("", response_model=SupplierListResponse, status_code=status.HTTP_200_OK)
def list_suppliers(
    state_code: str | None = None,
    search: str | None = None,
    is_active: bool | None = None,
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=50, ge=1, le=200),
    db: Session = Depends(get_db),
    current_user: User = Depends(_read_users),
) -> SupplierListResponse:
    stmt = select(Supplier)

    if is_active is not None:
        stmt = stmt.where(Supplier.is_active == is_active)

    if state_code:
        stmt = stmt.where(Supplier.state_code == state_code.upper())
    if search:
        term = f"%{search.strip()}%"
        stmt = stmt.where(or_(Supplier.name.ilike(term), Supplier.gstin.ilike(term)))

    count_stmt = select(func.count()).select_from(stmt.subquery())
    total = db.scalar(count_stmt) or 0

    offset = (page - 1) * page_size
    items_stmt = stmt.order_by(Supplier.name.asc()).offset(offset).limit(page_size)
    suppliers = db.scalars(items_stmt).all()

    total_pages = math.ceil(total / page_size) if total > 0 else 0

    return SupplierListResponse(
        items=[SupplierResponse.model_validate(s) for s in suppliers],
        total=total,
        page=page,
        page_size=page_size,
        total_pages=total_pages,
    )


@router.get("/{id}", response_model=SupplierResponse, status_code=status.HTTP_200_OK)
def get_supplier(
    id: uuid.UUID,
    db: Session = Depends(get_db),
    current_user: User = Depends(_read_users),
) -> SupplierResponse:
    supplier = db.get(Supplier, id)
    if supplier is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Supplier not found")
    return SupplierResponse.model_validate(supplier)


@router.put("/{id}", response_model=SupplierResponse, status_code=status.HTTP_200_OK)
def update_supplier(
    id: uuid.UUID,
    supp_in: SupplierUpdate,
    db: Session = Depends(get_db),
    current_user: User = Depends(_write_users),
    _auditor_check: User = Depends(auditor_read_only_guard),
) -> SupplierResponse:
    supplier = db.get(Supplier, id)
    if supplier is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Supplier not found")

    before_dict = model_to_audit_dict(supplier)

    if supp_in.name is not None:
        supplier.name = supp_in.name
    if supp_in.gstin is not None:
        supplier.gstin = supp_in.gstin
    if supp_in.state_code is not None:
        supplier.state_code = supp_in.state_code.upper()
    if supp_in.contact_name is not None:
        supplier.contact_name = supp_in.contact_name
    if supp_in.phone is not None:
        supplier.phone = supp_in.phone
    if supp_in.email is not None:
        supplier.email = supp_in.email
    if supp_in.address is not None:
        supplier.address = supp_in.address
    if supp_in.is_active is not None:
        supplier.is_active = supp_in.is_active

    db.flush()
    record_audit_event(
        db,
        action="UPDATE",
        entity_type="suppliers",
        entity_id=str(supplier.id),
        user_id=current_user.id,
        role=current_user.role.value,
        before_json=before_dict,
        after_json=model_to_audit_dict(supplier),
    )
    db.commit()
    db.refresh(supplier)
    return SupplierResponse.model_validate(supplier)


@router.patch("/{id}/deactivate", response_model=SupplierResponse, status_code=status.HTTP_200_OK)
@router.delete("/{id}", response_model=SupplierResponse, status_code=status.HTTP_200_OK)
def deactivate_supplier(
    id: uuid.UUID,
    db: Session = Depends(get_db),
    current_user: User = Depends(_write_users),
    _auditor_check: User = Depends(auditor_read_only_guard),
) -> SupplierResponse:
    supplier = db.get(Supplier, id)
    if supplier is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Supplier not found")

    before_dict = model_to_audit_dict(supplier)
    supplier.is_active = False
    db.flush()

    record_audit_event(
        db,
        action="UPDATE",
        entity_type="suppliers",
        entity_id=str(supplier.id),
        user_id=current_user.id,
        role=current_user.role.value,
        before_json=before_dict,
        after_json=model_to_audit_dict(supplier),
    )
    db.commit()
    db.refresh(supplier)
    return SupplierResponse.model_validate(supplier)


# ---------------------------------------------------------------------------
# Supplier Purchase History: GET /api/suppliers/{id}/purchases
# ---------------------------------------------------------------------------
@router.get("/{id}/purchases", response_model=SupplierPurchaseSummary, status_code=status.HTTP_200_OK)
def get_supplier_purchases(
    id: uuid.UUID,
    start_date: date | None = None,
    end_date: date | None = None,
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=50, ge=1, le=200),
    db: Session = Depends(get_db),
    current_user: User = Depends(_read_users),
) -> SupplierPurchaseSummary:
    """Get purchase history and payable summary for a supplier.
    Accessible by PRODUCTION, ADMIN, AUDITOR, OWNER (403 for SALESMAN).
    """
    supplier = db.get(Supplier, id)
    if supplier is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Supplier not found")

    # Import lazily to avoid circular imports
    from app.api.purchases import _hydrate_purchase

    stmt = select(Purchase).where(Purchase.supplier_id == id)
    if start_date:
        stmt = stmt.where(Purchase.purchase_date >= start_date)
    if end_date:
        stmt = stmt.where(Purchase.purchase_date <= end_date)

    # Total count and grand total across all (unfiltered-by-page) results
    all_stmt = stmt
    total = db.scalar(select(func.count()).select_from(all_stmt.subquery())) or 0
    total_grand_total = db.scalar(
        select(func.coalesce(func.sum(Purchase.total_amount), 0)).where(
            Purchase.supplier_id == id
        )
    ) or 0

    from decimal import Decimal
    total_grand_total = Decimal(str(total_grand_total))

    offset = (page - 1) * page_size
    purchases = db.scalars(
        stmt.order_by(Purchase.purchase_date.desc(), Purchase.created_at.desc())
        .offset(offset).limit(page_size)
    ).all()

    return SupplierPurchaseSummary(
        supplier_id=supplier.id,
        supplier_name=supplier.name,
        supplier_state_code=supplier.state_code,
        total_purchases=total,
        total_grand_total=total_grand_total,
        purchases=[_hydrate_purchase(db, p) for p in purchases],
        total=total,
        page=page,
        page_size=page_size,
        total_pages=math.ceil(total / page_size) if total > 0 else 0,
    )
