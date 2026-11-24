"""Customers API router: CRUD + soft-deactivate + filtering."""
from __future__ import annotations

import math
import uuid
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session

from app.core.database import get_db
from app.dependencies.auth import auditor_read_only_guard, require_roles
from app.models.master import Customer, CustomerType
from app.models.users import User, UserRole
from app.schemas.master import (
    CustomerCreate,
    CustomerListResponse,
    CustomerResponse,
    CustomerUpdate,
)
from app.services.audit_service import model_to_audit_dict, record_audit_event

router = APIRouter()

_read_users = require_roles(UserRole.ADMIN, UserRole.OWNER, UserRole.AUDITOR, UserRole.SALESMAN)
_write_users = require_roles(UserRole.ADMIN, UserRole.OWNER)


@router.post("", response_model=CustomerResponse, status_code=status.HTTP_201_CREATED)
def create_customer(
    cust_in: CustomerCreate,
    db: Session = Depends(get_db),
    current_user: User = Depends(_write_users),
    _auditor_check: User = Depends(auditor_read_only_guard),
) -> CustomerResponse:
    customer = Customer(
        name=cust_in.name,
        customer_type=cust_in.customer_type,
        state_code=cust_in.state_code.upper(),
        gstin=cust_in.gstin,
        credit_limit=cust_in.credit_limit,
        phone=cust_in.phone,
        email=cust_in.email,
        address=cust_in.address,
        is_active=cust_in.is_active,
    )
    db.add(customer)
    db.flush()

    record_audit_event(
        db,
        action="CREATE",
        entity_type="customers",
        entity_id=str(customer.id),
        user_id=current_user.id,
        role=current_user.role.value,
        after_json=model_to_audit_dict(customer),
    )
    db.commit()
    db.refresh(customer)
    return CustomerResponse.model_validate(customer)


# ---------------------------------------------------------------------------
# Customer Receivables Summary (Phase 10)
# ---------------------------------------------------------------------------
from app.schemas.sales import CustomerReceivablesSummary
from app.services.sales_service import get_customer_receivables


@router.get("/{id}/receivables", response_model=CustomerReceivablesSummary, status_code=status.HTTP_200_OK)
def get_customer_receivables_route(
    id: uuid.UUID,
    db: Session = Depends(get_db),
    current_user: User = Depends(_read_users),
) -> CustomerReceivablesSummary:
    """Retrieve full receivables ledger and invoice aging for a customer."""
    return get_customer_receivables(db, customer_id=id)


# ---------------------------------------------------------------------------
# Customer Receivables Summary (Phase 10)
# ---------------------------------------------------------------------------
from app.schemas.sales import CustomerReceivablesSummary
from app.services.sales_service import get_customer_receivables


@router.get("/{id}/receivables", response_model=CustomerReceivablesSummary, status_code=status.HTTP_200_OK)
def get_customer_receivables_route(
    id: uuid.UUID,
    db: Session = Depends(get_db),
    current_user: User = Depends(_read_users),
) -> CustomerReceivablesSummary:
    """Retrieve full receivables ledger and invoice aging for a customer."""
    return get_customer_receivables(db, customer_id=id)



@router.get("", response_model=CustomerListResponse, status_code=status.HTTP_200_OK)
def list_customers(
    state_code: str | None = None,
    customer_type: CustomerType | None = None,
    search: str | None = None,
    is_active: bool | None = None,
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=50, ge=1, le=200),
    db: Session = Depends(get_db),
    current_user: User = Depends(_read_users),
) -> CustomerListResponse:
    stmt = select(Customer)

    if current_user.role == UserRole.SALESMAN:
        stmt = stmt.where(Customer.is_active == True)  # noqa: E712
    elif is_active is not None:
        stmt = stmt.where(Customer.is_active == is_active)

    if state_code:
        stmt = stmt.where(Customer.state_code == state_code.upper())
    if customer_type is not None:
        stmt = stmt.where(Customer.customer_type == customer_type)
    if search:
        term = f"%{search.strip()}%"
        stmt = stmt.where(or_(Customer.name.ilike(term), Customer.gstin.ilike(term)))

    count_stmt = select(func.count()).select_from(stmt.subquery())
    total = db.scalar(count_stmt) or 0

    offset = (page - 1) * page_size
    items_stmt = stmt.order_by(Customer.name.asc()).offset(offset).limit(page_size)
    customers = db.scalars(items_stmt).all()

    total_pages = math.ceil(total / page_size) if total > 0 else 0

    return CustomerListResponse(
        items=[CustomerResponse.model_validate(c) for c in customers],
        total=total,
        page=page,
        page_size=page_size,
        total_pages=total_pages,
    )


