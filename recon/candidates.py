"""Candidate groups for a bank line, built on one amount rule (interval arithmetic, D6).

For a line on date d, every invoice has an acceptable INR interval [lo, hi]. A group of
n bank lines and k invoices fits when  sum(lo) - fee*n <= total <= sum(hi).  Singles,
batches, mixed-currency batches, gateway settlements and splits all use this test.
"""

import bisect
import re
import time
from collections import defaultdict
from datetime import timedelta

from . import config as C


class Cand:
    __slots__ = ("lines", "invs", "kind", "p", "reasons", "key", "score")

    def __init__(self, lines, invs, kind, reasons=(), score=0.0):
        self.lines = tuple(sorted(lines))
        self.invs = tuple(sorted(invs))
        self.kind = kind
        self.p = C.TIER_P.get(kind, 0.5)
        self.reasons = list(reasons)
        self.key = (self.lines, self.invs)
        self.score = score


TIER = {"ref": 1, "ref_batch_fill": 1, "utr_remit": 2, "remit": 2, "adjusted": 2,
        "split_ref": 2, "split_balance": 2, "named": 3, "named_batch": 3, "remit_weak": 4,
        "named_contradicted": 4,
        "nameless": 5, "nameless_fx": 5, "nameless_batch": 5}


class Intervals:
    """Acceptable INR interval of each invoice for a payment on date d."""

    def __init__(self, book):
        self.book = book
        self._cache = {}

    def get(self, inv, d, gateway=False):
        k = (inv.id, d, bool(gateway))
        v = self._cache.get(k)
        if v is not None:
            return v
        if inv.cur == "INR":
            lo = hi = inv.amount
        else:
            rates = [self.book.rate(inv.cur, d + timedelta(days=o)) for o in C.FX_DAY_OFFSETS]
            rates = [r for r in rates if r]
            if not rates:
                v = (None, None)
                self._cache[k] = v
                return v
            a = inv.amount
            vals = [min(rates) * a * (1 - C.FX_SPREAD_PCT / 100), max(rates) * a * (1 + C.FX_OVER_PCT / 100),
                    min(rates) * a * (1 + C.FX_OVER_PCT / 100), max(rates) * a * (1 - C.FX_SPREAD_PCT / 100)]
            lo, hi = min(vals), max(vals)
        if gateway and lo > 0:
            lo = lo * (1 - C.GATEWAY_FEE_PCT / 100)
        v = (lo, hi)
        self._cache[k] = v
        return v


def band_ok(total, slo, shi, n_lines):
    return slo - C.BANK_FEE_INR * n_lines - C.PAISE <= total <= shi + C.PAISE


def in_window(inv, d):
    return inv.due - timedelta(days=C.WINDOW_BEFORE_DUE) <= d <= inv.due + timedelta(days=C.WINDOW_AFTER_DUE)


def in_ref_window(inv, d):
    return (inv.inv_date - timedelta(days=C.REF_WINDOW_BEFORE_INVOICE) <= d
            <= inv.due + timedelta(days=C.REF_WINDOW_AFTER_DUE))


def in_batch_window(inv, d):
    return (inv.due - timedelta(days=C.BATCH_DUE_AFTER) <= d <= inv.due + timedelta(days=C.BATCH_DUE_BEFORE)
            and inv.inv_date <= d)


def in_nameless_batch_window(inv, d):
    return (inv.due - timedelta(days=C.WINDOW_BEFORE_DUE) <= d
            <= inv.due + timedelta(days=C.NAMELESS_BATCH_AFTER_DUE) and inv.inv_date <= d)


