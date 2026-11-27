"""Auditor reports (all 17 Section 4.6 monthly reports) & Owner executive dashboard KPIs."""
from __future__ import annotations

import csv
import io
from datetime import date, datetime, time, timezone
from decimal import Decimal, ROUND_HALF_UP

from fastapi import APIRouter, Depends, HTTPException, Query, status
from fastapi.responses import StreamingResponse
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.database import get_db
from app.dependencies.auth import require_roles
from app.models import (
    Customer, FifoCostLayer, Invoice, InvoiceStatus, Item, ItemType, LedgerTxnType,
    Payment, ProductionRun, ProductionVariance, Purchase, SalesOrder,
    SalesOrderStatus, StockLedger, User, UserRole,
)
from app.services.gst_service import OUR_STATE_CODE, compute_gst_split

reports_router = APIRouter(prefix="/reports", tags=["Auditor Reports"])
dashboard_router = APIRouter(prefix="/dashboard", tags=["Dashboard"])

_auditor_roles = require_roles(UserRole.AUDITOR, UserRole.ADMIN, UserRole.OWNER)
_sales_report_roles = require_roles(UserRole.AUDITOR, UserRole.ADMIN, UserRole.OWNER, UserRole.SALESMAN)


def _export_response(rows: list[dict], report_type: str, export: str):
    if export == "json":
        return {
            "report": report_type,
            "generated_at": datetime.now(timezone.utc).isoformat(),
            "count": len(rows),
            "data": rows,
        }

    headers = list(rows[0].keys()) if rows else ["no_records"]
    if export == "csv":
        buf = io.StringIO()
        w = csv.DictWriter(buf, fieldnames=headers)
        w.writeheader()
        w.writerows(rows)
        return StreamingResponse(
            io.BytesIO(buf.getvalue().encode()),
            media_type="text/csv",
            headers={"Content-Disposition": f'attachment; filename="{report_type}.csv"'},
        )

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
        return StreamingResponse(
            out,
            media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
            headers={"Content-Disposition": f'attachment; filename="{report_type}.xlsx"'},
        )

    if export == "pdf":
        from reportlab.lib.pagesizes import letter, landscape
        from reportlab.platypus import SimpleDocTemplate, Table, TableStyle, Paragraph, Spacer
        from reportlab.lib.styles import getSampleStyleSheet
        from reportlab.lib import colors

        out = io.BytesIO()
        doc = SimpleDocTemplate(
            out, pagesize=landscape(letter), leftMargin=18, rightMargin=18, topMargin=18, bottomMargin=18
        )
        safe_rows = [[str(r.get(h, "")).replace("\u20b9", "Rs.") for h in headers] for r in rows]
        table_data = [headers] + safe_rows
        tbl = Table(table_data, repeatRows=1)
        tbl.setStyle(
            TableStyle([
                ("BACKGROUND", (0, 0), (-1, 0), colors.navy),
                ("TEXTCOLOR", (0, 0), (-1, 0), colors.whitesmoke),
                ("FONTSIZE", (0, 0), (-1, -1), 7),
                ("GRID", (0, 0), (-1, -1), 0.5, colors.grey),
            ])
        )
        doc.build([
            Paragraph(f"<b>FactoryFlow Report: {report_type.upper()}</b>", getSampleStyleSheet()["Heading2"]),
            Spacer(1, 10),
            tbl,
        ])
        out.seek(0)
        return StreamingResponse(
            out,
            media_type="application/pdf",
            headers={"Content-Disposition": f'attachment; filename="{report_type}.pdf"'},
        )


