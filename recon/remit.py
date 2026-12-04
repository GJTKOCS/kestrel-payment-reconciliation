"""Remittance emails (and transcribed payment advices) -> Remittance facts -> bank links.

Emails and advice transcriptions go through the same parser. Nothing here trusts the
sender's domain: several customers share one.
"""

import os
import re
from datetime import timedelta

from . import config as C
from .textutil import compact, find_utrs, norm_name, parse_dates, parse_money_mentions, to_date

ATTACH_RE = re.compile(r"^\s*attachments?\s*:\s*(.+?)\s*$", re.I | re.M)
FROM_RE = re.compile(r"^\s*from\s*:\s*(.*)$", re.I | re.M)
DATE_RE = re.compile(r"^\s*date\s*:\s*(.*)$", re.I | re.M)
EMAIL_ADDR_RE = re.compile(r"[\w.+-]+@[\w.-]+")
IMAGE_EXT = (".jpg", ".jpeg", ".png", ".gif", ".webp")


class Remittance:
    __slots__ = ("id", "date", "sender", "body", "advice_text", "attachments", "customers",
                 "signed", "amounts", "utrs", "refs", "po_invs", "desc_invs", "pay_dates",
                 "percents", "promise", "split_first", "split_last", "split_n", "adjust",
                 "duplicate", "nonpayment", "linked", "link_strength")

    def __init__(self, mid):
        self.id = mid
        self.date = None
        self.sender = ""
        self.body = ""
        self.advice_text = ""
        self.attachments = []
        self.customers = set()
        self.signed = False
        self.amounts = []
        self.utrs = set()
        self.refs = []
        self.po_invs = set()
        self.desc_invs = set()
        self.pay_dates = []
        self.percents = []
        self.promise = self.split_first = self.split_last = False
        self.split_n = None
        self.adjust = self.duplicate = self.nonpayment = False
        self.linked = []
        self.link_strength = None

    @property
    def text(self):
        return self.body + ("\n" + self.advice_text if self.advice_text else "")


def load_emails(data_dir):
    """Read remittances/*.txt (tolerant of encoding). Returns list sorted by id."""
    folder = os.path.join(data_dir, "remittances")
    out = []
    if not os.path.isdir(folder):
        return out
    names = sorted(os.listdir(folder))
    lower = {n.lower(): n for n in names}
    for n in names:
        if not n.lower().endswith(".txt") or n.lower().endswith(".truth.txt"):
            continue
        try:
            with open(os.path.join(folder, n), "rb") as f:
                raw = f.read()
            txt = raw.decode("utf-8-sig", errors="replace").replace("\r\n", "\n").replace("\r", "\n")
        except OSError:
            continue
        r = Remittance(n[:-4])
        r.body = txt
        m = FROM_RE.search(txt)
        if m:
            a = EMAIL_ADDR_RE.search(m.group(1))
            r.sender = (a.group(0) if a else m.group(1)).strip().lower()
        m = DATE_RE.search(txt)
        if m:
            r.date = to_date(m.group(1))
        for m in ATTACH_RE.finditer(txt):
            for part in re.split(r"[;,]\s*", m.group(1)):
                part = part.strip().strip("<>\"'")
                real = lower.get(os.path.basename(part).lower())
                if real and real.lower().endswith(IMAGE_EXT):
                    r.attachments.append(os.path.join(folder, real))
        out.append(r)
    return out


# ----------------------------------------------------------------------------- parsing

class PhraseIndex:
    """Customer phrases as token sequences, indexed by first token (no per-phrase regex)."""

    def __init__(self, phrases):
        self.by_first = {}
        for cid, ph in phrases:
            toks = tuple(ph.split())
            if toks:
                self.by_first.setdefault(toks[0], []).append((cid, toks, len(ph)))

    def hits(self, text):
        toks = norm_name(text).split()
        found = {}
        for k, t in enumerate(toks):
            for cid, ph, ln in self.by_first.get(t, ()):
                if tuple(toks[k:k + len(ph)]) == ph:
                    found[cid] = max(found.get(cid, 0), ln)
        return found


def find_customers(text, index):
    """Customers named in text; signature lines win over the body."""
    lines = [l for l in text.split("\n") if l.strip()]
    tail = " \n ".join(lines[-6:])
    unit = re.findall(r"(?:a unit of|on behalf of|division of|part of)\s+([^\n)]+)", text, re.I)
    hits = index.hits

    for scope in unit + [tail, text]:
        f = hits(scope)
        if f:
            best = max(f.values())
            # keep the most specific match(es); "BLUEFIN FOODS" beats "BLUEFIN"
            return {c for c, l in f.items() if l == best} if len(f) > 1 else set(f)
    return set()


