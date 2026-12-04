"""One-off OCR bake-off, run through the official scorer so every call uses the passed `llm`:

    BAKEOFF_OUT=/path/out.json python run.py --solve tools/bakeoff_solve.py

Transcribes every advice image in the dataset with each allowed model (same prompt as
recon/advice.py, so the dev cache is shared) and writes the texts and per-model cost.
Returns no groups.
"""

import json
import os
import sys
import threading

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from recon import config as C  # noqa: E402

MODELS = ["anthropic/claude-haiku-5.5", "openai/gpt-6-luna", "z-ai/glm-5.3-flash"]


def solve(data_dir, prices, llm):
    folder = os.path.join(data_dir, "remittances")
    images = sorted(f for f in os.listdir(folder) if f.lower().endswith((".jpg", ".jpeg", ".png")))
    out = {m: {} for m in MODELS}
    cost = {m: 0.0 for m in MODELS}
    lock = threading.Lock()

    def work(model):
        for img in images:
            before = llm.spent_usd
            try:
                txt = llm.complete(C.OCR_PROMPT, model=model, max_tokens=C.OCR_MAX_TOKENS,
                                   images=[os.path.join(folder, img)])
            except Exception as e:  # noqa: BLE001 - record and continue
                txt = "ERROR " + repr(e)
            with lock:
                out[model][img] = txt
                cost[model] += llm.spent_usd - before  # approximate under concurrency

    threads = [threading.Thread(target=work, args=(m,), daemon=True) for m in MODELS]
    for t in threads:
        t.start()
    for t in threads:
        t.join(240)
    path = os.environ.get("BAKEOFF_OUT")
    if path:
        with open(path, "w") as f:
            json.dump({"texts": out, "cost": cost, "images": images}, f, indent=1)
    return {"matches": [], "needs_review": []}
