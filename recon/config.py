"""Every business rule and tolerance of the engine, as data.

A finance team extends these tables (a new gateway, a new non-customer keyword, a new
reference format) without touching the matching code.
"""

import re

# ----------------------------------------------------------------------------- amounts
BANK_FEE_INR = 50.0            # a transfer may arrive up to this much short, per bank line
GATEWAY_FEE_PCT = 2.5          # gateway settlements arrive up to this % short
FX_SPREAD_PCT = 0.5            # bank keeps up to this spread on FX conversion
FX_OVER_PCT = 0.1              # tolerance above the mid rate
FX_DAY_OFFSETS = (-1, 0, 1)    # rate date may be payment date +/- 1 day
FX_NEAREST_DAYS = 3            # missing rate: use the nearest date within this many days
PAISE = 0.01

# Adjustments explained in an email (D7): gap = invoice total - paid
ADJ_ABS_TOL = 1.0              # stated amount must match the gap within this
GST_RATES = (0.05, 0.12, 0.18, 0.28)   # TDS is charged on the pre-GST value
ADJ_MAX_FRACTION = 0.35        # never "explain" a gap larger than this share of the total

# ----------------------------------------------------------------------------- dates
WINDOW_BEFORE_DUE = 3          # usual window: due - 3 .. due + 15
WINDOW_AFTER_DUE = 15
REF_WINDOW_BEFORE_INVOICE = 7  # a referenced payment may not precede the invoice by more
REF_WINDOW_AFTER_DUE = 120     # nor follow its due date by more than this
BATCH_DUE_BEFORE = 60          # batch members: due date in [d - 60, d + 20], invoice_date <= d
BATCH_DUE_AFTER = 20
BATCH_MIN, BATCH_MAX = 2, 4
NAMELESS_BATCH_AFTER_DUE = 30  # a nameless batch needs every member due within d - 30 .. d + 3
SPLIT_DAYS = 30                # parts of a split payment fall within this many days
SPLIT_MAX_LINES = 3
REVERSAL_MAX_DAYS = 20         # a reversal follows the original within this many days
REVERSAL_TAIL_DIGITS = 6
LINK_PAYDATE_BEFORE, LINK_PAYDATE_AFTER = 3, 5     # bank date vs stated pay date
LINK_EMAIL_BEFORE, LINK_EMAIL_AFTER = 10, 3        # bank date vs email date (no pay date)

# ----------------------------------------------------------------------------- bank text
GATEWAYS = {
    "PAYU": ("PAYU",),
    "RAZORPAY": ("RZP", "RAZORPAY"),
    "CCAVENUE": ("CCAVENUE", "CCAV"),
    "CASHFREE": ("CASHFREE", "CFPG"),
    "PAYTM": ("PAYTM",),
    "STRIPE": ("STRIPE",),
    "BILLDESK": ("BILLDESK",),
    "PHONEPE": ("PHONEPE", "PHONEPEPG"),
}

# Lines that are not customer payments, unless the description also names a customer.
NON_CUSTOMER_PATTERNS = [
    r"\bINSURANCE\b", r"\bCLAIM\b", r"\bGST REFUND\b", r"\bTAX REFUND\b", r"\bIT REFUND\b",
    r"\bREFUND\b", r"\bDEPOSIT RETURN\b", r"\bINT(?:EREST)? CREDIT\b", r"\bINT CR\b",
    r"\bINTEREST\b", r"\bPERSONAL\b", r"\bTRF FROM\b", r"\bSALARY\b", r"\bCASHBACK\b",
    r"\bDIVIDEND\b", r"\bREVERSAL OF CHARGES\b", r"\bSELF\b", r"\bOWN A/?C\b", r"\bLOAN\b",
    r"\bFD\b", r"\bMATURITY\b", r"\bSWEEP\b",
]

# Words carrying no counterparty information (used for alias learning).
CHANNEL_WORDS = {
    "NEFT", "RTGS", "IMPS", "UPI", "CR", "DR", "INWARD", "BY", "CLG", "PMT", "TRF", "FROM",
    "INV", "BILL", "REF", "KS", "PO", "SETL", "SETTLEMENT", "PAYMENT", "TO", "ACH", "NACH",
    "CHQ", "CHEQUE", "SWIFT", "INWARDREMIT", "REMIT", "CREDIT", "TXN", "AC", "A",
} | {g for gs in GATEWAYS.values() for g in gs}

# Bank-description invoice references: a keyword followed by one or more numbers.
BANK_REF_RES = [
    re.compile(r"\b(?:INVOICE|INVS|INV|BILLS|BILL|REF)(?:\s*NO\.?)?[\s:#.\-/]*((?:\d{2,6}(?:[\s,&/+\-]+|$))+)"),
    re.compile(r"\b[A-Z]{1,4}/\d\d-\d\d/(\d{2,6})\b"),
    re.compile(r"\b[A-Z]{2,4}-(\d{3,6})\b"),
]
PO_MIN_COMPACT = 7             # compact alphanumeric PO must be at least this long
PO_MIN_DIGITS = 6              # digit-only PO match needs at least this many digits
PO_TAIL_DIGITS = 8             # a digit-only PO may be quoted by its last 8 digits