def subsets(items, total, n_lines, min_size, max_size, limit=3, deadline=None):
    """items: list of (id, lo, hi) with lo > 0. Returns up to `limit` id-tuples whose
    interval band contains total (bounded depth-first search with pruning)."""
    items = sorted((x for x in items if x[1] is not None and x[1] > 0), key=lambda x: (x[1], x[0]))
    if not items or max_size <= 0:
        return []
    fee = C.BANK_FEE_INR * n_lines
    his = sorted((x[2] for x in items), reverse=True)
    top = [0.0]
    for h in his[:max_size]:
        top.append(top[-1] + h)
    out = []
    n = len(items)
    steps = [0]

    def dfs(i, chosen, slo, shi):
        if len(out) >= limit:
            return
        steps[0] += 1
        if deadline and steps[0] % 4096 == 0 and time.time() > deadline:
            raise TimeoutError
        k = len(chosen)
        if k >= min_size and band_ok(total, slo, shi, n_lines):
            out.append(tuple(chosen))
        if k == max_size:
            return
        if shi + top[min(max_size - k, len(top) - 1)] + C.PAISE < total:
            return
        for j in range(i, n):
            _, lo, hi = items[j]
            if slo + lo - fee - C.PAISE > total:
                break
            chosen.append(items[j][0])
            dfs(j + 1, chosen, slo + lo, shi + hi)
            chosen.pop()
            if len(out) >= limit:
                return

    dfs(0, [], 0.0, 0.0)
    return out