def _drop_foreign_year_lines(text, ref):
    if not ref:
        return text
    keep = []
    for line in text.split("\n"):
        years = {int(y) for y in re.findall(r"\b(20\d\d)\b", line)}
        if years and all(abs(y - ref.year) > 1 for y in years):
            continue
        keep.append(line)
    return "\n".join(keep)


def parse(r, book, index, sender_map=None, unreliable=None):
    text = r.text
    head_end = text.find("\n\n")
    body_only = text[head_end:] if head_end >= 0 else text
    clean = _drop_foreign_year_lines(body_only, r.date)
    r.customers = find_customers(body_only, index)
    r.signed = bool(r.customers)
    if not r.customers and sender_map and r.sender in sender_map:
        r.customers = {sender_map[r.sender]}
    cust_curs = set()
    for c in r.customers:
        cust_curs.update(book.cust_currency.get(c, []))
    r.amounts = []
    for v, tol, cur in parse_money_mentions(clean):
        if cur != "INR" and cur not in cust_curs:
            continue                       # "$500" from an INR customer: not ours
        r.amounts.append((v, tol, cur))
    r.utrs = find_utrs(clean)
    refs = []
    for rx in C.EMAIL_REF_RES:
        for m in rx.finditer(clean):
            for n in re.findall(r"\d{2,6}", m.group(1)):
                v = int(n)
                if v not in refs:
                    refs.append(v)
    r.refs = [] if (unreliable and r.sender in unreliable) else refs
    r.po_invs = _po_in_text(book, clean)
    r.desc_invs = _desc_refs(book, clean, r.customers)
    r.pay_dates = [d for d in parse_dates(clean, r.date) if not r.date or abs((d - r.date).days) <= 45]
    r.percents = [p for p in re.findall(r"(\d+(?:\.\d+)?)\s*%", clean)]
    r.percents = [float(p) for p in r.percents]
    r.promise = bool(C.PROMISE_RE.search(clean))
    r.split_first = bool(C.SPLIT_FIRST_RE.search(clean))
    r.split_last = bool(C.SPLIT_LAST_RE.search(clean))
    m = C.SPLIT_N_RE.search(clean)
    r.split_n = (int(m.group(1)), int(m.group(2))) if m else None
    r.adjust = bool(C.ADJUST_RE.search(clean))
    r.duplicate = bool(C.DUPLICATE_RE.search(clean))
    r.nonpayment = bool(C.NON_PAYMENT_RE.search(clean)) and not r.utrs


def _po_in_text(book, text):
    out = set()
    comp = compact(text)
    for tok in set(re.findall(r"[A-Za-z0-9][A-Za-z0-9/\-]{4,}", text)):
        c = compact(tok)
        for inv in book.po_compact.get(c, ()):
            if len(c) >= 6:
                out.add(inv.id)
        if c.isdigit() and len(c) == C.PO_TAIL_DIGITS:
            for inv in book.po_tail.get(c, ()):
                out.add(inv.id)
    return out


def _desc_refs(book, text, customers):
    """'July pallet hire invoice for Kolkata' -> invoices with that service, city, month."""
    if not customers:
        return set()
    low = text.lower()
    words = set(re.findall(r"[a-z]+", low))
    months = {m[:3] for m in C.MONTH_NAMES if m in words or m[:3] in words}
    out = set()
    for c in sorted(customers):
        for inv in book.inv_by_cust.get(c, ()):
            if not inv.service or not inv.city:
                continue
            if inv.service in low and all(w in words for w in re.findall(r"[a-z]+", inv.city)):
                if not months or inv.month in months:
                    out.add(inv.id)
    return out


# ----------------------------------------------------------------------------- linking