# ----------------------------------------------------------------------------- email text
EMAIL_REF_RES = [
    re.compile(r"\b[A-Z]{1,4}/\d\d-\d\d/(\d{2,6})\b", re.I),
    re.compile(r"\b[A-Z]{2,4}-(\d{3,6})\b", re.I),
    re.compile(r"#\s?(\d{2,6})\b"),
    re.compile(r"\b(?:inv(?:oice)?s?|bills?)\.?\s*(?:no\.?|number|num|#)?\s*:?\s*(\d{3,6})\b", re.I),
    re.compile(r"\b(?:inv(?:oice)?s?|bills?)\s+(?:nos?\.?\s*)?((?:\d{3,6}\s*(?:,|and|&)\s*)+\d{3,6})\b", re.I),
]
PROMISE_RE = re.compile(
    r"will be (?:released|paid|processed|transferred|made|cleared)|in the coming days|"
    r"has been approved|have been approved|approved and|shall be (?:paid|released)|"
    r"payment is scheduled|is scheduled for|will pay|will transfer|next week",
    re.I)
SPLIT_FIRST_RE = re.compile(
    r"part\s*1\s*of\s*\d|balance (?:to follow|will follow|shortly)|first (?:part|instal?ment|tranche)|"
    r"partial payment|part payment|\b1st instal?ment", re.I)
SPLIT_LAST_RE = re.compile(
    r"final (?:part|instal?ment|tranche|payment)|fully settled|balance payment|remaining balance|"
    r"part\s*(\d)\s*of\s*\1", re.I)
SPLIT_N_RE = re.compile(r"part\s*(\d)\s*of\s*(\d)", re.I)
ADJUST_RE = re.compile(
    r"discount|\btds\b|tax deducted|withholding|deduct|\bless\b|short[- ]?paid|shortfall|credit note|"
    r"\bcn\b|interest|round(?:ed|ing)?[- ]?off|rounded|overpa|excess|damaged|dispute|net of|adjust",
    re.I)
DUPLICATE_RE = re.compile(r"paid twice|duplicate payment|paid (?:it )?again by mistake|double payment",
                          re.I)
NON_PAYMENT_RE = re.compile(
    r"delivery challan|statement of account|billing address|wrong rate|rate (?:applied|complaint)|"
    r"early-payment discount mil|kya aap|could you kindly confirm if|is available on future", re.I)

MONTH_NAMES = ["january", "february", "march", "april", "may", "june", "july", "august",
               "september", "october", "november", "december"]

# ----------------------------------------------------------------------------- confidence
# Probability that a group of each evidence kind is exactly right. Set from tools/calibrate.py
# (dev + 6 synthetic sets, 2026-12-03): precision at the operating point, lowered to roughly the
# rule-of-three bound 1 - 3/n, and never above the precision measured when every unique
# candidate is accepted. The EV rule in assign.Prices turns these into match / review / skip
# for whatever price sheet is given (worst-case match threshold ~0.952).
TIER_P = {
    "ref": 0.995,            # bank reference / PO + amount fits          721/721 op, 726/726 all
    "ref_batch_fill": 0.96,  # reference anchor completed to a batch        79/79 op,   94/94 all
    "utr_remit": 0.985,      # email linked by UTR, its invoices fit       165/165 op, 180/182 all
    "remit": 0.97,           # email linked by amount+customer+date        294/294 op, 320/320 all
    "adjusted": 0.96,        # email states the gap (discount, TDS, ...)    30/30 op,   31/31 all
    "named": 0.97,           # customer named + amount fits + unique       490/490 op, 533/539 all
    "named_batch": 0.93,     # customer named, unique subset fits           2/2 op (small sample)
    "nameless": 0.93,        # amount only, unique after elimination        45/45 op + dev 14/14
    "nameless_fx": 0.90,     # FX amount only (wider interval)              31/32 all
    "nameless_batch": 0.90,  # same-customer subset, globally unique        16/16 all, 3/3 op
    "split_ref": 0.96,       # reference anchor + partner line(s)           33/33 op
    "split_balance": 0.92,   # email-identified part + balance line         14/14 op
    "remit_weak": 0.70,      # email fits several same-amount lines         36/40 all
    "named_contradicted": 0.4,  # named + amount fits, quoted reference points elsewhere
}
AMBIGUOUS_P_FACTOR = 0.5     # best of k alternatives (review only) gets p * factor / (k-1)

# ----------------------------------------------------------------------------- runtime
TIME_BUDGET_S = 240.0        # whole pipeline aims to finish by this
OCR_DEADLINE_S = 150.0       # scanned advices must be transcribed by this
OCR_WORKERS = 12
NAMELESS_BATCH_CUTOFF_S = 180.0   # skip global nameless batch search after this

# ----------------------------------------------------------------------------- scanned advices
# Keep the prompt constant: identical requests are answered from the run cache.
OCR_PROMPT = ("Transcribe all text in this payment advice image exactly as written, line by line. "
              "Do not summarise, interpret or add anything. Keep numbers, punctuation and Indian "
              "digit grouping exactly.")
OCR_MODEL = "anthropic/claude-haiku-5.5"   # chosen by the bake-off (tools/bakeoff_solve.py)
OCR_MAX_TOKENS = 400
OFFLINE_ADVICE_ENV = "RECON_OFFLINE_ADVICE"  # =1: read <image>.truth.txt instead of calling the LLM
OCR_FALLBACK_MODEL = "z-ai/glm-5.3-flash"  # retried once when a transcription has no usable fact