class Generator:
    """Builds candidate groups for bank lines over the currently open invoices."""

    def __init__(self, book, iv, deadline=None, t0=None):
        self.book = book
        self.t0 = t0
        self.iv = iv
        self.deadline = deadline
        self.open_inv = set(book.invoices)
        self.open_lines = {b.id for b in book.bank if b.kind == "pay"}
        self._rebuild_amount_index()

    def _rebuild_amount_index(self):
        mean = {}
        for (cur, _d), v in self.book.fx.items():
            mean.setdefault(cur, []).append(v)
        self.mean_rate = {c: sum(v) / len(v) for c, v in mean.items()}
        rows = []
        for iid in self.open_inv:
            inv = self.book.invoices[iid]
            r = 1.0 if inv.cur == "INR" else self.mean_rate.get(inv.cur)
            if r and inv.amount > 0:
                rows.append((inv.amount * r, iid))
        rows.sort()
        self.amt_keys = [r[0] for r in rows]
        self.amt_ids = [r[1] for r in rows]

    def close(self, lines, invs):
        self.open_lines.difference_update(lines)
        self.open_inv.difference_update(invs)
        self._rebuild_amount_index()

    # ------------------------------------------------------------------ helpers
    def _fits(self, b_total, d, gw, invs, n_lines=1):
        slo = shi = 0.0
        for inv in invs:
            lo, hi = self.iv.get(inv, d, gw)
            if lo is None:
                return False
            slo += lo
            shi += hi
        return band_ok(b_total, slo, shi, n_lines)

    def _open_of(self, cust):
        return [i for i in self.book.inv_by_cust.get(cust, ()) if i.id in self.open_inv]

    def _items(self, invs, d, gw):
        out = []
        for inv in invs:
            lo, hi = self.iv.get(inv, d, gw)
            if lo is not None:
                out.append((inv.id, lo, hi))
        return out

    def _amount_near(self, total, slack_pct=3.5):
        lo = bisect.bisect_left(self.amt_keys, total * (1 - slack_pct / 100) - C.BANK_FEE_INR)
        hi = bisect.bisect_right(self.amt_keys, total * (1 + slack_pct / 100) + C.BANK_FEE_INR)
        return [self.book.invoices[i] for i in self.amt_ids[lo:hi]]

    # ------------------------------------------------------------------ per line
    def for_line(self, b, allow_nameless_batch=True):
        out = {}
        d, gw, tot = b.date, bool(b.gateway), b.amt
        inv = self.book.invoices
        custs = b.customers

        def add(lines, invs, kind, why):
            c = Cand(lines, invs, kind, why)
            prev = out.get(c.key)
            if prev is None or TIER[kind] < TIER[prev.kind] or (
                    TIER[kind] == TIER[prev.kind] and c.p > prev.p):
                out[c.key] = c

        # A. bank-description reference / PO anchors
        anchors = [inv[i] for i in sorted(b.ref_invs | b.po_invs) if i in self.open_inv]
        anchors = [a for a in anchors if in_ref_window(a, d) and (not b.names or a.cust in b.names)]
        self._anchored(b, anchors, "ref", "ref_batch_fill", "split_ref", add)

        # B. invoices pointed at by linked remittances
        for level, kind in (("utr", "utr_remit"), ("amount", "remit"), ("amount_weak", "remit_weak")):
            hints = [inv[i] for i, s in sorted(b.hint_invs.items()) if s == level and i in self.open_inv]
            hints = [h for h in hints if in_ref_window(h, d) and (not b.names or h.cust in b.names)]
            self._anchored(b, hints, kind, kind, "split_balance" if level != "amount_weak" else kind, add)
            if level != "amount_weak":
                self._adjusted(b, hints, add)

        # C. named customer (description, learned alias, or linked email)
        for c in sorted(custs):
            opens = self._open_of(c)
            for i in opens:
                if in_window(i, d) and self._fits(tot, d, gw, [i]):
                    # a quoted reference that points elsewhere makes this a guess, not a match
                    k = "named_contradicted" if b.refs and i.seq not in b.refs else "named"
                    add([b.id], [i.id], k, ["named " + c])
            pool = [i for i in opens if in_batch_window(i, d)]
            if len(pool) >= 2:
                for s in subsets(self._items(pool, d, gw), tot, 1, C.BATCH_MIN, C.BATCH_MAX, 3, self.deadline):
                    add([b.id], s, "named_batch", ["named batch " + c])

        # D. nameless: identity only from the amount
        if not custs and not b.names:
            for i in self._amount_near(tot):
                if in_window(i, d) and self._fits(tot, d, gw, [i]):
                    add([b.id], [i.id], "nameless" if i.cur == "INR" else "nameless_fx", ["amount only"])
            if allow_nameless_batch:
                self._nameless_batch(b, add)
        return list(out.values())

    def _anchored(self, b, anchors, k_exact, k_fill, k_split, add):
        if not anchors:
            return
        d, gw, tot = b.date, bool(b.gateway), b.amt
        by_c = defaultdict(list)
        for a in anchors:
            by_c[a.cust].append(a)
        for c, A in sorted(by_c.items()):
            found = False
            if len(A) > 1 and self._fits(tot, d, gw, A):
                add([b.id], [a.id for a in A], k_exact, ["anchors " + ",".join(a.id for a in A)])
                found = True
            for a in A:
                if self._fits(tot, d, gw, [a]):
                    add([b.id], [a.id], k_exact, ["anchor " + a.id])
                    found = True
            if found:
                continue
            # anchors are not exhaustive: complete to a batch around them
            others = [i for i in self._open_of(c) if i.id not in {a.id for a in A} and in_batch_window(i, d)]
            for base in ([A] if len(A) > 1 else []) + [[a] for a in A]:
                if len(base) >= C.BATCH_MAX:
                    continue
                blo = sum(self.iv.get(a, d, gw)[0] or 0 for a in base)
                bhi = sum(self.iv.get(a, d, gw)[1] or 0 for a in base)
                if blo - C.BANK_FEE_INR > tot:
                    continue
                items = self._items(others, d, gw)
                # shift: search subsets of `others` for the remainder using full band
                res = []
                for s in subsets(items, tot - blo, 1, 1, C.BATCH_MAX - len(base), 4, self.deadline):
                    group = [a.id for a in base] + list(s)
                    if self._fits(tot, d, gw, [self.book.invoices[g] for g in group]):
                        res.append(group)
                for s in subsets(items, tot - bhi, 1, 1, C.BATCH_MAX - len(base), 4, self.deadline):
                    group = [a.id for a in base] + list(s)
                    if self._fits(tot, d, gw, [self.book.invoices[g] for g in group]) and group not in res:
                        res.append(group)
                for g in res:
                    add([b.id], g, k_fill, ["anchor+batch"])
            # anchor larger than the payment: part of a split
            for a in A:
                lo, _ = self.iv.get(a, d, gw)
                if lo is not None and tot < lo - C.BANK_FEE_INR:
                    self._split(b, a, k_split, add, named_only=not b.split_flag)

    def _split(self, b, inv, kind, add, named_only):
        """Other open lines within SPLIT_DAYS that complete the invoice with b."""
        d = b.date
        partners = []
        for oid in sorted(self.open_lines):
            if oid == b.id:
                continue
            o = self.book.bank_by_id[oid]
            if abs((o.date - d).days) > C.SPLIT_DAYS:
                continue
            if o.customers and inv.cust not in o.customers:
                continue
            if not o.customers and named_only and not o.split_flag:
                continue
            partners.append(o)
        if not partners:
            return
        lo, hi = self.iv.get(inv, d, False)
        if lo is None:
            return
        for o in partners:
            tot = b.amt + o.amt
            if band_ok(tot, lo, hi, 2):
                add([b.id, o.id], [inv.id], kind, ["split with " + o.id])
        if C.SPLIT_MAX_LINES >= 3 and len(partners) <= 30:
            for x in range(len(partners)):
                for y in range(x + 1, len(partners)):
                    o1, o2 = partners[x], partners[y]
                    if abs((o1.date - o2.date).days) > C.SPLIT_DAYS:
                        continue
                    tot = b.amt + o1.amt + o2.amt
                    if band_ok(tot, lo, hi, 3):
                        add([b.id, o1.id, o2.id], [inv.id], kind, ["3-way split"])

    def _nameless_batch(self, b, add):
        """Same-customer subsets for a nameless line; kept only if globally unique."""
        if self.t0 is not None and time.time() - self.t0 > C.NAMELESS_BATCH_CUTOFF_S:
            return
        d, gw, tot = b.date, bool(b.gateway), b.amt
        found = []
        for c in sorted(self.book.inv_by_cust):
            pool = [i for i in self._open_of(c) if in_nameless_batch_window(i, d)]
            if len(pool) < 2:
                continue
            items = self._items(pool, d, gw)
            if sum(sorted((x[2] for x in items), reverse=True)[:C.BATCH_MAX]) + C.PAISE < tot:
                continue
            found.extend(subsets(items, tot, 1, C.BATCH_MIN, C.BATCH_MAX, 2, self.deadline))
            if len(found) > 1:
                return
        for s in found:
            add([b.id], s, "nameless_batch", ["nameless batch"])

    def _adjusted(self, b, hints, add):
        """D7: the gap between invoices and payment is stated in a linked email."""
        if not b.adjust or not hints:
            return
        d = b.date
        by_c = defaultdict(list)
        for h in hints:
            by_c[h.cust].append(h)
        for c, H in sorted(by_c.items()):
            groups = [H] if len(H) > 1 else []
            groups += [[h] for h in H]
            for G in groups:
                mids = []
                for g in G:
                    r = 1.0 if g.cur == "INR" else self.book.rate(g.cur, d)
                    if not r:
                        break
                    mids.append(g.amount * r)
                else:
                    total = sum(mids)
                    gap = total - b.amt
                    if total <= 0 or abs(gap) > C.ADJ_MAX_FRACTION * total:
                        continue
                    if any(explains(r, gap, total) for r in b.adjust):
                        add([b.id], [g.id for g in G], "adjusted", ["gap %.2f explained" % gap])


def explains(r, gap, total):
    """Does remittance r state the gap, as an amount or a percentage (optionally pre-GST)?"""
    def close(stated):
        return -C.ADJ_ABS_TOL <= gap - stated <= C.BANK_FEE_INR + C.ADJ_ABS_TOL

    for v, tol, cur in r.amounts:
        if cur == "INR" and (close(v) or close(-v)):
            return True
    for p in r.percents:
        if p <= 0 or p > 100 * C.ADJ_MAX_FRACTION:
            continue
        for base in [total] + [total / (1 + g) for g in C.GST_RATES]:
            if close(p / 100 * base) or close(-p / 100 * base):
                return True
    if abs(gap) <= 10 and re.search(r"round", r.text, re.I):
        return True
    return False
