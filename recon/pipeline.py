"""load -> classify bank lines -> parse remittances -> link -> candidates -> assign -> validate.

Run twice: pass 1 learns aliases, sender identities and sender reliability from its own
confident matches (D9); pass 2 uses them. Every stage is guarded, so a failure falls
back to the results so far instead of crashing.
"""

import re
import sys
import time
import traceback
from collections import defaultdict

from . import config as C
from . import remit as R
from .assign import Assigner, Prices, validate
from .bank import NameMatcher, analyse
from .candidates import Intervals
from .model import Book
from .textutil import norm_name

DEBUG = False


def _log(*a):
    if DEBUG:
        print(*a, file=sys.stderr)


class Knowledge:
    def __init__(self):
        self.aliases = defaultdict(list)   # customer id -> learned alias strings
        self.sender_map = {}               # email address -> customer id
        self.unreliable = set()            # senders whose quoted invoice numbers disagree


def learn_senders(remits):
    """Address -> customer from signed emails; an address that signs as two customers is dropped."""
    seen = defaultdict(set)
    for r in remits:
        if r.signed and r.sender:
            seen[r.sender] |= r.customers
    return {s: next(iter(c)) for s, c in sorted(seen.items()) if len(c) == 1}


def learn_from_matches(book, remits, accepted, know):
    inv_of_line = {}
    for c in accepted:
        for l in c.lines:
            inv_of_line[l] = c
    # aliases: leftover counterparty text of reference-anchored lines with no name match
    votes = defaultdict(set)
    for c in accepted:
        if c.kind not in ("ref", "utr_remit") or len(c.lines) != 1:
            continue
        b = book.bank_by_id[c.lines[0]]
        if b.names or b.gateway:
            continue
        custs = {book.invoices[i].cust for i in c.invs}
        if len(custs) != 1:
            continue
        toks = [t for t in norm_name(b.desc).split()
                if t not in C.CHANNEL_WORDS and t.isalpha() and len(t) >= 4]
        if toks:
            votes[" ".join(toks)] |= custs
    for alias, custs in sorted(votes.items()):
        if len(custs) == 1:
            know.aliases[next(iter(custs))].append(alias)
    # sender reliability: do quoted invoice numbers agree with confident matches?
    agree, total = defaultdict(int), defaultdict(int)
    for r in remits:
        if not r.refs or not r.linked:
            continue
        for b in r.linked:
            c = inv_of_line.get(b.id)
            if c is None or c.kind in ("remit", "utr_remit", "adjusted", "split_balance"):
                continue
            seqs = {book.invoices[i].seq for i in c.invs}
            total[r.sender] += 1
            if set(r.refs) & seqs:
                agree[r.sender] += 1
    know.unreliable = {s for s in total if total[s] >= 2 and agree[s] / total[s] < 0.5}


def run_pass(book, remits, know, prices, iv, t0, deadline):
    matcher = NameMatcher(book.customer_keys(know.aliases))
    for b in book.bank:
        b.kind, b.names, b.refs, b.ref_invs, b.po_invs, b.reasons = "pay", set(), [], set(), set(), []
    analyse(book, matcher)
    index = R.PhraseIndex(book.customer_phrases())
    for r in remits:
        try:
            R.parse(r, book, index, know.sender_map, know.unreliable)
        except Exception:
            _log(traceback.format_exc())
    R.link(book, remits)
    R.apply_links(book, remits)
    a = Assigner(book, iv, prices, deadline=deadline, t0=t0)
    try:
        a.run()
    except Exception:
        _log(traceback.format_exc())
    return a.accepted, a.review


def solve(data_dir, prices, llm=None, advice_fn=None):
    t0 = time.time()
    deadline = t0 + C.TIME_BUDGET_S
    P = Prices(prices)
    book = Book(data_dir)
    remits = R.load_emails(data_dir)
    if advice_fn is not None:
        try:
            advice_fn(book, remits, llm, P, t0)
        except Exception:
            _log(traceback.format_exc())
    iv = Intervals(book)
    know = Knowledge()
    index = R.PhraseIndex(book.customer_phrases())
    for r in remits:
        try:
            R.parse(r, book, index)
        except Exception:
            _log(traceback.format_exc())
    know.sender_map = learn_senders(remits)

    accepted, review = [], []
    t1 = time.time()
    try:
        accepted, review = run_pass(book, remits, know, P, iv, t0, deadline)
        _log("pass1", len(accepted), len(review), round(time.time() - t0, 1))
    except Exception:
        _log(traceback.format_exc())
    pass_s = time.time() - t1
    # pass 2 only if it comfortably fits in what is left of the budget
    if time.time() + 2 * pass_s + 5 < deadline:
        try:
            learn_from_matches(book, remits, accepted, know)
            _log("learned", dict(know.aliases), sorted(know.unreliable))
            acc2, rev2 = run_pass(book, remits, know, P, iv, t0, deadline)
            accepted, review = acc2, rev2
        except Exception:
            _log(traceback.format_exc())
    if DEBUG:
        for c in accepted + review:
            _log(c.kind, round(c.p, 3), c.lines, c.invs, c.reasons)
    out = validate(book,
                   [{"bank_ids": c.lines, "invoice_ids": c.invs} for c in accepted],
                   [{"bank_ids": c.lines, "invoice_ids": c.invs} for c in review])
    _log("elapsed", round(time.time() - t0, 2))
    return out