@router.get("/{id}", response_model=CustomerResponse, status_code=status.HTTP_200_OK)
def get_customer(
    id: uuid.UUID,
    db: Session = Depends(get_db),
    current_user: User = Depends(_read_users),
) -> CustomerResponse:
    customer = db.get(Customer, id)
    if customer is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Customer not found")
    if current_user.role == UserRole.SALESMAN and not customer.is_active:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Customer not found")
    return CustomerResponse.model_validate(customer)


# ---------------------------------------------------------------------------
# Customer Receivables Summary (Phase 10)
# ---------------------------------------------------------------------------
from app.schemas.sales import CustomerReceivablesSummary
from app.services.sales_service import get_customer_receivables


@router.get("/{id}/receivables", response_model=CustomerReceivablesSummary, status_code=status.HTTP_200_OK)
def get_customer_receivables_route(
    id: uuid.UUID,
    db: Session = Depends(get_db),
    current_user: User = Depends(_read_users),
) -> CustomerReceivablesSummary:
    """Retrieve full receivables ledger and invoice aging for a customer."""
    return get_customer_receivables(db, customer_id=id)


@router.put("/{id}", response_model=CustomerResponse, status_code=status.HTTP_200_OK)
def update_customer(
    id: uuid.UUID,
    cust_in: CustomerUpdate,
    db: Session = Depends(get_db),
    current_user: User = Depends(_write_users),
    _auditor_check: User = Depends(auditor_read_only_guard),
) -> CustomerResponse:
    customer = db.get(Customer, id)
    if customer is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Customer not found")

    before_dict = model_to_audit_dict(customer)

    if cust_in.name is not None:
        customer.name = cust_in.name
    if cust_in.customer_type is not None:
        customer.customer_type = cust_in.customer_type
    if cust_in.state_code is not None:
        customer.state_code = cust_in.state_code.upper()
    if cust_in.gstin is not None:
        customer.gstin = cust_in.gstin
    if cust_in.credit_limit is not None:
        customer.credit_limit = cust_in.credit_limit
    if cust_in.phone is not None:
        customer.phone = cust_in.phone
    if cust_in.email is not None:
        customer.email = cust_in.email
    if cust_in.address is not None:
        customer.address = cust_in.address
    if cust_in.is_active is not None:
        customer.is_active = cust_in.is_active

    db.flush()
    record_audit_event(
        db,
        action="UPDATE",
        entity_type="customers",
        entity_id=str(customer.id),
        user_id=current_user.id,
        role=current_user.role.value,
        before_json=before_dict,
        after_json=model_to_audit_dict(customer),
    )
    db.commit()
    db.refresh(customer)
    return CustomerResponse.model_validate(customer)


# ---------------------------------------------------------------------------
# Customer Receivables Summary (Phase 10)
# ---------------------------------------------------------------------------
from app.schemas.sales import CustomerReceivablesSummary
from app.services.sales_service import get_customer_receivables


@router.get("/{id}/receivables", response_model=CustomerReceivablesSummary, status_code=status.HTTP_200_OK)
def get_customer_receivables_route(
    id: uuid.UUID,
    db: Session = Depends(get_db),
    current_user: User = Depends(_read_users),
) -> CustomerReceivablesSummary:
    """Retrieve full receivables ledger and invoice aging for a customer."""
    return get_customer_receivables(db, customer_id=id)


@router.patch("/{id}/deactivate", response_model=CustomerResponse, status_code=status.HTTP_200_OK)
@router.delete("/{id}", response_model=CustomerResponse, status_code=status.HTTP_200_OK)
def deactivate_customer(
    id: uuid.UUID,
    db: Session = Depends(get_db),
    current_user: User = Depends(_write_users),
    _auditor_check: User = Depends(auditor_read_only_guard),
) -> CustomerResponse:
    customer = db.get(Customer, id)
    if customer is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Customer not found")

    before_dict = model_to_audit_dict(customer)
    customer.is_active = False
    db.flush()

    record_audit_event(
        db,
        action="UPDATE",
        entity_type="customers",
        entity_id=str(customer.id),
        user_id=current_user.id,
        role=current_user.role.value,
        before_json=before_dict,
        after_json=model_to_audit_dict(customer),
    )
    db.commit()
    db.refresh(customer)
    return CustomerResponse.model_validate(customer)


# ---------------------------------------------------------------------------
# Customer Receivables Summary (Phase 10)
# ---------------------------------------------------------------------------
from app.schemas.sales import CustomerReceivablesSummary
from app.services.sales_service import get_customer_receivables


@router.get("/{id}/receivables", response_model=CustomerReceivablesSummary, status_code=status.HTTP_200_OK)
def get_customer_receivables_route(
    id: uuid.UUID,
    db: Session = Depends(get_db),
    current_user: User = Depends(_read_users),
) -> CustomerReceivablesSummary:
    """Retrieve full receivables ledger and invoice aging for a customer."""
    return get_customer_receivables(db, customer_id=id)

