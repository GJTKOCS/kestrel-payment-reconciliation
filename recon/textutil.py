"""Small, dependency-free text helpers shared by every parser.

Everything here is pure: given a string, return structured facts. No knowledge of
specific customers, IDs or amounts lives in this module.
"""

import re
from datetime import date, timedelta

LEGAL_SUFFIXES = {
    "PVT", "PRIVATE", "LTD", "LIMITED", "LLP", "LLC", "INC", "CORP", "CORPORATION", "SAS", "GMBH",
    "CO", "COMPANY", "PLC", "AG", "SA", "BV", "THE", "AND", "OF", "&", "M/S", "MS",
}

# ----------------------------------------------------------------------------- names

def norm_name(s):
    """Upper-case, punctuation to spaces, collapse whitespace."""
    return re.sub(r"\s+", " ", re.sub(r"[^A-Z0-9 ]", " ", (s or "").upper())).strip()


def core_tokens(s):
    """Name tokens without legal-form noise: 'Meghna Textiles LLP' -> ['MEGHNA', 'TEXTILES']."""
    return [t for t in norm_name(s).split() if t not in LEGAL_SUFFIXES]


def compact(s):
    return re.sub(r"[^A-Z0-9]", "", (s or "").upper())


# ----------------------------------------------------------------------------- money

_NUM = r"(\d{1,3}(?:,\d{2,3})+(?:\.\d+)?|\d+(?:\.\d+)?)"
_CUR = r"(?:INR|RS\.?|₹|RUPEES|USD|\$|EUR|€)"
_MONEY_RE = re.compile(
    r"(?P<cur>" + _CUR + r")\s*" + _NUM + r"(?:\s*(?P<lakh>LAKHS?|LACS?|L\b|CRORES?|CR\b))?"
    r"|" + _NUM + r"\s*(?P<lakh2>LAKHS?|LACS?|CRORES?)",
    re.I,
)


def parse_money_mentions(text):
    """Return list of (value, tolerance, currency) for every amount written in text.

    Handles Indian digit grouping (1,23,900.00), 'Rs.', '₹', 'INR', and lakh/crore
    shorthand ('₹0.52 lakh' -> 52000 with tolerance 500, because the writer rounded).
    """
    out = []
    for m in _MONEY_RE.finditer(text or ""):
        cur = (m.group("cur") or "").upper()
        num = m.group(2) if m.group(2) is not None else m.group(4)
        unit = (m.group("lakh") or m.group("lakh2") or "").upper()
        try:
            v = float(num.replace(",", ""))
        except (TypeError, ValueError):
            continue
        tol = 0.011
        if unit.startswith(("LAKH", "LAC")) or unit == "L":
            decimals = len(num.split(".")[1]) if "." in num else 0
            tol = 0.5 * 10 ** (-decimals) * 1e5 + 1
            v *= 1e5
        elif unit.startswith("CR"):
            decimals = len(num.split(".")[1]) if "." in num else 0
            tol = 0.5 * 10 ** (-decimals) * 1e7 + 1
            v *= 1e7
        if cur in ("USD", "$"):
            c = "USD"
        elif cur in ("EUR", "€"):
            c = "EUR"
        elif cur:
            c = "INR"
        else:
            c = "INR"
        if v <= 0:
            continue
        out.append((round(v, 2), tol, c))
    return out


def parse_percent_mentions(text):
    return [float(x) for x in re.findall(r"(\d+(?:\.\d+)?)\s*%", text or "")]


# ----------------------------------------------------------------------------- references

UTR_RE = re.compile(r"(?<!\d)(\d{12})(?!\d)")


def find_utrs(text):
    return set(UTR_RE.findall(text or ""))


def digit_runs(text, lo=4, hi=22):
    return set(m for m in re.findall(r"\d+", text or "") if lo <= len(m) <= hi)


# ----------------------------------------------------------------------------- dates

MONTHS = {m: i + 1 for i, m in enumerate(
    ["JAN", "FEB", "MAR", "APR", "MAY", "JUN", "JUL", "AUG", "SEP", "OCT", "NOV", "DEC"])}
WEEKDAYS = {d: i for i, d in enumerate(["MON", "TUE", "WED", "THU", "FRI", "SAT", "SUN"])}


def parse_dates(text, ref):
    """Dates mentioned in a message, resolved against the message date `ref`.

    Understands ISO, dd/mm/yyyy, '26 Aug', 'today', 'yesterday', weekday names
    (most recent such day on or before ref)."""
    found = []
    t = text or ""
    for y, m, d in re.findall(r"(20\d\d)-(\d\d)-(\d\d)", t):
        _add(found, int(y), int(m), int(d))
    for d, m, y in re.findall(r"\b(\d{1,2})[/.](\d{1,2})[/.](20\d\d)\b", t):
        _add(found, int(y), int(m), int(d))
    for d, mon in re.findall(r"\b(\d{1,2})\s*(JAN|FEB|MAR|APR|MAY|JUN|JUL|AUG|SEP|OCT|NOV|DEC)[A-Z]*\b", t.upper()):
        y = ref.year if ref else 2026
        dd = _add(found, y, MONTHS[mon], int(d))
        if dd and ref and dd > ref + timedelta(days=60):
            found.pop()
            _add(found, y - 1, MONTHS[mon], int(d))
    up = t.upper()
    if ref:
        if re.search(r"\bTODAY\b", up):
            found.append(ref)
        if re.search(r"\bYESTERDAY\b", up):
            found.append(ref - timedelta(days=1))
        for name, wd in WEEKDAYS.items():
            if re.search(r"\b" + name + r"[A-Z]*DAY\b|\b" + name + r"\b", up):
                delta = (ref.weekday() - wd) % 7
                found.append(ref - timedelta(days=delta))
    return found


def _add(found, y, m, d):
    try:
        dd = date(y, m, d)
    except ValueError:
        return None
    found.append(dd)
    return dd


def to_date(s):
    try:
        return date.fromisoformat(str(s).strip()[:10])
    except ValueError:
        return None
