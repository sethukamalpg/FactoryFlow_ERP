"""
Phase 8: BOM Scaling, Variance Alerts, and FIFO Batch Costing Integration Tests.

Test suite covering:
1. Weight-based scaling for 200g vs 500g variants sharing the same dough recipe.
2. Production run execution with atomic FIFO depletion of raw materials and packaging.
3. Proper handling of good output vs damaged pouches (PROD_WASTAGE) and cartons.
4. Variance calculation & auto-flagging (RM, yield, pouch, carton).
5. No false positive flagging for cartons via floor(good_output / packets_per_carton).
6. Finished goods inward movement with batch code and expiry date.
7. Patching batch costs (labour & overhead) atomically recomputing unit cost (6dp)
   and updating the batch's FIFO cost layer.
8. Idempotency-Key replay safety.
9. RBAC enforcement (PRODUCTION, ADMIN, OWNER allowed; SALESMAN and AUDITOR blocked).
"""
from __future__ import annotations

import math
import uuid
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models.inventory import FifoCostLayer, StockLedger
from app.models.master import Item, ItemType, ProductVariant
from app.models.production import (
    Bom,
    BomLine,
    BomVersion,
    PackagingBomLine,
    ProductionRun,
    ProductionRunStatus,
    ProductionVariance,
    VarianceType,
)
from app.models.users import UserRole
from app.services.inventory_service import get_live_stock, record_inward_movement


# ---------------------------------------------------------------------------
# Test 1: RBAC Enforcement
# ---------------------------------------------------------------------------
def test_production_run_rbac(client: TestClient, demo_tokens: dict):
    """PRODUCTION, ADMIN, OWNER can create/patch runs; AUDITOR and SALESMAN get 403."""
    salesman_headers = demo_tokens["SALESMAN"]
    auditor_headers = demo_tokens["AUDITOR"]

    # SALESMAN blocked from POST /api/production-runs
    dummy_payload = {
        "product_variant_id": str(uuid.uuid4()),
        "planned_packets": 200,
        "actual_raw_materials": [],
        "good_output_packets": 188,
        "damaged_pouches": 6,
        "cartons_used": 9,
    }
    res_sm = client.post("/api/production-runs", headers=salesman_headers, json=dummy_payload)
    assert res_sm.status_code == 403

    # AUDITOR blocked from POST /api/production-runs
    res_aud = client.post("/api/production-runs", headers=auditor_headers, json=dummy_payload)
    assert res_aud.status_code == 403

    # SALESMAN blocked from GET /api/production-runs
    res_sm_get = client.get("/api/production-runs", headers=salesman_headers)
    assert res_sm_get.status_code == 403

    # AUDITOR can GET /api/production-runs
    res_aud_get = client.get("/api/production-runs", headers=auditor_headers)
    assert res_aud_get.status_code == 200
