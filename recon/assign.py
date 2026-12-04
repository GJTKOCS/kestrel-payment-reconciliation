"""Tiered global assignment with elimination (D5) and the expected-value decision (D8)."""

import time
from collections import defaultdict

from . import config as C
from .candidates import TIER, Generator


class Prices:
    def __init__(self, prices):
        p = prices or {}
        self.correct = float(p.get("correct_match", 500))
        self.wrong = float(p.get("wrong_match", -2000))
        self.review = float(p.get("review", -100))
        self.bonus = float(p.get("review_was_right_bonus", 300))
        self.mult = float(p.get("llm_inr_multiplier", 100))

    def ev_match(self, p):
        return p * self.correct + (1 - p) * self.wrong

    def ev_review(self, p):
        return self.review + p * self.bonus

    def decide(self, p):
        m, r = self.ev_match(p), self.ev_review(p)
        if m > 0 and m >= r:
            return "match"
        if r > 0:
            return "review"
        return None

    @property
    def match_threshold(self):
        # smallest p for which a match beats both review and leaving it out
        lo, hi = 0.0, 1.0
        for _ in range(40):
            mid = (lo + hi) / 2
            if self.decide(mid) == "match":
                hi = mid
            else:
                lo = mid
        return hi


class Assigner:
    def __init__(self, book, iv, prices, deadline=None, t0=None):
        self.book = book
        self.prices = prices
        self.gen = Generator(book, iv, deadline=deadline, t0=t0)
        self.deadline = deadline
        self.accepted = []          # Cand objects accepted as matches
        self.review = []
        self._cache = {}

    def _cands(self, lid):
        c = self._cache.get(lid)
        if c is None:
            b = self.book.bank_by_id[lid]
            c = [x for x in self.gen.for_line(b) if all(l in self.gen.open_lines for l in x.lines)
                 and all(i in self.gen.open_inv for i in x.invs)]
            self._cache[lid] = c
        return c

    def _invalidate(self, lines, invs):
        lines, invs = set(lines), set(invs)
        for lid in list(self._cache):
            cs = self._cache[lid]
            if lid in lines or any(set(c.invs) & invs or set(c.lines) & lines for c in cs):
                del self._cache[lid]
        # an invoice leaving can make a nameless line's batch search unique again
        for lid in list(self._cache):
            b = self.book.bank_by_id[lid]
            if not b.customers and not self._cache[lid]:
                del self._cache[lid]

    def all_cands(self):
        out = {}
        for lid in sorted(self.gen.open_lines):
            for c in self._cands(lid):
                out.setdefault(c.key, c)
        return [out[k] for k in sorted(out)]

    def run(self):
        thr = self.prices.match_threshold
        tier = 1
        rounds = 0
        while tier <= 5:
            rounds += 1
            if self.deadline and time.time() > self.deadline:
                break
            cands = [c for c in self.all_cands() if TIER[c.kind] <= tier]
            by_line, by_inv = defaultdict(set), defaultdict(set)
            for c in cands:
                for l in c.lines:
                    by_line[l].add(c.key)
                for i in c.invs:
                    by_inv[i].add(c.key)
            acc = []
            for c in cands:
                if c.p < thr:
                    continue
                if all(len(by_line[l]) == 1 for l in c.lines) and all(len(by_inv[i]) == 1 for i in c.invs):
                    acc.append(c)
            if not acc:
                acc = self._forced(cands, by_line, by_inv, thr)
            if not acc:
                tier += 1
                continue
            for c in acc:
                self.accepted.append(c)
                self.gen.close(c.lines, c.invs)
            self._invalidate([l for c in acc for l in c.lines], [i for c in acc for i in c.invs])
            tier = 1
        self._review_pass()
        return self.accepted, self.review

    def _forced(self, cands, by_line, by_inv, thr):
        """Elimination step: a line whose only option is c takes it, provided every other line
        claiming c's invoices has another option of its own (so none of them is also forced).
        Accepts at most one group per round, so the rivals' options are regenerated after it."""
        index = {c.key: c for c in cands}
        for c in cands:
            if c.p < thr or len(c.lines) != 1 or len(by_line[c.lines[0]]) != 1:
                continue
            ok = True
            for i in c.invs:
                for key in by_inv[i] - {c.key}:
                    rival = index[key]
                    if any(len(by_line[l]) < 2 for l in rival.lines):
                        ok = False
                        break
                if not ok:
                    break
            if ok:
                return [c]
        return []

    def _review_pass(self):
        """Best guess for what is left, sent to review only when its EV is positive."""
        cands = self.all_cands()
        by_line = defaultdict(list)
        by_inv = defaultdict(set)
        for c in cands:
            for l in c.lines:
                by_line[l].append(c)
            for i in c.invs:
                by_inv[i].add(c.key)
        picks = []
        for lid, cs in sorted(by_line.items()):
            best_t = min(TIER[c.kind] for c in cs)
            top = [c for c in cs if TIER[c.kind] == best_t]
            b = self.book.bank_by_id[lid]
            top.sort(key=lambda c: (self._date_gap(b, c), c.key))
            c = top[0]
            k = len(top)
            rivals = max(len(by_inv[i]) for i in c.invs)
            p = c.p if k == 1 else c.p * C.AMBIGUOUS_P_FACTOR / (k - 1)
            if rivals > 1:
                p = min(p, c.p * C.AMBIGUOUS_P_FACTOR / (rivals - 1))
            picks.append((p, c))
        picks.sort(key=lambda x: (-x[0], x[1].key))
        used_l, used_i = set(), set()
        for p, c in picks:
            if set(c.lines) & used_l or set(c.invs) & used_i:
                continue
            dec = self.prices.decide(p)
            if dec is None:
                continue
            c.p = p
            used_l.update(c.lines)
            used_i.update(c.invs)
            if dec == "match":
                self.accepted.append(c)
            else:
                self.review.append(c)

    def _date_gap(self, b, c):
        gaps = [abs((b.date - self.book.invoices[i].due).days) for i in c.invs]
        return sum(gaps) / max(1, len(gaps))


def validate(book, matches, review):
    """Final guard: ids exist, no duplicates, no excluded lines, no empty groups."""
    seen_b, seen_i = set(), set()
    out = {"matches": [], "needs_review": []}
    for kind, groups in (("matches", matches), ("needs_review", review)):
        for g in groups:
            b = sorted(set(map(str, g["bank_ids"])))
            i = sorted(set(map(str, g["invoice_ids"])))
            if not b or not i:
                continue
            if any(x not in book.bank_by_id or book.bank_by_id[x].kind != "pay" for x in b):
                continue
            if any(x not in book.invoices for x in i):
                continue
            if seen_b & set(b) or seen_i & set(i):
                continue
            seen_b.update(b)
            seen_i.update(i)
            out[kind].append({"bank_ids": b, "invoice_ids": i})
    for k in out:
        out[k].sort(key=lambda g: (g["bank_ids"], g["invoice_ids"]))
    return out