def _stock_summary_rows(db: Session, item_type_filter: ItemType | None = None) -> list[dict]:
    stmt = select(Item).where(Item.is_active == True)  # noqa: E712
    if item_type_filter is not None:
        stmt = stmt.where(Item.item_type == item_type_filter)
    items = db.scalars(stmt.order_by(Item.item_type.asc(), Item.sku.asc())).all()

    ledger_rows = db.execute(
        select(
            StockLedger.item_id,
            StockLedger.txn_type,
            func.coalesce(func.sum(StockLedger.qty_delta_base), Decimal("0.0000")),
        ).group_by(StockLedger.item_id, StockLedger.txn_type)
    ).all()
    by_item: dict = {}
    for iid, ttype, tot in ledger_rows:
        by_item.setdefault(iid, {})[ttype] = Decimal(str(tot or "0.0000"))

    val_rows = db.execute(
        select(
            FifoCostLayer.item_id,
            func.coalesce(func.sum(FifoCostLayer.remaining_qty_base * FifoCostLayer.unit_cost_base), Decimal("0.00")),
        ).group_by(FifoCostLayer.item_id)
    ).all()
    val_map = {iid: Decimal(str(v or "0.00")).quantize(Decimal("0.01")) for iid, v in val_rows}

    rows: list[dict] = []
    for it in items:
        conv = it.conversion_factor if it.conversion_factor > 0 else Decimal("1.0000")
        txs = by_item.get(it.id, {})
        opening = txs.get(LedgerTxnType.OPENING_BALANCE, Decimal("0.0000"))
        receipts = txs.get(LedgerTxnType.PURCHASE_RECEIPT, Decimal("0.0000"))
        prod_out = txs.get(LedgerTxnType.PRODUCTION_OUTPUT, Decimal("0.0000"))
        returns = txs.get(LedgerTxnType.CREDIT_NOTE_RETURN, Decimal("0.0000"))
        issues = abs(txs.get(LedgerTxnType.PRODUCTION_CONSUMPTION, Decimal("0.0000")))
        dispatch = abs(txs.get(LedgerTxnType.SALE_DISPATCH, Decimal("0.0000")))
        adj = txs.get(LedgerTxnType.ADJUSTMENT_IN, Decimal("0.0000")) + txs.get(LedgerTxnType.ADJUSTMENT_OUT, Decimal("0.0000"))
        closing = opening + receipts + prod_out + returns - issues - dispatch + adj

        rows.append({
            "sku": it.sku,
            "item": it.name,
            "category": it.item_type.value,
            "unit": it.display_unit,
            "opening": float((opening / conv).quantize(Decimal("0.0001"))),
            "receipts": float(((receipts + prod_out + returns) / conv).quantize(Decimal("0.0001"))),
            "issues_or_sales": float(((issues + dispatch) / conv).quantize(Decimal("0.0001"))),
            "adjustments": float((adj / conv).quantize(Decimal("0.0001"))),
            "closing": float((closing / conv).quantize(Decimal("0.0001"))),
            "reorder_level": float(((it.reorder_level or Decimal("0")) / conv).quantize(Decimal("0.0001"))),
            "fifo_valuation": float(val_map.get(it.id, Decimal("0.00"))),
        })
    return rows


@reports_router.get("/customer-wise-sales", status_code=status.HTTP_200_OK)
def get_customer_wise_sales_for_roles(
    export: str = Query(default="json", pattern="^(json|csv|xlsx|pdf)$"),
    start_date: date | None = None,
    end_date: date | None = None,
    db: Session = Depends(get_db),
    current_user: User = Depends(_sales_report_roles),
):
    """Customer-wise sales report accessible by Salesman (scoped to own orders) and Auditors/Admins/Owner."""
    return _build_report_response(
        db=db,
        report_type="customer-wise-sales",
        export=export,
        start_date=start_date,
        end_date=end_date,
        current_user=current_user,
    )


