"""
FactoryFlow ERP — SQLAlchemy Models
Import order matters: base models first, then models with FKs pointing to them.
All models must be imported here so Alembic autogenerate sees them.
"""

from app.models.users import User, UserRole  # noqa: F401
from app.models.master import (  # noqa: F401
    Supplier, Customer, Item, ProductVariant,
    ItemType, CustomerType,
)
from app.models.production import (  # noqa: F401
    Bom, BomVersion, BomLine, PackagingBomLine,
    ProductionRun, ProductionConsumption, ProductionVariance,
    ProductionRunStatus, VarianceType,
)
from app.models.purchase import Purchase, PurchaseLine, PurchaseStatus  # noqa: F401
from app.models.inventory import (  # noqa: F401
    StockLedger, FifoCostLayer, FifoLayerConsumption, StockAdjustment,
    LedgerTxnType,
)
from app.models.sales import (  # noqa: F401
    SalesOrder, SalesOrderLine, Invoice, InvoiceLine,
    CreditNote, Payment, Dispatch, DispatchLine, BatchDispatchAllocation,
    SalesOrderStatus, InvoiceStatus, PaymentMode,
)
from app.models.audit import AuditLog, IdempotencyKey  # noqa: F401

__all__ = [
    "User", "UserRole",
    "Supplier", "Customer", "Item", "ProductVariant",
    "ItemType", "CustomerType",
    "Bom", "BomVersion", "BomLine", "PackagingBomLine",
    "ProductionRun", "ProductionConsumption", "ProductionVariance",
    "ProductionRunStatus", "VarianceType",
    "Purchase", "PurchaseLine", "PurchaseStatus",
    "StockLedger", "FifoCostLayer", "FifoLayerConsumption", "StockAdjustment",
    "LedgerTxnType",
    "SalesOrder", "SalesOrderLine", "Invoice", "InvoiceLine",
    "CreditNote", "Payment", "Dispatch", "DispatchLine", "BatchDispatchAllocation",
    "SalesOrderStatus", "InvoiceStatus", "PaymentMode",
    "AuditLog", "IdempotencyKey",
]
