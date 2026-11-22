"""Phase 10: Customer Payments & Receivables API.
Endpoints:
- POST /api/payments
- GET /api/customers/{id}/receivables
"""
from __future__ import annotations

import uuid

from fastapi import APIRouter, Depends, status
from sqlalchemy.orm import Session

from app.core.database import get_db
from app.dependencies.auth import auditor_read_only_guard, require_roles
from app.models.users import User, UserRole
from app.schemas.sales import CustomerReceivablesSummary, PaymentCreate, PaymentResponse
from app.services.sales_service import get_customer_receivables, record_payment

router = APIRouter()

_payment_writers = require_roles(UserRole.ADMIN, UserRole.OWNER)
_receivable_readers = require_roles(UserRole.ADMIN, UserRole.OWNER, UserRole.AUDITOR, UserRole.SALESMAN)


# ---------------------------------------------------------------------------
# 1. POST /api/payments — Record Customer Payment
# ---------------------------------------------------------------------------
@router.post("", response_model=PaymentResponse, status_code=status.HTTP_201_CREATED)
def record_payment_endpoint(
    payload: PaymentCreate,
    db: Session = Depends(get_db),
    current_user: User = Depends(_payment_writers),
    _auditor_check: User = Depends(auditor_read_only_guard),
) -> PaymentResponse:
    """Record a full or partial customer payment against an invoice.
    Enforces balance_due boundary and logs an audit trail event.
    """
    resp = record_payment(db, payload=payload, current_user=current_user)
    db.commit()
    return resp


# ---------------------------------------------------------------------------
# 2. GET /api/customers/{id}/receivables — Outstanding Balance & Aging
# ---------------------------------------------------------------------------
@router.get("/receivables/{customer_id}", response_model=CustomerReceivablesSummary, status_code=status.HTTP_200_OK)
def get_customer_receivables_endpoint(
    customer_id: uuid.UUID,
    db: Session = Depends(get_db),
    current_user: User = Depends(_receivable_readers),
) -> CustomerReceivablesSummary:
    """Retrieve complete receivables summary for a customer with outstanding balance
    and invoice aging breakdown.
    """
    return get_customer_receivables(db, customer_id=customer_id)
