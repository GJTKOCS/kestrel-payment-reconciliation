"""Load the dataset into plain records with the indexes every later stage needs.

Loading is tolerant: BOMs, CRLF, stray spaces, commas in amounts, blank dates and unknown
currencies never raise; a bad row is kept with neutral values or skipped.
"""

import csv
import os
import re
from collections import defaultdict
from datetime import timedelta

from . import config as C
from .textutil import compact, core_tokens, norm_name, to_date


def _f(x):
    try:
        return float(str(x).replace(",", "").replace("₹", "").strip())
    except (TypeError, ValueError):
        return None


def read_csv(path):
    if not os.path.exists(path):
        return []
    with open(path, encoding="utf-8-sig", newline="", errors="replace") as f:
        rows = []
        for r in csv.DictReader(f):
            rows.append({(k or "").strip().lower(): (v or "").strip() for k, v in r.items()})
        return rows


class Invoice:
    __slots__ = ("id", "cust", "no", "seq", "fy", "po", "po_c", "desc", "amount", "cur",
                 "inv_date", "due", "service", "city", "month")

    def __init__(self, r):
        self.id = r.get("invoice_id", "")
        self.cust = r.get("customer_id", "")
        self.no = r.get("invoice_no", "")
        m = re.search(r"(\d+)\s*$", self.no)
        self.seq = int(m.group(1)) if m else None
        m = re.search(r"(\d\d-\d\d)", self.no)
        self.fy = m.group(1) if m else None
        self.po = r.get("po_number", "")
        self.po_c = compact(self.po)
        self.desc = r.get("description", "")
        self.amount = _f(r.get("amount")) or 0.0
        self.cur = (r.get("currency") or "INR").upper() or "INR"
        self.inv_date = to_date(r.get("invoice_date"))
        self.due = to_date(r.get("due_date"))
        if self.due is None and self.inv_date is not None:
            self.due = self.inv_date + timedelta(days=30)
        if self.inv_date is None and self.due is not None:
            self.inv_date = self.due - timedelta(days=30)
        parts = [p.strip().lower() for p in re.split(r"\s+-\s+", self.desc)]
        self.service = parts[0] if parts else ""
        self.city = parts[1] if len(parts) > 1 else ""
        self.month = parts[2][:3] if len(parts) > 2 else ""


class Customer:
    __slots__ = ("id", "name", "aliases", "trading", "notes", "currency_hint")

    def __init__(self, r):
        self.id = r.get("customer_id", "")
        self.name = r.get("legal_name", "")
        self.notes = r.get("notes", "")
        self.aliases = [a.strip() for a in re.split(r"[;|,/]+", r.get("known_aliases", "")) if a.strip()]
        self.trading = re.findall(r"trades? as\s*['\"‘’“”]([^'\"‘’“”]+)['\"‘’“”]", self.notes, re.I)
        self.currency_hint = None


class BankLine:
    __slots__ = ("id", "date", "desc", "amt", "kind", "gateway", "names", "name_len", "refs",
                 "ref_invs", "po_invs", "digits", "utrs", "links", "cust_hint", "hint_invs",
                 "adjust", "split_flag", "dup_flag", "reasons")

    def __init__(self, r):
        self.id = r.get("txn_id", "")
        self.date = to_date(r.get("date"))
        self.desc = r.get("description", "")
        self.amt = _f(r.get("amount_inr"))
        self.kind = "pay"
        self.gateway = None
        self.names = set()       # customers named in the description
        self.name_len = 0
        self.refs = []           # invoice sequence numbers quoted
        self.ref_invs = set()    # invoices those references can mean
        self.po_invs = set()
        self.digits = set()
        self.utrs = set()
        self.links = []          # (Remittance, strength) linked to this line
        self.cust_hint = set()   # customers implied by linked remittances
        self.hint_invs = {}      # invoice id -> strength ("utr" | "amount") from remittances
        self.adjust = []         # linked remittances that state adjustments
        self.split_flag = False
        self.dup_flag = False
        self.reasons = []

    @property
    def customers(self):
        return self.names | self.cust_hint


