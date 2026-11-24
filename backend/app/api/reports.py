"""Auditor reports and owner dashboard KPIs."""
from __future__ import annotations

import csv
import io
from datetime import date, datetime, timezone
from decimal import Decimal
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Query, status
from fastapi.responses import StreamingResponse
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.database import get_db
from app.dependencies.auth import require_roles
from app.models import (
    Customer, Invoice, Item, ItemType, Payment, ProductionRun, ProductionVariance,
    Purchase, SalesOrder, SalesOrderStatus, StockLedger, Supplier, User, UserRole,
)

reports_router = APIRouter(prefix="/reports", tags=["Auditor Reports"])
dashboard_router = APIRouter(prefix="/dashboard", tags=["Dashboard"])

_auditor_roles = require_roles(UserRole.AUDITOR, UserRole.ADMIN, UserRole.OWNER)


def _export_response(rows: list[dict], report_type: str, export: str):
    if export == "json":
        return {"report": report_type, "generated_at": datetime.now(timezone.utc).isoformat(), "count": len(rows), "data": rows}
    
    headers = list(rows[0].keys()) if rows else ["empty"]
    if export == "csv":
        buf = io.StringIO()
        w = csv.DictWriter(buf, fieldnames=headers)
        w.writeheader()
        w.writerows(rows)
        return StreamingResponse(io.BytesIO(buf.getvalue().encode()), media_type="text/csv", headers={"Content-Disposition": f'attachment; filename="{report_type}.csv"'})

    if export == "xlsx":
        from openpyxl import Workbook
        wb = Workbook()
        ws = wb.active
        ws.title = report_type[:31]
        ws.append(headers)
        for r in rows:
            ws.append([r.get(h) for h in headers])
        out = io.BytesIO()
        wb.save(out)
        out.seek(0)
        return StreamingResponse(out, media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet", headers={"Content-Disposition": f'attachment; filename="{report_type}.xlsx"'})

    if export == "pdf":
        from reportlab.lib.pagesizes import letter, landscape
        from reportlab.platypus import SimpleDocTemplate, Table, TableStyle, Paragraph, Spacer
        from reportlab.lib.styles import getSampleStyleSheet
        from reportlab.lib import colors

        out = io.BytesIO()
        doc = SimpleDocTemplate(out, pagesize=landscape(letter), leftMargin=18, rightMargin=18, topMargin=18, bottomMargin=18)
        table_data = [headers] + [[str(r.get(h, "")) for h in headers] for r in rows]
        tbl = Table(table_data, repeatRows=1)
        tbl.setStyle(TableStyle([
            ("BACKGROUND", (0, 0), (-1, 0), colors.navy),
            ("TEXTCOLOR", (0, 0), (-1, 0), colors.whitesmoke),
            ("FONTSIZE", (0, 0), (-1, -1), 7),
            ("GRID", (0, 0), (-1, -1), 0.5, colors.grey),
        ]))
        doc.build([Paragraph(f"<b>Report: {report_type.upper()}</b>", getSampleStyleSheet()["Heading2"]), Spacer(1, 10), tbl])
        out.seek(0)
        return StreamingResponse(out, media_type="application/pdf", headers={"Content-Disposition": f'attachment; filename="{report_type}.pdf"'})


@reports_router.get("/{report_type}", status_code=status.HTTP_200_OK)
def get_report(
    report_type: str,
    export: str = Query(default="json", pattern="^(json|csv|xlsx|pdf)$"),
    start_date: date | None = None,
    end_date: date | None = None,
    db: Session = Depends(get_db),
    current_user: User = Depends(_auditor_roles),
):
    rows: list[dict] = []
    if report_type == "sales-register":
        sales_stmt = select(Invoice)
        if start_date:
            sales_stmt = sales_stmt.where(Invoice.invoice_date >= start_date)
        if end_date:
            sales_stmt = sales_stmt.where(Invoice.invoice_date <= end_date)
        for inv in db.scalars(sales_stmt.order_by(Invoice.invoice_date.desc())).all():
            paid = sum((p.amount for p in inv.payments), Decimal("0.00"))
            cn = sum((c.total_credit_amount for c in inv.credit_notes), Decimal("0.00"))
            rows.append({
                "invoice_number": inv.invoice_number,
                "date": str(inv.invoice_date),
                "customer": inv.customer.name if inv.customer else "",
                "taxable": float(inv.taxable_amount),
                "cgst": float(inv.cgst_amount),
                "sgst": float(inv.sgst_amount),
                "igst": float(inv.igst_amount),
                "grand_total": float(inv.grand_total),
                "paid": float(paid),
                "balance": float(max(Decimal("0.00"), inv.grand_total - cn - paid)),
                "status": inv.status.value,
            })
    elif report_type == "gst-summary":
        gst_stmt = select(Invoice)
        if start_date:
            gst_stmt = gst_stmt.where(Invoice.invoice_date >= start_date)
        if end_date:
            gst_stmt = gst_stmt.where(Invoice.invoice_date <= end_date)
        for inv in db.scalars(gst_stmt).all():
            for l in inv.lines:
                rows.append({
                    "invoice": inv.invoice_number,
                    "hsn": l.item.hsn_code or "190590" if l.item else "",
                    "type": "INTRA" if inv.cgst_amount > 0 else "INTER",
                    "taxable": float(l.taxable_amount),
                    "cgst": float(l.cgst_amount),
                    "sgst": float(l.sgst_amount),
                    "igst": float(l.igst_amount),
                    "gst_rate": float(l.gst_rate),
                })
    elif report_type == "purchase-register":
        purchase_stmt = select(Purchase)
        if start_date:
            purchase_stmt = purchase_stmt.where(Purchase.purchase_date >= start_date)
        if end_date:
            purchase_stmt = purchase_stmt.where(Purchase.purchase_date <= end_date)
        for p in db.scalars(purchase_stmt.order_by(Purchase.purchase_date.desc())).all():
            for pl in p.lines:
                rows.append({
                    "date": str(p.purchase_date),
                    "supplier": p.supplier.name if p.supplier else "",
                    "ref_no": p.reference_no or "",
                    "sku": pl.item.sku if pl.item else "",
                    "qty": float(pl.qty_base),
                    "rate": float(pl.unit_cost_base),
                    "taxable": float(pl.line_total),
                    "batch": pl.batch_code or "",
                })
    elif report_type == "stock-ledger":
        ledger_stmt = select(StockLedger)
        if start_date:
            ledger_stmt = ledger_stmt.where(StockLedger.created_at >= datetime.combine(start_date, datetime.min.time()))
        if end_date:
            ledger_stmt = ledger_stmt.where(StockLedger.created_at <= datetime.combine(end_date, datetime.max.time()))
        for sl in db.scalars(ledger_stmt.order_by(StockLedger.created_at.desc()).limit(500)).all():
            rows.append({
                "date": str(sl.created_at.date()),
                "sku": sl.item.sku if sl.item else "",
                "txn_type": sl.txn_type.value,
                "delta": float(sl.qty_delta_base),
                "cost": float(sl.unit_cost_base),
                "batch": sl.batch_code or "",
                "ref_type": sl.ref_type or "",
            })
    elif report_type == "production-variance":
        production_stmt = select(ProductionRun)
        if start_date:
            production_stmt = production_stmt.where(ProductionRun.run_date >= start_date)
        if end_date:
            production_stmt = production_stmt.where(ProductionRun.run_date <= end_date)
        for run in db.scalars(production_stmt.order_by(ProductionRun.run_date.desc())).all():
            for v in run.variances:
                rows.append({
                    "batch": run.batch_code or "",
                    "date": str(run.run_date),
                    "type": v.variance_type.value,
                    "planned": float(v.planned_qty),
                    "actual": float(v.actual_qty),
                    "variance_pct": float(v.variance_pct),
                    "is_flagged": v.is_flagged,
                    "damaged_pouches": run.damaged_pouches or 0,
                    "cost_per_pkt": float(run.cost_per_packet),
                })
    elif report_type == "customer-receivables":
        today = date.today()
        for c in db.scalars(select(Customer)).all():
            tot_bal = Decimal("0.00")
            b30 = b60 = b90 = b90p = Decimal("0.00")
            for inv in c.invoices:
                paid = sum((p.amount for p in inv.payments), Decimal("0.00"))
                cn = sum((cn_item.total_credit_amount for cn_item in inv.credit_notes), Decimal("0.00"))
                bal = max(Decimal("0.00"), inv.grand_total - cn - paid)
                tot_bal += bal
                d = (today - inv.invoice_date).days
                if d <= 30: b30 += bal
                elif d <= 60: b60 += bal
                elif d <= 90: b90 += bal
                else: b90p += bal
            rows.append({
                "customer": c.name,
                "total_outstanding": float(tot_bal),
                "0_30_days": float(b30),
                "31_60_days": float(b60),
                "61_90_days": float(b90),
                "90plus_days": float(b90p),
            })
    else:
        raise HTTPException(status_code=400, detail="Invalid report type.")

    return _export_response(rows, report_type, export)


@dashboard_router.get("/owner", status_code=status.HTTP_200_OK)
def get_owner_dashboard(
    db: Session = Depends(get_db),
    current_user: User = Depends(_auditor_roles),
):
    orders = db.scalars(select(SalesOrder)).all()
    order_val = sum((l.qty_ordered * l.unit_price for o in orders for l in o.lines), Decimal("0.00"))
    shortages = sum(1 for o in orders if o.status == SalesOrderStatus.SHORTAGE_WARNING)
    flagged_var = db.scalar(select(func.count(ProductionVariance.id)).where(ProductionVariance.is_flagged == True)) or 0
    
    stock_totals = {
        itype.value: float(db.scalar(
            select(func.coalesce(func.sum(StockLedger.qty_delta_base), Decimal("0.0000")))
            .join(Item, StockLedger.item_id == Item.id)
            .where(Item.item_type == itype)
        ) or 0.0)
        for itype in [ItemType.RAW_MATERIAL, ItemType.PACKAGING, ItemType.FINISHED_GOOD]
    }

    latest_run = db.scalars(select(ProductionRun).order_by(ProductionRun.run_date.desc(), ProductionRun.created_at.desc())).first()
    
    latest_batch_data = None
    if latest_run:
        pv = latest_run.product_variant
        prod_name = pv.item.name if (pv and pv.item) else ""
        cost_pkt = float(latest_run.cost_per_packet or 0.0)
        sell_price = float(pv.selling_price) if (pv and pv.selling_price) else 0.0
        margin_pct = round(((sell_price - cost_pkt) / sell_price * 100), 2) if sell_price > 0 else 0.0
        latest_batch_data = {
            "batch_code": latest_run.batch_code,
            "product_name": prod_name,
            "run_date": str(latest_run.run_date),
            "cost_per_packet": cost_pkt,
            "selling_price": sell_price,
            "gross_margin_pct": margin_pct,
            "good_output_packets": latest_run.good_output_packets,
            "planned_packets": latest_run.planned_packets,
        }

    invoices = db.scalars(select(Invoice)).all()
    tot_rec = sum((max(Decimal("0.00"), inv.grand_total - sum((c.total_credit_amount for c in inv.credit_notes), Decimal("0.00")) - sum((p.amount for p in inv.payments), Decimal("0.00")))) for inv in invoices)

    return {
        "as_of": str(date.today()),
        "orders_count": len(orders),
        "orders_value": float(order_val),
        "shortage_alerts": shortages,
        "flagged_variances": flagged_var,
        "stock_totals": stock_totals,
        "latest_batch_cost_per_pkt": float(latest_run.cost_per_packet) if latest_run else 0.0,
        "latest_batch": latest_batch_data,
        "total_pending_receivables": float(tot_rec),
    }
