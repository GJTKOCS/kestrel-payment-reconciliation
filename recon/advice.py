"""Scanned payment advices -> verbatim text, appended to the email and parsed like it (D1).

The LLM only transcribes; it never interprets. Calls run on daemon threads (a hung call
cannot block interpreter exit) and stop at a hard deadline. Any failure, including the
budget cap, means "no advice text", never a crash.

Offline hook for synthetic data: with RECON_OFFLINE_ADVICE=1, <image>.truth.txt is read
instead of calling the model. Inert unless that variable is set.
"""

import os
import queue
import re
import threading
import time

from . import config as C
from .textutil import find_utrs, parse_money_mentions

_FACT_RE = re.compile(r"\b(?:KS|INV|BILL|PO)\b|#\s?\d{2,}|/\d\d-\d\d/|\d{6,}", re.I)


def _useful(text):
    """A transcription is usable if it carries at least one amount, reference, PO or UTR."""
    return bool(text) and bool(parse_money_mentions(text) or find_utrs(text) or _FACT_RE.search(text))


def _offline(path):
    p = path + ".truth.txt"
    if os.path.exists(p):
        with open(p, encoding="utf-8", errors="replace") as f:
            return f.read()
    return ""


def _transcribe(llm, path):
    txt = ""
    for model in (C.OCR_MODEL, C.OCR_FALLBACK_MODEL):
        try:
            txt = llm.complete(C.OCR_PROMPT, model=model, max_tokens=C.OCR_MAX_TOKENS, images=[path]) or ""
        except Exception:  # BudgetExceeded, network, bad image: no text
            txt = ""
        if _useful(txt):
            return txt
    return txt


def _priority(r):
    # advices behind emails that say nothing themselves carry the most information
    body_facts = bool(parse_money_mentions(r.body) or find_utrs(r.body))
    return (body_facts, r.id)


def transcribe_advices(book, remits, llm, prices, t0):
    jobs = [(r, p) for r in sorted(remits, key=_priority) for p in r.attachments]
    if not jobs:
        return
    if os.environ.get(C.OFFLINE_ADVICE_ENV) == "1":
        for r, p in jobs:
            r.advice_text += _offline(p)
        return
    if llm is None:
        return
    q = queue.Queue()
    for j in jobs:
        q.put(j)
    results = {}
    lock = threading.Lock()
    deadline = t0 + C.OCR_DEADLINE_S

    def worker():
        while time.time() < deadline:
            try:
                r, p = q.get_nowait()
            except queue.Empty:
                return
            txt = _transcribe(llm, p)
            with lock:
                results[(r.id, p)] = txt

    threads = [threading.Thread(target=worker, daemon=True) for _ in range(min(C.OCR_WORKERS, len(jobs)))]
    for t in threads:
        t.start()
    for t in threads:
        t.join(max(0.0, deadline - time.time()))
    with lock:
        done = dict(results)
    for r, p in jobs:
        txt = done.get((r.id, p))
        if txt:
            r.advice_text += "\n" + txt
