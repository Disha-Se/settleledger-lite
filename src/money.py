"""Money helpers. All amounts are stored as integer paise; format to rupees only for display."""
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP


def parse_rupees_to_paise(text) -> int:
    """'1,250.50' -> 125050. Rejects more than 2 decimals, negatives and garbage."""
    s = str(text).replace(",", "").replace("₹", "").strip()
    try:
        d = Decimal(s)
    except InvalidOperation:
        raise ValueError(f"Not a valid amount: {text!r}")
    if d < 0:
        raise ValueError("Amount cannot be negative")
    if d != d.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP):
        raise ValueError("Use at most 2 decimal places")
    return int((d * 100).to_integral_value(rounding=ROUND_HALF_UP))


def _indian_group(n: int) -> str:
    s = str(n)
    if len(s) <= 3:
        return s
    head, tail = s[:-3], s[-3:]
    parts = []
    while len(head) > 2:
        parts.insert(0, head[-2:])
        head = head[:-2]
    if head:
        parts.insert(0, head)
    return ",".join(parts + [tail])


def format_paise(paise: int) -> str:
    """12345678 -> '₹1,23,456.78' (Indian digit grouping). Negative values keep their sign."""
    sign = "-" if paise < 0 else ""
    p = abs(int(paise))
    return f"{sign}₹{_indian_group(p // 100)}.{p % 100:02d}"
