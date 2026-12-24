"""Indian currency grouping and display helpers. Display only; never used in calculations."""
from __future__ import annotations

import math
from decimal import ROUND_HALF_UP, Decimal


def _group(n: str) -> str:
    if len(n) <= 3:
        return n
    head, tail = n[:-3], n[-3:]
    parts = []
    while len(head) > 2:
        parts.insert(0, head[-2:])
        head = head[:-2]
    return ",".join([head, *parts, tail] if head else [*parts, tail])


def paisa(x: float) -> Decimal:
    return Decimal(repr(float(x))).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)


def inr(x: float | None, decimals: int = 2, sign: bool = False) -> str:
    if x is None or not math.isfinite(x):
        return "N/A"
    q = Decimal(repr(float(x))).quantize(Decimal(1).scaleb(-decimals), rounding=ROUND_HALF_UP)
    neg, s = q < 0, f"{abs(q):.{decimals}f}"
    whole, _, frac = s.partition(".")
    pre = "-" if neg else ("+" if sign and q > 0 else "")
    return f"{pre}₹{_group(whole)}{'.' + frac if frac else ''}"


def pct(x: float | None, decimals: int = 2, sign: bool = False) -> str:
    if x is None or not math.isfinite(x):
        return "N/A"
    v = round(100 * x, decimals) + 0.0
    return f"{v:+.{decimals}f}%" if sign and v else f"{v:.{decimals}f}%"


def num(x: float | None, decimals: int = 2) -> str:
    if x is None or (isinstance(x, float) and not math.isfinite(x)):
        return "N/A"
    return f"{x:.{decimals}f}"
