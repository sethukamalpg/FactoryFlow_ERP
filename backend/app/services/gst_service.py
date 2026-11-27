"""
Indian GST Calculation Engine & Financial-Year Invoice Helpers for FactoryFlow.

Core Principles:
1. Factory Home State is Tamil Nadu (Code: 'TN').
2. Intra-state supplies (TN -> TN) are taxed under CGST + SGST (split equally).
3. Inter-state supplies (TN -> KA, KL, AP, etc.) are taxed under IGST (full rate).
4. Strict Decimal arithmetic with ROUND_HALF_UP rounding on paisa (0.01).
5. Indian Financial Year spans April 1 to March 31 (e.g., 2026-11-25 -> FY 2026-27).
"""
from __future__ import annotations

from datetime import date
from decimal import Decimal, ROUND_HALF_UP

OUR_STATE_CODE = "TN"


def get_indian_financial_year(ref_date: date | None = None) -> str:
    """Return Indian FY label (e.g., '2026-27') for a given date."""
    d = ref_date or date.today()
    start_year = d.year if d.month >= 4 else d.year - 1
    end_year_short = (start_year + 1) % 100
    return f"{start_year}-{end_year_short:02d}"


def compute_gst_split(
    taxable_value: Decimal,
    gst_rate: Decimal,
    customer_state_code: str,
) -> tuple[Decimal, Decimal, Decimal, bool]:
    """Compute (cgst, sgst, igst, is_intra_state) for a taxable amount."""
    is_intra = customer_state_code.strip().upper() == OUR_STATE_CODE.upper()
    hundred = Decimal("100")
    zero = Decimal("0.00")

    if is_intra:
        half_rate = gst_rate / hundred / Decimal("2")
        cgst = (taxable_value * half_rate).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
        sgst = (taxable_value * half_rate).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
        return cgst, sgst, zero, True
    else:
        igst = (taxable_value * gst_rate / hundred).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
        return zero, zero, igst, False
