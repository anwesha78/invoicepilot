"""One number format per currency, used everywhere text leaves the system (reasons, emails, digests, exports).

INR uses Indian grouping (8,08,858.40); every other currency uses international grouping (808,858.40).
"""
from __future__ import annotations

import re

SYMBOL = {"INR": "₹", "USD": "$", "EUR": "€", "GBP": "£"}


def _group_indian(int_part: str) -> str:
    if len(int_part) <= 3:
        return int_part
    head, tail = int_part[:-3], int_part[-3:]
    pairs = []
    while len(head) > 2:
        pairs.insert(0, head[-2:])
        head = head[:-2]
    if head:
        pairs.insert(0, head)
    return ",".join(pairs) + "," + tail


def amount(v, cur: str | None = "INR", decimals: int = 2) -> str:
    """Grouped number without a symbol: 808858.4 -> '8,08,858.40' (INR) or '808,858.40' (others)."""
    if v is None or v == "":
        return "-"
    try:
        x = float(v)
    except (TypeError, ValueError):
        return str(v)
    sign = "-" if x < 0 else ""
    s = f"{abs(x):.{decimals}f}"
    ip, _, dp = s.partition(".")
    ip = _group_indian(ip) if (cur or "INR").upper() == "INR" else f"{int(ip):,}"
    return sign + ip + ("." + dp if dp else "")


def money(v, cur: str | None = "INR") -> str:
    """'₹8,08,858.40', '$1,234.50', '€12,000.00'; unknown codes keep the code: 'AED 1,200.00'."""
    if v is None or v == "":
        return "-"
    c = (cur or "INR").upper()
    sym = SYMBOL.get(c)
    a = amount(v, c)
    neg = a.startswith("-")
    a = a.lstrip("-")
    return ("-" if neg else "") + (f"{sym}{a}" if sym else f"{c} {a}")


_NUM = re.compile(r"(?<![\w.])(\d{1,3}(?:,\d{3})+|\d{4,})\.(\d{2})(?![\d])")


def regroup(text: str, cur: str | None = "INR") -> str:
    """Re-group every 'x,xxx.xx' style amount inside free text to the currency's format."""
    return _NUM.sub(lambda m: amount(float(m.group(1).replace(",", "") + "." + m.group(2)), cur), text or "")