def _build_report_response(
    *,
    db: Session,
    report_type: str,
    export: str,
    start_date: date | None,
    end_date: date | None,
    current_user: User,
):
    rows: list[dict] = []

    if report_type == "sales-register":
        stmt = select(Invoice)
        if start_date:
            stmt = stmt.where(Invoice.invoice_date >= start_date)
        if end_date:
            stmt = stmt.where(Invoice.invoice_date <= end_date)
        for inv in db.scalars(stmt.order_by(Invoice.invoice_date.desc())).all():
            paid = sum((p.amount for p in inv.payments), Decimal("0.00"))
            cn = sum((c.total_credit_amount for c in inv.credit_notes), Decimal("0.00"))
            rows.append({
                "invoice_number": inv.invoice_number,
                "date": str(inv.invoice_date),
                "customer": inv.customer.name if inv.customer else "",
                "state": inv.customer.state_code if inv.customer else "",
                "taxable": float(inv.taxable_amount),
                "cgst": float(inv.cgst_amount),
                "sgst": float(inv.sgst_amount),
                "igst": float(inv.igst_amount),
                "grand_total": float(inv.grand_total),
                "paid": float(paid),
                "balance": float(max(Decimal("0.00"), inv.grand_total - cn - paid)),
                "status": inv.status.value,
            })

    elif report_type == "customer-wise-sales":
        agg: dict[str, dict] = {}
        stmt = select(Invoice).where(Invoice.status != InvoiceStatus.CANCELLED_BY_CN)
        if start_date:
            stmt = stmt.where(Invoice.invoice_date >= start_date)
        if end_date:
            stmt = stmt.where(Invoice.invoice_date <= end_date)
        if current_user.role == UserRole.SALESMAN:
            stmt = stmt.join(SalesOrder, Invoice.sales_order_id == SalesOrder.id).where(SalesOrder.created_by == current_user.id)

        invoices = db.scalars(stmt).all()
        for inv in invoices:
            cname = inv.customer.name if inv.customer else "Unknown"
            entry = agg.setdefault(cname, {
                "customer": cname,
                "state": inv.customer.state_code if inv.customer else "",
                "invoices_count": 0,
                "taxable_sales": Decimal("0.00"),
                "gst_total": Decimal("0.00"),
                "gross_sales": Decimal("0.00"),
                "collected": Decimal("0.00"),
            })
            entry["invoices_count"] += 1
            entry["taxable_sales"] += inv.taxable_amount
            entry["gst_total"] += inv.cgst_amount + inv.sgst_amount + inv.igst_amount
            entry["gross_sales"] += inv.grand_total
            entry["collected"] += sum((p.amount for p in inv.payments), Decimal("0.00"))

        # Include submitted/pending orders if Salesman views customer sales before invoicing
        if current_user.role == UserRole.SALESMAN:
            o_stmt = select(SalesOrder).where(SalesOrder.created_by == current_user.id)
            for o in db.scalars(o_stmt).all():
                cname = o.customer.name if o.customer else "Unknown"
                agg.setdefault(cname, {
                    "customer": cname,
                    "state": o.customer.state_code if o.customer else "",
                    "invoices_count": 0,
                    "taxable_sales": Decimal("0.00"),
                    "gst_total": Decimal("0.00"),
                    "gross_sales": Decimal("0.00"),
                    "collected": Decimal("0.00"),
                })

        for v in agg.values():
            rows.append({
                "customer": v["customer"],
                "state": v["state"],
                "invoices_count": v["invoices_count"],
                "taxable_sales": float(v["taxable_sales"]),
                "gst_total": float(v["gst_total"]),
                "gross_sales": float(v["gross_sales"]),
                "collected": float(v["collected"]),
                "outstanding": float(max(Decimal("0.00"), v["gross_sales"] - v["collected"])),
            })

    elif report_type == "product-wise-sales":
        agg_prod: dict[str, dict] = {}
        stmt = select(Invoice).where(Invoice.status != InvoiceStatus.CANCELLED_BY_CN)
        if start_date:
            stmt = stmt.where(Invoice.invoice_date >= start_date)
        if end_date:
            stmt = stmt.where(Invoice.invoice_date <= end_date)
        for inv in db.scalars(stmt).all():
            for l in inv.lines:
                sku = l.item.sku if l.item else str(l.item_id)
                entry = agg_prod.setdefault(sku, {
                    "sku": sku,
                    "product": l.item.name if l.item else "",
                    "hsn": l.item.hsn_code or "190590" if l.item else "190590",
                    "qty_packets": Decimal("0.0000"),
                    "taxable_value": Decimal("0.00"),
                    "gst_amount": Decimal("0.00"),
                    "total_sales": Decimal("0.00"),
                })
                entry["qty_packets"] += l.qty
                entry["taxable_value"] += l.taxable_amount
                entry["gst_amount"] += l.cgst_amount + l.sgst_amount + l.igst_amount
                entry["total_sales"] += l.line_total
        for v in agg_prod.values():
            rows.append({
                "sku": v["sku"],
                "product": v["product"],
                "hsn": v["hsn"],
                "qty_packets": float(v["qty_packets"]),
                "taxable_value": float(v["taxable_value"]),
                "gst_amount": float(v["gst_amount"]),
                "total_sales": float(v["total_sales"]),
            })

    elif report_type == "gst-summary":
        stmt = select(Invoice).where(Invoice.status != InvoiceStatus.CANCELLED_BY_CN)
        if start_date:
            stmt = stmt.where(Invoice.invoice_date >= start_date)
        if end_date:
            stmt = stmt.where(Invoice.invoice_date <= end_date)
        for inv in db.scalars(stmt).all():
            for l in inv.lines:
                rows.append({
                    "invoice": inv.invoice_number,
                    "date": str(inv.invoice_date),
                    "customer_gstin": inv.customer.gstin or "URP" if inv.customer else "URP",
                    "place_of_supply": inv.customer.state_code if inv.customer else OUR_STATE_CODE,
                    "hsn": l.item.hsn_code or "190590" if l.item else "",
                    "supply_type": "INTRA_STATE" if inv.cgst_amount > 0 else "INTER_STATE",
                    "gst_rate": float(l.gst_rate),
                    "taxable": float(l.taxable_amount),
                    "cgst": float(l.cgst_amount),
                    "sgst": float(l.sgst_amount),
                    "igst": float(l.igst_amount),
                    "invoice_total": float(l.line_total),
                })

    elif report_type == "purchase-register":
        stmt = select(Purchase)
        if start_date:
            stmt = stmt.where(Purchase.purchase_date >= start_date)
        if end_date:
            stmt = stmt.where(Purchase.purchase_date <= end_date)
        for p in db.scalars(stmt.order_by(Purchase.purchase_date.desc())).all():
            is_intra = (p.supplier.state_code if p.supplier else OUR_STATE_CODE).upper() == OUR_STATE_CODE
            for pl in p.lines:
                conv = pl.item.conversion_factor if (pl.item and pl.item.conversion_factor > 0) else Decimal("1.0000")
                qty_disp = (pl.qty_base / conv).quantize(Decimal("0.0001"))
                rate_disp = (pl.unit_cost_base * conv).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
                taxable_val = (qty_disp * rate_disp).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
                gst_rate = pl.item.gst_rate if pl.item else Decimal("5.0000")
                cgst, sgst, igst, _ = compute_gst_split(taxable_val, gst_rate, p.supplier.state_code if p.supplier else OUR_STATE_CODE)
                rows.append({
                    "date": str(p.purchase_date),
                    "supplier": p.supplier.name if p.supplier else "",
                    "state": p.supplier.state_code if p.supplier else "",
                    "ref_no": p.reference_no or "",
                    "sku": pl.item.sku if pl.item else "",
                    "item": pl.item.name if pl.item else "",
                    "qty_display": float(qty_disp),
                    "unit": pl.item.display_unit if pl.item else "",
                    "rate_per_unit": float(rate_disp),
                    "taxable": float(taxable_val),
                    "cgst": float(cgst if is_intra else Decimal("0.00")),
                    "sgst": float(sgst if is_intra else Decimal("0.00")),
                    "igst": float(igst if not is_intra else Decimal("0.00")),
                    "grand_total": float(pl.line_total),
                    "batch": pl.batch_code or "",
                })

    elif report_type == "raw-material-stock":
        rows = _stock_summary_rows(db, ItemType.RAW_MATERIAL)

    elif report_type == "packaging-material-stock":
        rows = _stock_summary_rows(db, ItemType.PACKAGING)

    elif report_type == "finished-goods-stock":
        rows = _stock_summary_rows(db, ItemType.FINISHED_GOOD)

    elif report_type == "stock-summary":
        rows = _stock_summary_rows(db, None)

    elif report_type == "stock-ledger":
        stmt = select(StockLedger)
        if start_date:
            stmt = stmt.where(StockLedger.created_at >= datetime.combine(start_date, time.min, tzinfo=timezone.utc))
        if end_date:
            stmt = stmt.where(StockLedger.created_at <= datetime.combine(end_date, time.max, tzinfo=timezone.utc))
        for sl in db.scalars(stmt.order_by(StockLedger.created_at.desc(), StockLedger.id.desc()).limit(500)).all():
            conv = sl.item.conversion_factor if (sl.item and sl.item.conversion_factor > 0) else Decimal("1.0000")
            rows.append({
                "date": str(sl.created_at.date()),
                "sku": sl.item.sku if sl.item else "",
                "item": sl.item.name if sl.item else "",
                "category": sl.item.item_type.value if sl.item else "",
                "txn_type": sl.txn_type.value,
                "delta_display": float((sl.qty_delta_base / conv).quantize(Decimal("0.0001"))),
                "unit": sl.item.display_unit if sl.item else "",
                "delta_base": float(sl.qty_delta_base),
                "unit_cost_base": float(sl.unit_cost_base),
                "batch": sl.batch_code or "",
                "ref_type": sl.ref_type or "",
                "ref_id": str(sl.ref_id) if sl.ref_id else "",
            })

    elif report_type == "production-report":
        stmt = select(ProductionRun)
        if start_date:
            stmt = stmt.where(ProductionRun.run_date >= start_date)
        if end_date:
            stmt = stmt.where(ProductionRun.run_date <= end_date)
        for run in db.scalars(stmt.order_by(ProductionRun.run_date.desc())).all():
            pv = run.product_variant
            rows.append({
                "batch_code": run.batch_code or "",
                "date": str(run.run_date),
                "product": pv.item.name if (pv and pv.item) else "",
                "status": run.status.value,
                "planned_packets": run.planned_packets,
                "good_output_packets": run.good_output_packets or 0,
                "damaged_pouches": run.damaged_pouches or 0,
                "cartons_used": run.cartons_used or 0,
                "labour_cost": float(run.labour_cost),
                "overhead_cost": float(run.overhead_cost),
                "total_batch_cost": float(run.total_batch_cost),
                "cost_per_packet": float(run.cost_per_packet),
            })

    elif report_type == "planned-vs-actual-consumption":
        stmt = select(ProductionRun)
        if start_date:
            stmt = stmt.where(ProductionRun.run_date >= start_date)
        if end_date:
            stmt = stmt.where(ProductionRun.run_date <= end_date)
        for run in db.scalars(stmt.order_by(ProductionRun.run_date.desc())).all():
            for v in run.variances:
                if v.variance_type.value == "INPUT_INGREDIENT":
                    conv = v.item.conversion_factor if (v.item and v.item.conversion_factor > 0) else Decimal("1.0000")
                    rows.append({
                        "batch": run.batch_code or "",
                        "date": str(run.run_date),
                        "sku": v.item.sku if v.item else "",
                        "ingredient": v.item.name if v.item else "",
                        "unit": v.item.display_unit if v.item else "",
                        "planned": float((v.planned_qty / conv).quantize(Decimal("0.0001"))),
                        "actual": float((v.actual_qty / conv).quantize(Decimal("0.0001"))),
                        "variance_qty": float(((v.actual_qty - v.planned_qty) / conv).quantize(Decimal("0.0001"))),
                        "variance_pct": float(v.variance_pct),
                        "is_flagged": v.is_flagged,
                    })

    elif report_type in ("production-variance", "yield-variance"):
        stmt = select(ProductionRun)
        if start_date:
            stmt = stmt.where(ProductionRun.run_date >= start_date)
        if end_date:
            stmt = stmt.where(ProductionRun.run_date <= end_date)
        for run in db.scalars(stmt.order_by(ProductionRun.run_date.desc())).all():
            for v in run.variances:
                if report_type == "yield-variance" and v.variance_type.value != "OUTPUT_YIELD":
                    continue
                rows.append({
                    "batch": run.batch_code or "",
                    "date": str(run.run_date),
                    "type": v.variance_type.value,
                    "item": v.item.name if v.item else "Batch Output",
                    "planned": float(v.planned_qty),
                    "actual": float(v.actual_qty),
                    "variance_pct": float(v.variance_pct),
                    "is_flagged": v.is_flagged,
                    "damaged_pouches": run.damaged_pouches or 0,
                    "cost_per_pkt": float(run.cost_per_packet),
                })

    elif report_type == "wastage-report":
        stmt = select(ProductionRun)
        if start_date:
            stmt = stmt.where(ProductionRun.run_date >= start_date)
        if end_date:
            stmt = stmt.where(ProductionRun.run_date <= end_date)
        for run in db.scalars(stmt.order_by(ProductionRun.run_date.desc())).all():
            pv = run.product_variant
            yield_loss_pkts = max(0, (run.planned_packets or 0) - (run.good_output_packets or 0))
            rows.append({
                "batch_code": run.batch_code or "",
                "date": str(run.run_date),
                "product": pv.item.name if (pv and pv.item) else "",
                "planned_packets": run.planned_packets,
                "good_packets": run.good_output_packets or 0,
                "yield_shortfall_pkts": yield_loss_pkts,
                "damaged_pouches": run.damaged_pouches or 0,
                "scrap_qty_base": float(run.scrap_qty_base or 0),
            })

    elif report_type == "cost-per-packet":
        stmt = select(ProductionRun)
        if start_date:
            stmt = stmt.where(ProductionRun.run_date >= start_date)
        if end_date:
            stmt = stmt.where(ProductionRun.run_date <= end_date)
        for run in db.scalars(stmt.order_by(ProductionRun.run_date.desc())).all():
            pv = run.product_variant
            selling = pv.selling_price if pv else Decimal("0.00")
            rm_pkg = run.total_batch_cost - run.labour_cost - run.overhead_cost
            margin = selling - run.cost_per_packet
            margin_pct = ((margin / selling) * Decimal("100")).quantize(Decimal("0.01")) if selling > 0 else Decimal("0.00")
            rows.append({
                "batch_code": run.batch_code or "",
                "date": str(run.run_date),
                "product": pv.item.name if (pv and pv.item) else "",
                "good_packets": run.good_output_packets or 0,
                "material_and_pkg_cost": float(rm_pkg),
                "labour_cost": float(run.labour_cost),
                "overhead_cost": float(run.overhead_cost),
                "total_batch_cost": float(run.total_batch_cost),
                "cost_per_packet": float(run.cost_per_packet),
                "selling_price": float(selling),
                "margin_per_packet": float(margin),
                "margin_pct": float(margin_pct),
                "valuation_method": "FIFO + Overhead/GoodPkts",
            })

    elif report_type == "payment-collection":
        stmt = select(Payment)
        if start_date:
            stmt = stmt.where(Payment.payment_date >= start_date)
        if end_date:
            stmt = stmt.where(Payment.payment_date <= end_date)
        for pay in db.scalars(stmt.order_by(Payment.payment_date.desc())).all():
            inv = pay.invoice
            rows.append({
                "payment_date": str(pay.payment_date),
                "invoice_number": inv.invoice_number if inv else "",
                "customer": inv.customer.name if (inv and inv.customer) else "",
                "amount": float(pay.amount),
                "mode": pay.mode.value,
                "reference_no": pay.reference_no or "",
                "notes": pay.notes or "",
            })

    elif report_type in ("customer-receivables", "receivables-ageing"):
        today = end_date or date.today()
        for c in db.scalars(select(Customer).order_by(Customer.name.asc())).all():
            tot_bal = Decimal("0.00")
            b30 = b60 = b90 = b90p = Decimal("0.00")
            for inv in c.invoices:
                if start_date and inv.invoice_date < start_date:
                    continue
                if end_date and inv.invoice_date > end_date:
                    continue
                paid = sum((p.amount for p in inv.payments), Decimal("0.00"))
                cn = sum((cn_item.total_credit_amount for cn_item in inv.credit_notes), Decimal("0.00"))
                bal = max(Decimal("0.00"), inv.grand_total - cn - paid)
                tot_bal += bal
                d = (today - inv.invoice_date).days
                if d <= 30:
                    b30 += bal
                elif d <= 60:
                    b60 += bal
                elif d <= 90:
                    b90 += bal
                else:
                    b90p += bal
            rows.append({
                "customer": c.name,
                "state": c.state_code,
                "total_outstanding": float(tot_bal),
                "0_30_days": float(b30),
                "31_60_days": float(b60),
                "61_90_days": float(b90),
                "90plus_days": float(b90p),
            })

    else:
        raise HTTPException(status_code=400, detail=f"Invalid report type '{report_type}'.")

    return _export_response(rows, report_type, export)


