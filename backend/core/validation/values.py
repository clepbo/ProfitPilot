"""Reading cell values the way validation needs them, without changing the
source. Each parser returns the value it understood and how it got there:

    ok           the cell already held this value (or plain text of it)
    reformatted  understood after removing decoration such as "₦" or ","
                 that a person should know about
    invalid      not a value of this type

Nothing here writes back to the file; the result is only used for checks.
"""

from __future__ import annotations

import datetime as dt
import math
import re
from typing import Any, Literal

Status = Literal["ok", "reformatted", "invalid"]

MIN_YEAR = 1900
MAX_YEAR = 2100

_PLAIN_NUMBER = re.compile(r"^-?(\d+|\d{1,3}(,\d{3})+)?(\.\d+)?([eE][-+]?\d+)?$")
# Currency signs and codes people type into amount cells.
_CURRENCY = re.compile(r"^(₦|NGN|N|\$|USD|US\$|£|GBP|€|EUR|KES|KSh|GHS|GH₵|₵|ZAR|R)\s*", re.I)
_ISO_DATE = re.compile(
    r"^(\d{4})[-/.](\d{1,2})[-/.](\d{1,2})(?:[ T](\d{1,2}):(\d{2})(?::(\d{2})(?:\.\d+)?)?)?$"
)
_DMY_DATE = re.compile(
    r"^(\d{1,2})[-/.](\d{1,2})[-/.](\d{2}|\d{4})(?:[ T](\d{1,2}):(\d{2})(?::(\d{2}))?)?$"
)


def is_blank(value: Any) -> bool:
    return value is None or (isinstance(value, str) and not value.strip())


def as_text(value: Any) -> str:
    """The cell as trimmed text, for IDs and categories. Whole floats lose
    their ".0" (Excel stores 1001 as 1001.0)."""
    if isinstance(value, float) and value.is_integer():
        return str(int(value))
    if isinstance(value, dt.datetime):
        return value.isoformat(sep=" ")
    return str(value).strip()


def parse_number(value: Any) -> tuple[float | None, Status]:
    if isinstance(value, bool):
        return None, "invalid"
    if isinstance(value, int | float):
        return (float(value), "ok") if math.isfinite(value) else (None, "invalid")
    if not isinstance(value, str):
        return None, "invalid"
    text = value.strip()
    if _PLAIN_NUMBER.match(text) and any(c.isdigit() for c in text):
        return float(text.replace(",", "")), "ok"
    negative = False
    cleaned = text
    if cleaned.startswith("(") and cleaned.endswith(")"):
        negative, cleaned = True, cleaned[1:-1].strip()
    if cleaned.startswith("-"):
        negative, cleaned = not negative, cleaned[1:].strip()
    cleaned = _CURRENCY.sub("", cleaned).replace(" ", "")
    if cleaned.startswith("-"):
        negative, cleaned = not negative, cleaned[1:]
    if cleaned and _PLAIN_NUMBER.match(cleaned) and any(c.isdigit() for c in cleaned):
        number = float(cleaned.replace(",", ""))
        return (-number if negative else number), "reformatted"
    return None, "invalid"


DateOrder = Literal["dmy", "mdy"]


def date_order_hint(value: Any) -> DateOrder | None:
    """For text like 13/04/2026, the only order it can be in; else None."""
    if not isinstance(value, str):
        return None
    match = _DMY_DATE.match(value.strip())
    if not match:
        return None
    first, second = int(match.group(1)), int(match.group(2))
    if first > 12 >= second:
        return "dmy"
    if second > 12 >= first:
        return "mdy"
    return None


def is_ambiguous_date_text(value: Any) -> bool:
    if not isinstance(value, str):
        return False
    match = _DMY_DATE.match(value.strip())
    return match is not None and int(match.group(1)) <= 12 and int(match.group(2)) <= 12


def _build(
    year: int, month: int, day: int, hour: str | None, minute: str | None, second: str | None
) -> dt.datetime | None:
    if not MIN_YEAR <= year <= MAX_YEAR:
        return None
    try:
        return dt.datetime(year, month, day, int(hour or 0), int(minute or 0), int(second or 0))
    except ValueError:
        return None


def parse_date(value: Any, order: DateOrder = "dmy") -> tuple[dt.datetime | None, Status]:
    """A date or date-time. Real Excel dates are taken as they are; text is
    read as year-month-day, or day/month/year (month/day/year when the
    column is clearly written that way)."""
    if isinstance(value, dt.datetime):
        ok = MIN_YEAR <= value.year <= MAX_YEAR
        return (value.replace(tzinfo=None), "ok") if ok else (None, "invalid")
    if isinstance(value, dt.date):
        if not MIN_YEAR <= value.year <= MAX_YEAR:
            return None, "invalid"
        return dt.datetime(value.year, value.month, value.day), "ok"
    if not isinstance(value, str):
        return None, "invalid"
    text = value.strip()
    match = _ISO_DATE.match(text)
    if match:
        y, m, d, hh, mm, ss = match.groups()
        parsed = _build(int(y), int(m), int(d), hh, mm, ss)
        return (parsed, "ok") if parsed else (None, "invalid")
    match = _DMY_DATE.match(text)
    if match:
        a, b, y, hh, mm, ss = match.groups()
        year = int(y) + 2000 if len(y) == 2 else int(y)
        day, month = (int(a), int(b)) if order == "dmy" else (int(b), int(a))
        parsed = _build(year, month, day, hh, mm, ss)
        return (parsed, "ok") if parsed else (None, "invalid")
    return None, "invalid"


def category_key(value: str) -> str:
    """Spelling-insensitive form of a category: case, spaces, punctuation and
    a plural "s" don't matter ("Drinks", " drinks", "DRINK" are the same)."""
    key = re.sub(r"[^a-z0-9]+", " ", value.casefold()).strip()
    words = [
        w[:-1] if len(w) > 3 and w.endswith("s") and not w.endswith("ss") else w
        for w in key.split()
    ]
    return " ".join(words)


def short(value: Any, limit: int = 80) -> str:
    """A cell for an issue message: text, cut to `limit` characters."""
    if value is None:
        return ""
    text = value.isoformat(sep=" ") if isinstance(value, dt.datetime) else str(value)
    if isinstance(value, dt.datetime) and value.time() == dt.time(0):
        text = value.date().isoformat()
    text = "".join(ch if ch.isprintable() else " " for ch in text)
    return text if len(text) <= limit else text[: limit - 1] + "…"
