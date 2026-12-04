"""Measure how often each evidence kind is exactly right, to set config.TIER_P.

    python tools/calibrate.py [dataset ...]            # every unique candidate accepted
    python tools/calibrate.py --operating [dataset ...] # at the default price sheet

Runs the engine with a price sheet under which every unique candidate is accepted, then
compares each accepted group with the answers, per candidate kind. Synthetic advices are
read offline (no LLM).
"""

import json
import os
import sys
from collections import defaultdict

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, HERE)
os.environ["RECON_OFFLINE_ADVICE"] = "1"

from recon import assign, pipeline  # noqa: E402

ACCEPT_ALL = {"correct_match": 500, "wrong_match": -1, "review": -1000, "review_was_right_bonus": 0}


def main():
    synth = os.path.join(HERE, "data", "_synth")
    operating = "--operating" in sys.argv
    names = [a for a in sys.argv[1:] if not a.startswith("--")] or sorted(os.listdir(synth))
    prices = {} if operating else ACCEPT_ALL
    stats = defaultdict(lambda: [0, 0])
    captured = []
    orig = assign.Assigner.run

    def run(self):
        out = orig(self)
        captured.append(self)
        return out

    assign.Assigner.run = run
    try:
        for n in names:
            root = os.path.join(synth, n)
            truth = {(tuple(g["bank_ids"]), tuple(g["invoice_ids"]))
                     for g in json.load(open(os.path.join(root, "answers.json")))["groups"]}
            captured.clear()
            pipeline.solve(root, prices, None)
            final = captured[-1]
            for c in final.accepted:
                s = stats[c.kind]
                s[1] += 1
                s[0] += (c.lines, c.invs) in truth
    finally:
        assign.Assigner.run = orig
    print("%-20s %6s %6s %8s" % ("kind", "right", "total", "precision"))
    for k, (ok, tot) in sorted(stats.items(), key=lambda x: -x[1][1]):
        # Laplace-smoothed so a small sample never claims certainty
        print("%-20s %6d %6d %8.3f   smoothed %.3f" % (k, ok, tot, ok / tot, (ok + 1) / (tot + 2)))


if __name__ == "__main__":
    main()
