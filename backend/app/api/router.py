from fastapi import APIRouter
from app.api.health import router as health_router
from app.api.auth import router as auth_router

api_router = APIRouter()

# Core system health & heartbeat
api_router.include_router(health_router, prefix="", tags=["System Health"])

# Authentication & RBAC
api_router.include_router(auth_router, prefix="/auth", tags=["Authentication"])

# Audit Logs
from app.api.audit import router as audit_router
api_router.include_router(audit_router, prefix="/audit-logs", tags=["Audit Logs"])

# Master Data & Versioned BOMs (Phase 5)
from app.api.items import router as items_router
from app.api.product_variants import router as variants_router
from app.api.customers import router as customers_router
from app.api.suppliers import router as suppliers_router
from app.api.boms import router as boms_router

api_router.include_router(items_router, prefix="/items", tags=["Items"])
api_router.include_router(variants_router, prefix="/product-variants", tags=["Product Variants"])
api_router.include_router(customers_router, prefix="/customers", tags=["Customers"])
api_router.include_router(suppliers_router, prefix="/suppliers", tags=["Suppliers"])
api_router.include_router(boms_router, prefix="/boms", tags=["BOMs & Recipes"])

# Inventory Ledger & FIFO Costing Engine (Phase 6)
from app.api.inventory import router as inventory_router
api_router.include_router(inventory_router, prefix="/inventory", tags=["Inventory"])

# Purchases & Supplier Ledger (Phase 7)
from app.api.purchases import router as purchases_router
api_router.include_router(purchases_router, prefix="/purchases", tags=["Purchases"])

# Production Runs & Costing Engine (Phase 8)
from app.api.production_runs import router as production_runs_router
api_router.include_router(production_runs_router, prefix="/production-runs", tags=["Production Runs"])