class Book:
    """The whole dataset plus indexes."""

    def __init__(self, data_dir):
        self.data_dir = data_dir
        self.customers = {}
        for r in read_csv(os.path.join(data_dir, "customers.csv")):
            c = Customer(r)
            if c.id:
                self.customers[c.id] = c
        self.invoices = {}
        for r in read_csv(os.path.join(data_dir, "invoices.csv")):
            inv = Invoice(r)
            if inv.id and inv.due is not None:
                self.invoices[inv.id] = inv
        self.bank = []
        for r in read_csv(os.path.join(data_dir, "bank.csv")):
            b = BankLine(r)
            if b.id and b.date is not None and b.amt is not None:
                self.bank.append(b)
        self.bank.sort(key=lambda b: (b.date, b.id))
        self.bank_by_id = {b.id: b for b in self.bank}
        self.fx = {}
        for r in read_csv(os.path.join(data_dir, "fx_rates.csv")):
            d, v = to_date(r.get("date")), _f(r.get("inr_per_unit"))
            if d and v:
                self.fx[((r.get("currency") or "").upper(), d)] = v
        self._build_indexes()

    def _build_indexes(self):
        self.inv_by_cust = defaultdict(list)
        self.inv_by_seq = defaultdict(list)
        self.po_full = defaultdict(list)       # digit-only PO -> invoices
        self.po_tail = defaultdict(list)       # last 8 digits of digit-only PO -> invoices
        self.po_alpha_tail = defaultdict(list)  # trailing digits of alnum PO -> invoices
        self.po_compact = defaultdict(list)
        for inv in sorted(self.invoices.values(), key=lambda i: i.id):
            self.inv_by_cust[inv.cust].append(inv)
            if inv.seq is not None:
                self.inv_by_seq[inv.seq].append(inv)
            if inv.po_c:
                self.po_compact[inv.po_c].append(inv)
                if inv.po_c.isdigit() and len(inv.po_c) >= C.PO_MIN_DIGITS:
                    self.po_full[inv.po_c].append(inv)
                    if len(inv.po_c) > C.PO_TAIL_DIGITS:
                        self.po_tail[inv.po_c[-C.PO_TAIL_DIGITS:]].append(inv)
                elif len(inv.po_c) >= C.PO_MIN_COMPACT:
                    m = re.search(r"(\d+)$", inv.po_c)
                    if m:
                        self.po_alpha_tail[m.group(1)].append(inv)
        self.cust_currency = {}
        for cid, invs in self.inv_by_cust.items():
            curs = sorted({i.cur for i in invs})
            self.cust_currency[cid] = curs
        self.fx_dates = defaultdict(list)
        for (cur, d) in self.fx:
            self.fx_dates[cur].append(d)
        for cur in self.fx_dates:
            self.fx_dates[cur].sort()

    # ------------------------------------------------------------------ fx
    def rate(self, cur, d):
        """INR per unit for `cur` on date d, or the nearest date within FX_NEAREST_DAYS."""
        if cur == "INR":
            return 1.0
        v = self.fx.get((cur, d))
        if v:
            return v
        for k in range(1, C.FX_NEAREST_DAYS + 1):
            for dd in (d - timedelta(days=k), d + timedelta(days=k)):
                v = self.fx.get((cur, dd))
                if v:
                    return v
        return None

    def customer_keys(self, extra_aliases=None):
        """(customer_id, compact key, min match length) for name matching."""
        out = []
        extra_aliases = extra_aliases or {}
        for c in sorted(self.customers.values(), key=lambda c: c.id):
            names = [c.name] + c.aliases + extra_aliases.get(c.id, [])
            for n in names:
                toks = core_tokens(n)
                if not toks:
                    continue
                key = "".join(toks)
                if len(toks) > 1:
                    min_len = min(len(key), len(toks[0]) + 2)
                else:
                    min_len = len(key)
                if min_len >= 4:
                    out.append((c.id, key, min_len))
            for t in c.trading:
                key = compact(t)
                if len(key) >= 4:
                    out.append((c.id, key, len(key)))
        return out

    def customer_phrases(self):
        """(customer_id, normalised phrase) used to find a customer named in free text."""
        out = []
        for c in sorted(self.customers.values(), key=lambda c: c.id):
            ph = {" ".join(core_tokens(c.name))}
            for a in c.aliases:
                t = " ".join(core_tokens(a))
                if len(t.split()) > 1:
                    ph.add(t)
            for t in c.trading:
                ph.add(norm_name(t))
            for p in sorted(ph):
                if len(p) >= 4:
                    out.append((c.id, p))
        return out
