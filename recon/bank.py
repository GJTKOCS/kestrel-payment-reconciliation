"""Bank-line analysis: reversals, non-customer lines, gateways, references, names."""

import re
from collections import defaultdict
from datetime import timedelta

from . import config as C
from .textutil import digit_runs, find_utrs, norm_name

_NONCUST = [re.compile(p) for p in C.NON_CUSTOMER_PATTERNS]


class NameMatcher:
    """Longest-prefix customer-name matching on compacted description tokens."""

    def __init__(self, keys):
        self.by_head = defaultdict(list)
        for cid, key, min_len in keys:
            self.by_head[key[:4]].append((cid, key, min_len))

    def match(self, text):
        toks = norm_name(text).split()
        comp = "".join(toks)
        starts, pos = [], 0
        for t in toks:
            starts.append(pos)
            pos += len(t)
        best, found = 0, set()
        for s in starts:
            for cid, key, min_len in self.by_head.get(comp[s:s + 4], ()):
                n, lim = 0, min(len(key), len(comp) - s)
                while n < lim and comp[s + n] == key[n]:
                    n += 1
                if n < min_len:
                    continue
                # the match must end on a token boundary or consume the whole key
                end = s + n
                if n < len(key) and end < len(comp) and end not in starts and comp[end].isalpha():
                    continue
                if n > best:
                    best, found = n, {cid}
                elif n == best:
                    found.add(cid)
        return found, best


def gateway_of(desc):
    toks = set(norm_name(desc).split())
    up = desc.upper()
    for g, keys in sorted(C.GATEWAYS.items()):
        for k in keys:
            if k in toks or up.startswith(k):
                return g
    return None


def bank_refs(desc):
    up = desc.upper()
    nums = []
    for rx in C.BANK_REF_RES:
        for m in rx.finditer(up):
            for n in re.findall(r"\d{2,6}", m.group(1)):
                v = int(n)
                if v not in nums:
                    nums.append(v)
    return nums


def po_matches(book, desc):
    """Invoices whose PO is quoted in the description (full, 8-digit tail or compact form)."""
    out = set()
    up = desc.upper()
    comp = re.sub(r"[^A-Z0-9]", "", up)
    for run in digit_runs(up, lo=C.PO_MIN_DIGITS, hi=12):
        for inv in book.po_full.get(run, ()):
            out.add(inv.id)
        if len(run) == C.PO_TAIL_DIGITS:
            for inv in book.po_tail.get(run, ()):
                out.add(inv.id)
    for run in set(re.findall(r"\d{2,}", comp)):
        for inv in book.po_alpha_tail.get(run, ()):
            if inv.po_c in comp:
                out.add(inv.id)
    return out


def analyse(book, matcher):
    """Fill in per-line facts. Returns nothing; mutates book.bank."""
    for b in book.bank:
        b.digits = digit_runs(b.desc, lo=C.REVERSAL_TAIL_DIGITS, hi=22)
        b.utrs = find_utrs(b.desc)
        if b.amt <= 0:
            b.kind = "neg"
            continue
        b.names, b.name_len = matcher.match(b.desc)
        b.gateway = gateway_of(b.desc)
        up = norm_name(b.desc)
        if not b.names and any(rx.search(up) or rx.search(b.desc.upper()) for rx in _NONCUST):
            b.kind = "noncust"
            b.reasons.append("non-customer keyword")
            continue
        b.refs = bank_refs(b.desc)
        for n in b.refs:
            for inv in book.inv_by_seq.get(n, ()):
                b.ref_invs.add(inv.id)
        b.po_invs = po_matches(book, b.desc)
    pair_reversals(book)


def _tail_match(a_runs, b_runs):
    for x in a_runs:
        for y in b_runs:
            s, l = (x, y) if len(x) <= len(y) else (y, x)
            if len(s) >= C.REVERSAL_TAIL_DIGITS and l.endswith(s):
                return True
    return False


def pair_reversals(book):
    """A negative line cancels the earlier positive line of the same absolute amount."""
    for r in book.bank:
        if r.kind != "neg":
            continue
        target = abs(r.amt)
        cands = [b for b in book.bank
                 if b.kind in ("pay", "noncust") and abs(b.amt - target) <= C.PAISE
                 and b.date is not None and timedelta(0) <= r.date - b.date <= timedelta(days=C.REVERSAL_MAX_DAYS)]
        if not cands:
            continue
        tagged = [b for b in cands if _tail_match(r.digits, b.digits)]
        r.kind = "reversal"
        if len(tagged) == 1 or (not tagged and len(cands) == 1):
            orig = (tagged or cands)[0]
            orig.kind = "reversed"
            orig.reasons.append("reversed by " + r.id)
            continue
        # cannot tell which line bounced: none of them may be trusted as a payment
        for b in (tagged or cands):
            b.kind = "reversed_maybe"
            b.reasons.append("possibly reversed by " + r.id)
