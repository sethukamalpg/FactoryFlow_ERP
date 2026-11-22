"""
Indian GST Calculation Engine for FactoryFlow.

Core Principles:
1. Factory Home State is Tamil Nadu (Code: 'TN').
2. Intra-state supplies (TN -> TN) are taxed under CGST + SGST (split equally).
3. Inter-state supplies (TN -> KA, KL, AP, etc.) are taxed under IGST (full rate).
4. Strict Decimal arithmetic with ROUND_HALF_UP rounding on paisa (0.01).
"""
from __future__ import annotations

from decimal import Decimal, ROUND_HALF_UP

OUR_STATE_CODE = "TN"


def compute_gst_split(
    taxable_value: Decimal,
    gst_rate: Decimal,
    customer_state_code: str,
) -> tuple[Decimal, Decimal, Decimal, bool]:
    """Compute (cgst, sgst, igst, is_intra_state) for a taxable amount.

    - gst_rate is total percentage (e.g., 5.0000 = 5%).
    - Returns exact 2-decimal rounded amounts.
    """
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
