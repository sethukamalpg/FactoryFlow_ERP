#!/usr/bin/env python
"""Repeatable CLI seed and verification runner for Section 5 Benchmark (Murukku 200g & 500g).

Usage (from project root or backend/):
    python backend/scripts/seed_benchmark.py            # Seed master data & opening stock idempotently
    python backend/scripts/seed_benchmark.py --reset    # Clean demo transactions & re-seed opening stock
    python backend/scripts/seed_benchmark.py --verify   # Run full Section 5 benchmark and assert all checks
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

app_dir = Path(__file__).resolve().parent.parent
root_dir = app_dir.parent
backend_dir = root_dir / "backend"
for p in (app_dir, backend_dir):
    if p.is_dir() and str(p) not in sys.path:
        sys.path.insert(0, str(p))

from dotenv import load_dotenv

load_dotenv(backend_dir / ".env")
load_dotenv(root_dir / ".env", override=False)

from app.core.database import SessionLocal, engine  # noqa: E402
from app.db.base import Base  # noqa: E402
import app.models  # noqa: F401, E402
from app.api.benchmark import execute_section5_benchmark, seed_section5_masters_and_opening  # noqa: E402


def main() -> int:
    parser = argparse.ArgumentParser(description="FactoryFlow Section 5 Benchmark Seeder & Verifier")
    parser.add_argument("--reset", action="store_true", help="Reset demo transactions cleanly and re-seed opening balances")
    parser.add_argument("--verify", action="store_true", help="Execute complete 8-step Section 5 scenario and assert expected figures")
    args = parser.parse_args()

    Base.metadata.create_all(bind=engine)

    with SessionLocal() as db:
        if args.verify:
            result = execute_section5_benchmark(db)
            print(json.dumps(result, indent=2))
            if result["status"] != "PASSED":
                return 1
            return 0

        if args.reset:
            from sqlalchemy import text
            if db.bind and db.bind.dialect.name == "sqlite":
                tables = [
                    "audit_logs", "stock_adjustments", "stock_ledger", "fifo_cost_layers", "fifo_layer_consumptions",
                    "batch_dispatch_allocations", "dispatch_lines", "dispatches", "payments", "credit_notes",
                    "invoice_lines", "invoices", "sales_order_lines", "sales_orders", "production_variances",
                    "production_consumptions", "production_runs", "purchase_lines", "purchases", "idempotency_keys"
                ]
                db.execute(text("PRAGMA foreign_keys = OFF;"))
                for t in tables:
                    db.execute(text(f"DELETE FROM {t};"))
                db.execute(text("PRAGMA foreign_keys = ON;"))
                db.commit()
            else:
                db.execute(text("""
                    TRUNCATE TABLE audit_logs, stock_adjustments, stock_ledger, fifo_cost_layers, fifo_layer_consumptions,
                    batch_dispatch_allocations, dispatch_lines, dispatches, payments, credit_notes,
                    invoice_lines, invoices, sales_order_lines, sales_orders, production_variances,
                    production_consumptions, production_runs, purchase_lines, purchases, idempotency_keys
                    RESTART IDENTITY CASCADE;
                """))
                db.commit()

        info = seed_section5_masters_and_opening(db)
        print(
            f"[seed_benchmark] Ready! Masters upserted (200g + 500g variants sharing Murukku BOM). "
            f"Opening balances seeded for {info['seeded_openings']} items."
        )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
