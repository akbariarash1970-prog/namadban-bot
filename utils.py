"""Formatting / text helpers."""
from __future__ import annotations

import html
import math
import re

PERSIAN_DIGITS = str.maketrans("0123456789", "۰۱۲۳۴۵۶۷۸۹")


def esc(text: object) -> str:
    return html.escape(str(text), quote=False)


def fa_digits(text: str) -> str:
    return str(text).translate(PERSIAN_DIGITS)


def fmt_num(value: float | None, digits: int = 2) -> str:
    if value is None or (isinstance(value, float) and (math.isnan(value) or math.isinf(value))):
        return "—"
    if abs(value) >= 1000:
        return f"{value:,.{digits}f}"
    return f"{value:.{digits}f}"


def fmt_volume(value: float | None) -> str:
    if not value:
        return "—"
    for unit, suffix in ((1_000_000_000, "B"), (1_000_000, "M"), (1_000, "K")):
        if value >= unit:
            return f"{value / unit:.2f}{suffix}"
    return f"{value:,.0f}"


def fmt_pct(value: float | None) -> str:
    if value is None:
        return "—"
    arrow = "🟢" if value > 0 else ("🔴" if value < 0 else "⚪️")
    return f"{arrow} {value:+.2f}%"


def rial_to_toman(value: float | None) -> float | None:
    return None if value is None else value / 10.0


def normalize_symbol(raw: str) -> str:
    """Trim noise: spaces, leading $, #, @."""
    sym = (raw or "").strip()
    sym = re.sub(r"^[\s$#@]+", "", sym)
    return sym.upper() if sym.isascii() else sym


def has_persian(text: str) -> bool:
    return bool(re.search(r"[\u0600-\u06FF]", text or ""))


def tone(value: float | None) -> str:
    if value is None:
        return "⚪️"
    return "🟢" if value > 0 else ("🔴" if value < 0 else "⚪️")