def link(book, remits):
    """Attach each payment-describing remittance to the bank line(s) it describes."""
    # reversed lines stay in the pool: an email about a bounced payment must link to the
    # bounced line (and so go nowhere), not to another line that happens to fit
    active = [b for b in book.bank if b.kind in ("pay", "reversed", "reversed_maybe")]
    by_tail = {}
    for b in active:
        for d in b.digits:
            by_tail.setdefault(d[-C.REVERSAL_TAIL_DIGITS:], []).append(b)
    for r in remits:
        r.linked, r.link_strength = [], None
        if r.promise or r.nonpayment:
            continue
        # 1. UTR (full, or the line quotes its last 6+ digits)
        hits = []
        for u in sorted(r.utrs):
            for b in by_tail.get(u[-C.REVERSAL_TAIL_DIGITS:], ()):
                if any(u.endswith(d) or d.endswith(u) for d in b.digits) and _cust_ok(b, r):
                    hits.append(b)
        hits = sorted(set(hits), key=lambda b: b.id)
        if hits:
            r.linked, r.link_strength = [b for b in hits if b.kind == "pay"], "utr"
            continue
        # 2. amount + customer + date window
        if not r.amounts or not r.customers:
            continue
        lo_d, hi_d = _window(r)
        fits = []
        for b in active:
            if not (lo_d <= b.date <= hi_d) or not _cust_ok(b, r):
                continue
            if b.names and not (b.names & r.customers):
                continue
            for v, tol, cur in r.amounts:
                if cur != "INR":
                    continue
                low = v * (1 - C.GATEWAY_FEE_PCT / 100) if b.gateway else v - C.BANK_FEE_INR
                if low - tol - C.PAISE <= b.amt <= v + tol + C.PAISE:
                    fits.append(b)
                    break
        if not fits:
            continue
        ref_d = r.pay_dates[0] if r.pay_dates else r.date
        fits.sort(key=lambda b: (abs((b.date - ref_d).days) if ref_d else 0, b.id))
        if fits[0].kind != "pay":
            continue                       # the payment it describes bounced
        # rank the evidence: a line naming the sender's company, then a paise-exact amount
        named = [b for b in fits if b.names & r.customers]
        exact = [b for b in fits if any(cur == "INR" and abs(b.amt - v) <= C.PAISE and tol < 1
                                        for v, tol, cur in r.amounts)]
        if len(named) == 1:
            fits = named
        elif not named and len(exact) == 1:
            fits = exact
        if fits[0].kind != "pay":
            continue
        if len(fits) == 1 and len(r.customers) == 1:
            r.linked, r.link_strength = fits, "amount"
        else:
            r.linked, r.link_strength = fits[:1], "amount_weak"


def _cust_ok(b, r):
    return not b.names or not r.customers or bool(b.names & r.customers)


def _window(r):
    if r.pay_dates:
        return (min(r.pay_dates) - timedelta(days=C.LINK_PAYDATE_BEFORE),
                max(r.pay_dates) + timedelta(days=C.LINK_PAYDATE_AFTER))
    base = r.date
    return base - timedelta(days=C.LINK_EMAIL_BEFORE), base + timedelta(days=C.LINK_EMAIL_AFTER)


def apply_links(book, remits):
    """Push remittance facts onto the bank lines they are linked to."""
    for b in book.bank:
        b.links, b.cust_hint, b.hint_invs, b.adjust = [], set(), {}, []
        b.split_flag = b.dup_flag = False
    for r in remits:
        for b in r.linked:
            b.links.append((r, r.link_strength))
            if r.customers and (not b.names or b.names & r.customers):
                if r.link_strength in ("utr", "amount"):
                    b.cust_hint |= r.customers
            invs = set(r.po_invs) | set(r.desc_invs)
            for n in r.refs:
                for inv in book.inv_by_seq.get(n, ()):
                    if not r.customers or inv.cust in r.customers:
                        invs.add(inv.id)
            # an amount in the email equal to one of the customer's invoices also points at it,
            # if that invoice was payable when the money arrived (retainers repeat amounts)
            for v, tol, cur in r.amounts:
                for c in r.customers:
                    for inv in book.inv_by_cust.get(c, ()):
                        if inv.cur == cur and abs(inv.amount - v) <= min(tol, 1.0) and \
                                inv.due - timedelta(days=C.WINDOW_BEFORE_DUE) <= b.date <= \
                                inv.due + timedelta(days=C.WINDOW_AFTER_DUE):
                            invs.add(inv.id)
            rank = {"utr": 3, "amount": 2, "amount_weak": 1}
            for i in invs:
                prev = b.hint_invs.get(i)
                if prev is None or rank[r.link_strength] > rank[prev]:
                    b.hint_invs[i] = r.link_strength
            if r.adjust:
                b.adjust.append(r)
            if r.split_first or r.split_last or r.split_n:
                b.split_flag = True
            if r.duplicate:
                b.dup_flag = True
