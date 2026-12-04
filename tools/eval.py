"""Run every dataset under every price sheet through the official scorer (run.py).

    python tools/eval.py                    # all synthetic sets + dev, 3 price sheets
    python tools/eval.py novel adversarial  # a subset
    python tools/eval.py --tags --misses    # per-tag recall and the wrong/missed groups

Synthetic advices are read from their .truth.txt (RECON_OFFLINE_ADVICE=1), so this costs
nothing; real OCR accuracy is measured by tools/bakeoff_solve.py. Dev runs with the
normal cached OCR path.
"""

import json
import os
import re
import subprocess
import sys
import tempfile

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SYNTH = os.path.join(HERE, "data", "_synth")
SHEETS = {
    "default": {"wrong_match": -2000, "review": -100, "llm_inr_multiplier": 100},
    "harsh": {"wrong_match": -5000, "review": -300, "llm_inr_multiplier": 300},
    "lenient": {"wrong_match": -1000, "review": -50, "llm_inr_multiplier": 30},
}


def run(data, answers, sheet, misses=False, offline=True):
    with tempfile.NamedTemporaryFile("w", suffix=".json", delete=False) as f:
        json.dump(SHEETS[sheet], f)
        pfile = f.name
    env = dict(os.environ)
    if offline:
        env["RECON_OFFLINE_ADVICE"] = "1"
    cmd = [sys.executable, os.path.join(HERE, "run.py"), "--data", data, "--answers", answers, "--prices", pfile]
    if misses:
        cmd.append("--misses")
    out = subprocess.run(cmd, capture_output=True, text=True, env=env, cwd=HERE).stdout
    os.unlink(pfile)
    js = json.loads(out[:out.index("\n}") + 2])
    tags = {}
    for m in re.finditer(r"^\s+(\S+)\s+(\d+) /\s+(\d+)\s+\((\d+)\)", out, re.M):
        tags[m.group(1)] = (int(m.group(2)), int(m.group(3)), int(m.group(4)))
    miss = [l.strip() for l in out.split("misses:")[-1].splitlines() if l.strip()] if misses else []
    return js, tags, miss


def main():
    args = [a for a in sys.argv[1:] if not a.startswith("--")]
    show_tags, show_miss = "--tags" in sys.argv, "--misses" in sys.argv
    names = args or ["dev"] + sorted(d for d in os.listdir(SYNTH) if os.path.isdir(os.path.join(SYNTH, d)))
    print("%-16s %-8s %7s %5s %5s %5s %5s %7s" % ("dataset", "prices", "score%", "ok", "wrong", "revOK", "revX", "time_s"))
    for n in names:
        if n == "dev":
            data, ans, off = os.path.join(HERE, "data"), os.path.join(HERE, "answers_dev.json"), False
        else:
            data, ans, off = os.path.join(SYNTH, n), os.path.join(SYNTH, n, "answers.json"), True
        for sheet in SHEETS:
            js, tags, miss = run(data, ans, sheet, misses=show_miss and sheet == "default", offline=off)
            flag = "  <-- WRONG" if js["wrong"] or js["invalid"] else ""
            print("%-16s %-8s %7.1f %5d %5d %5d %5d %7.1f%s%s" % (
                n, sheet, js["score_pct"], js["correct"], js["wrong"] + js["invalid"], js["review_right"],
                js["review_wrong"], js["elapsed_s"], flag, ("  ERROR " + js["error"]) if js.get("error") else ""))
            if show_tags and sheet == "default":
                print("    tags: " + "  ".join("%s %d/%d(%d)" % (t, c, k, r) for t, (c, k, r) in sorted(tags.items())))
            for m in miss:
                if m.startswith("WRONG") or show_miss:
                    print("    " + m)


if __name__ == "__main__":
    main()
