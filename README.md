# Kestrel payment matching: solution overview

**Author:** Jai Aakash Gopalakrishnan

A deterministic payment-reconciliation engine that matches bank lines, invoices and customer
remittance emails, with an LLM used only to transcribe scanned payment advices.
The original task brief is in [ASSIGNMENT.md](ASSIGNMENT.md).

`solve(data_dir, prices, llm)` in `solve.py` returns `{"matches": [...], "needs_review": [...]}`.
The engine is deterministic Python (stdlib only). The LLM is used for one job: transcribing
scanned payment advices.

## Results

0 wrong matches on every dataset under every price sheet (21 runs).

| Dataset | Default | Harsh | Lenient |
|---|---|---|---|
| dev (real answers) | 100% | 98.0% | 100% |
| novel (behaviours absent from dev) | 97.4% | 97.6% | 97.5% |
| messy_io (format robustness) | 98.0% | 96.2% | 98.7% |
| mirror_1x (dev-like mix) | 95.9% | 95.3% | 96.6% |
| scale_19x (hidden-sized) | 88.4% | 85.6% | 89.3% |
| adversarial (traps) | 82.5% | 83.1% | 83.0% |
| holdout_unknown (no rule exists; must abstain) | 66.2% | 64.8% | 66.9% |

The scale set (2,255 bank lines, 3,102 invoices, 1,437 emails) runs in about 10 s without
OCR. OCR has a hard 150 s deadline, and the whole pipeline aims to finish by 240 s.

## Pipeline

```
load -> classify bank lines -> parse remittances (emails + advice text) -> link to bank lines
     -> candidate groups -> tiered assignment with elimination -> expected-value decision
     -> validate output
```

It runs in two passes. Pass 2 reuses what pass 1 learned from its confident matches.

| Module | Role |
|---|---|
| `recon/config.py` | Every tolerance, keyword list, regex and confidence value, as data |
| `recon/textutil.py` | Amounts (Indian grouping, lakh/crore), dates, UTRs, names |
| `recon/model.py` | Tolerant CSV loading (BOM, CRLF, comma amounts, blank dates), indexes, FX lookup |
| `recon/bank.py` | Reversal pairing, non-customer lines, gateways, invoice/PO references, name matching |
| `recon/remit.py` | Email/advice parsing; linking to bank lines by UTR or amount+customer+date |
| `recon/advice.py` | LLM transcription of scanned advices (daemon threads, deadline, fallback model) |
| `recon/candidates.py` | Interval amount rule; single, batch, split and adjusted candidates |
| `recon/assign.py` | Tiered elimination, expected-value decision from `prices`, output validator |
| `recon/pipeline.py` | Orchestration, two-pass learning, per-stage error isolation |

## Key design choices

1. **The LLM only transcribes.** Each advice image is copied out word for word by
   `anthropic/claude-haiku-5.5` (about $0.00016 per image). If the copy has no amount,
   reference, PO or UTR, it is retried once with `z-ai/glm-5.3-flash`. The text is appended
   to its email and goes through the same parser. The model was chosen by a 3-model test on the
   dev images (`tools/bakeoff_solve.py`).
2. **One amount rule.** For a payment on date d, each invoice has an INR interval:
   - INR invoices: exactly their amount.
   - FX invoices: the rate on d±1, minus up to 0.5% spread.
   - Gateway payments: up to 2.5% lower.

   A group fits when `sum(lo) - 50*lines <= total <= sum(hi)`. Singles, batches,
   mixed-currency batches, gateway payouts and splits all use this one check. Any other gap
   (discount, TDS on the pre-GST value, credit note, interest, round-off) is accepted only
   if a linked email states it.
3. **Evidence tiers with elimination.** The tiers, strongest first:
   1. Bank-description invoice or PO reference.
   2. UTR- or amount-linked email.
   3. Customer name + amount.
   4. Amount only.

   A group is accepted only when no other candidate competes for its lines or invoices.
   Assigned items are removed and candidates regenerated, which resolves retainers that
   repeat the same amount.
4. **Decisions by expected value.** Each evidence kind has a probability (`TIER_P`)
   measured by `tools/calibrate.py`. `assign.Prices` picks match, review or skip for the
   given price sheet, so the same engine adapts to harsh and lenient scoring.
5. **Learning per dataset.** Pass 1 learns three things:
   - sender address → customer, from signed emails (never from the domain);
   - new aliases, from reference-matched lines;
   - unreliable senders, whose quoted invoice numbers disagree with confident matches.
6. **Safety first.**
   - Ambiguous reversals exclude every candidate line.
   - Emails about bounced payments are absorbed by the bounced line.
   - Non-customer lines (personal transfers, refunds, interest) are excluded unless they name a
     customer.
   - The output is validated, deterministic and sorted.
   - Each stage is wrapped so a failure keeps the results so far.

## Extending it

- A new gateway, non-customer keyword, reference format or tolerance is a line in
  `recon/config.py`.
- A new adjustment type usually needs only its keyword in `ADJUST_RE`. The gap rule in
  `candidates.explains` is generic.

## Tools (development only)

| Command | Purpose |
|---|---|
| `python tools/gen_synth.py` | Six seeded synthetic datasets with answers under `data/_synth/` (mirror, 19× scale, novel behaviours, adversarial traps, no-rule holdout, messy I/O) |
| `python tools/eval.py [--tags --misses]` | Every dataset × 3 price sheets through the official `run.py`. Synthetic advices are read from `.truth.txt` with `RECON_OFFLINE_ADVICE=1`, so this costs nothing |
| `python tools/calibrate.py [--operating]` | Per-evidence-kind precision, used to set `TIER_P` |
| `python run.py --solve tools/bakeoff_solve.py` | The OCR model comparison, via the passed `llm` |

Engine code never imports `llm` or creates `LLM(...)`. All model calls go through the `llm`
object passed to `solve()`. Total LLM spend during development: about $0.012.


## License
The solution code (`solve.py`, `recon/`, `tools/`) and its documentation are
Copyright (c) 2026 Jai Aakash Gopalakrishnan, released under the MIT License (see [LICENSE](LICENSE)).
The assignment brief, harness (`run.py`, `llm.py`, `pack.py`) and the provided `data/` came with
the assignment kit and are not covered by this license.