@reports_router.get("/{report_type}", status_code=status.HTTP_200_OK)
def get_report(
    report_type: str,
    export: str = Query(default="json", pattern="^(json|csv|xlsx|pdf)$"),
    start_date: date | None = None,
    end_date: date | None = None,
    db: Session = Depends(get_db),
    current_user: User = Depends(_auditor_roles),
):
    return _build_report_response(
        db=db,
        report_type=report_type,
        export=export,
        start_date=start_date,
        end_date=end_date,
        current_user=current_user,
    )


@dashboard_router.get("/owner", status_code=status.HTTP_200_OK)
def get_owner_dashboard(
    db: Session = Depends(get_db),
    current_user: User = Depends(_auditor_roles),
):
    today = date.today()
    orders = db.scalars(select(SalesOrder)).all()
    today_orders = [o for o in orders if o.order_date == today]
    today_order_val = sum((l.qty_ordered * l.unit_price for o in today_orders for l in o.lines), Decimal("0.00"))
    total_order_val = sum((l.qty_ordered * l.unit_price for o in orders for l in o.lines), Decimal("0.00"))
    shortages = sum(1 for o in orders if o.status == SalesOrderStatus.SHORTAGE_WARNING)
    flagged_var = db.scalar(select(func.count(ProductionVariance.id)).where(ProductionVariance.is_flagged == True)) or 0  # noqa: E712

    # Item-wise live balances WITHOUT mixing incompatible units (kg, L, pcs, pkt)
    stock_rows = _stock_summary_rows(db, None)
    low_stock_items = [r for r in stock_rows if r["reorder_level"] > 0 and r["closing"] <= r["reorder_level"]]

    latest_run = db.scalars(
        select(ProductionRun).order_by(ProductionRun.run_date.desc(), ProductionRun.created_at.desc())
    ).first()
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
    tot_rec = sum(
        (
            max(
                Decimal("0.00"),
                inv.grand_total
                - sum((c.total_credit_amount for c in inv.credit_notes), Decimal("0.00"))
                - sum((p.amount for p in inv.payments), Decimal("0.00")),
            )
            for inv in invoices
        ),
        Decimal("0.00"),
    )

    return {
        "as_of": str(today),
        "today_orders_count": len(today_orders),
        "today_orders_value": float(today_order_val),
        "orders_count": len(orders),
        "orders_value": float(total_order_val),
        "shortage_alerts": shortages,
        "flagged_variances": flagged_var,
        "low_stock_alerts": len(low_stock_items),
        "item_stock_levels": stock_rows,
        "latest_batch_cost_per_pkt": float(latest_run.cost_per_packet) if latest_run else 0.0,
        "latest_batch": latest_batch_data,
        "total_pending_receivables": float(tot_rec),
    }
