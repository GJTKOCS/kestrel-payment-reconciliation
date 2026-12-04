"""Kestrel payment matching: entry point.
Author: Jai Aakash Gopalakrishnan (MIT License)

solve(data_dir, prices, llm) -> {"matches": [...], "needs_review": [...]}

The engine is deterministic (recon/); the LLM is used only to transcribe scanned payment
advices, whose text then goes through the same parser as the emails.
"""

import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from recon import pipeline  # noqa: E402

try:
    from recon.advice import transcribe_advices  # noqa: E402
except Exception:  # advice stage is optional; the engine runs without it
    transcribe_advices = None


def solve(data_dir, prices, llm):
    try:
        return pipeline.solve(data_dir, prices, llm, advice_fn=transcribe_advices)
    except Exception:
        return {"matches": [], "needs_review": []}
