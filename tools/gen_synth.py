"""Synthetic hidden-style datasets with answers, written from the README spec and ordinary
accounts-receivable practice (not from the engine's code).

    python tools/gen_synth.py            # writes every dataset under data/_synth/<name>/
    python tools/gen_synth.py novel      # just one

Each dataset has exactly the dev schema (CSV columns, remittances/msg_XXXX.txt with an
`Attachment:` header, advice images) plus answers.json whose groups carry tags, so
`python run.py --data data/_synth/<name> --answers data/_synth/<name>/answers.json` works.
Next to every advice image, <image>.truth.txt holds its exact text (used by the engine only
when RECON_OFFLINE_ADVICE=1). Pillow is needed here only, never by the engine.
"""

import csv
import json
import os
import random
import sys
from datetime import date, timedelta

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
OUT = os.path.join(HERE, "data", "_synth")

PREFIX = ["Aditya", "Bharat", "Cedar", "Delta", "Everest", "Fortune", "Garuda", "Himalaya", "Indigo",
          "Jade", "Kailash", "Meridian", "Nova", "Omega", "Prism", "Quantum", "Raven", "Sagar",
          "Trident", "Unity", "Vega", "Willow", "Yamuna", "Zephyr", "Apex", "Banyan", "Cobalt", "Dhruv",
          "Ember", "Ganga", "Horizon", "Ishan", "Janak", "Kiran", "Lakshya", "Mahima", "Nilgiri",
          "Orchid", "Pragati", "Riddhi", "Shakti", "Tulsi", "Utkarsh", "Vistara", "Amber", "Beacon",
          "Crescent", "Dynamo", "Eastern", "Frontier", "Golden", "Harmony", "Ivory", "Kesari",
          "Lumina", "Monarch", "Navkar", "Oasis", "Pioneer", "Sapphire", "Sterling", "Tejas", "Vertex",
          "Aurora", "Saraswati", "Mangal", "Chandra", "Surya", "Agni", "Varun"]
INDUSTRY = ["Foods", "Motors", "Pharma", "Textiles", "Logistics", "Software", "Infra", "Chemicals",
            "Hospitality", "Packaging", "Healthcare", "Engineering", "Agro", "Electronics", "Steel",
            "Ceramics", "Polymers", "Retail", "Exports", "Paper"]
SUFFIX_INR = ["Pvt Ltd", "Private Limited", "LLP", "Ltd", "Pvt. Ltd."]
SUFFIX_FX = {"USD": ["LLC", "Inc", "Corp"], "EUR": ["SAS", "GmbH", "BV"]}
TRADING = ["QuickMart", "ShopEase", "FreshKart", "UrbanNest", "CraftCorner", "DailyDeals", "TechTonic",
           "GreenBasket", "PetPal", "BookBarn", "StyleHub", "HomeGlow", "FitFuel", "KidZone", "AutoMitra",
           "MediQuick", "SnackStop", "GearUp", "BrewBox", "Decorista"]
FIRST = ["Rahul", "Priya", "Amit", "Neha", "Vikram", "Anita", "Sanjay", "Kavya", "Arjun", "Meera",
         "Rohit", "Pooja", "Divya", "John", "Lukas", "Sneha", "Karan", "Isha", "Farhan", "Tara", "Nikhil",
         "Ritu", "Manoj", "Asha", "Deepak", "Leena", "Omar", "Grace", "Hari", "Zoya"]
LAST = ["Rao", "Shah", "Iyer", "Mehta", "Gupta", "Nair", "Das", "Khan", "Patel", "Singh", "Joshi"]
SERVICES = ["Pallet hire", "DG set rental", "Forklift rental", "Cold-chain storage", "Labour supply",
            "IT support", "Security services", "Warehousing", "Freight handling", "Housekeeping"]
CITIES = ["Kolkata", "Pune", "Nagpur", "Vapi", "Chennai", "Indore", "Surat", "Kochi", "Jaipur", "Ludhiana"]
MON = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"]
MONTH_FULL = ["January", "February", "March", "April", "May", "June", "July", "August", "September",
              "October", "November", "December"]
GST_AMOUNTS = [x * 1.18 for x in (5000, 9000, 12000, 18000, 22500, 27000, 35000, 40000, 45000, 60000,
                                  75000, 90000, 125000, 175000, 250000, 300000)]


def inr(x):
    """Indian digit grouping: 1,23,456.78"""
    neg = x < 0
    s = "%.2f" % abs(x)
    whole, frac = s.split(".")
    if len(whole) > 3:
        head, tail = whole[:-3], whole[-3:]
        parts = []
        while len(head) > 2:
            parts.insert(0, head[-2:])
            head = head[:-2]
        if head:
            parts.insert(0, head)
        whole = ",".join(parts + [tail])
    return ("-" if neg else "") + whole + "." + frac


class World:
    def __init__(self, name, seed, start=date(2027, 1, 1), days=120, fy="27-28"):
        self.name, self.rng = name, random.Random(seed)
        self.start, self.days, self.fy = start, days, fy
        self.customers, self.invoices, self.bank, self.emails, self.groups = [], [], [], [], []
        self.fx = {}
        self.seq = self.rng.randint(10, 300)
        self.used_names = set()
        self.utr_n = self.rng.randint(10 ** 8, 10 ** 9)
        self._fx_series()

    # ------------------------------------------------------------------ basics
    def _fx_series(self):
        r = self.rng
        for cur, base in (("USD", 86.0), ("EUR", 93.0)):
            v = base
            for k in range(-90, self.days + 60):
                v *= 1 + r.uniform(-0.004, 0.004)
                self.fx[(self.start + timedelta(days=k), cur)] = round(v, 4)

    def rate(self, cur, d):
        return 1.0 if cur == "INR" else self.fx[(d, cur)]

    def utr(self):
        self.utr_n += self.rng.randint(1000, 90000)
        return "6425" + str(self.utr_n).zfill(8)[-8:]

    def day(self, lo=0, hi=None):
        hi = self.days if hi is None else hi
        return self.start + timedelta(days=self.rng.randint(lo, hi))

    def customer(self, cur="INR", gateway=False, retainer=False, name=None, domain=None, notes=""):
        r = self.rng
        while name is None or name in self.used_names:
            suf = r.choice(SUFFIX_FX[cur]) if cur != "INR" else r.choice(SUFFIX_INR)
            name = "%s %s %s" % (r.choice(PREFIX), r.choice(INDUSTRY), suf)
        self.used_names.add(name)
        cid = "C%03d" % (len(self.customers) + 1)
        toks = name.split()
        aliases = []
        if r.random() < 0.6:
            aliases.append(" ".join(toks[:2]).upper())
        if r.random() < 0.4:
            aliases.append((toks[0] + " " + toks[1][:r.randint(3, 6)]).upper())
        trading = None
        if gateway:
            trading = r.choice(TRADING) + (str(r.randint(2, 99)) if r.random() < 0.3 else "")
            notes = ("Customer trades as '%s' and settles through a payment gateway; gateway charges "
                     "are borne by Kestrel." % trading)
        elif retainer:
            notes = "Fortnightly retainer, fixed fee, net 15."
        elif cur != "INR":
            notes = "Invoices raised in %s; customer remits by SWIFT." % cur
        c = {"id": cid, "name": name, "aliases": aliases, "notes": notes, "cur": cur, "trading": trading,
             "contacts": r.sample(FIRST, 2), "domain": domain or toks[0].lower(), "po_style": r.randint(0, 2)}
        self.customers.append(c)
        return c

    def invoice(self, c, amount=None, cur=None, inv_date=None, terms=None, no=None, desc=None, po=None):
        r = self.rng
        cur = cur or c["cur"]
        if amount is None:
            amount = round(r.choice(GST_AMOUNTS) * r.choice([1, 1, 1, 1.0371, 0.913, 1.2117]), 2)
            if cur != "INR":
                amount = round(amount / (86 if cur == "USD" else 93) * r.uniform(0.6, 1.6), 2)
        inv_date = inv_date or self.day(-60, self.days - 25)
        terms = terms or r.choice([15, 30, 30, 45])
        self.seq += 1
        no = no or "KS/%s/%04d" % (self.fy, self.seq)
        if po is None:
            if c["po_style"] == 0:
                po = "45000%05d" % r.randint(10000, 99999)
            elif c["po_style"] == 1:
                po = "%s/PO/%s/%d" % (c["name"][:3].upper(), self.fy[:2], r.randint(100, 999))
            else:
                po = "PO-%d" % r.randint(1000, 9999)
        if desc is None:
            m = (inv_date - timedelta(days=r.randint(0, 20)))
            desc = "%s - %s - %s %d" % (r.choice(SERVICES), r.choice(CITIES), MON[m.month - 1], m.year)
        inv = {"id": None, "cust": c, "no": no, "po": po, "desc": desc, "amount": amount, "cur": cur,
               "inv_date": inv_date, "due": inv_date + timedelta(days=terms), "paid": False}
        self.invoices.append(inv)
        return inv

    def inr_value(self, inv, d):
        return inv["amount"] * self.rate(inv["cur"], d)

    # ------------------------------------------------------------------ bank text
    def short(self, c):
        t = c["name"].split()
        r = self.rng
        k = r.choice([0, 1, 2, 3])
        if k == 0:
            return (t[0] + " " + t[1][:r.randint(2, max(2, len(t[1]) - 1))]).upper()
        if k == 1:
            return (t[0] + t[1][:r.randint(3, len(t[1]))]).upper()
        if k == 2:
            return " ".join(t[:2]).upper()
        return c["name"].upper()[:20].strip()

    def desc(self, style, c, invs, utr=None):
        r = self.rng
        utr = utr or self.utr()
        nums = " ".join(i["no"].split("/")[-1].split("-")[-1] for i in invs)
        name = c["name"].upper()
        if style == "a":
            return r.choice([
                "NEFT CR %s BILL %s" % (name, nums),
                "IMPS-%s-%s-%s" % (utr, name[:20].strip(), invs[0]["no"]),
                "RTGS CR-%s-%s-REF %s" % (utr, name, nums),
                "NEFT/%s/%s/INV %s" % (utr, name, nums),
                "NEFT CR %s INV%s" % (name[:18].strip(), nums.split()[0]),
                "RTGS %s BILL NO %s" % (name[:22].strip(), str(int(nums.split()[0]))),
                "NEFT-%s-%s-INV-%s" % (utr, name[:16].strip(), nums.split()[0]),
            ])
        if style == "b":
            s = self.short(c)
            return r.choice(["RTGS %s %06d" % (s, r.randint(0, 999999)), "NEFT CR %s" % s,
                             "IMPS %s PMT" % s.replace(" ", ""), "NEFT/%s/%s/" % (utr, s)])
        if style == "c":
            t = c["trading"].upper()
            return r.choice(["RZP/%s/%s" % (utr, t), "PAYU*%s" % t, "CASHFREE SETL %s" % t,
                             "CCAV/%s/%s" % (t, utr[-6:])])
        if style == "d":
            return r.choice(["NEFT/%s/" % utr, "NEFT INWARD %s" % utr, "UPI/%s" % utr,
                             "BY CLG %08d" % r.randint(10 ** 7, 10 ** 8 - 1)])
        if style == "e":
            po = invs[0]["po"]
            digits = po.replace("-", "").replace("/", "")
            if digits.isdigit():
                return r.choice(["IMPS/%s/%s" % (utr, digits[-8:]), "RTGS CR %s %06d" % (digits, r.randint(0, 999999))])
            return "NEFT/%s/PO%s" % (utr, digits.upper())
        raise ValueError(style)

    def line(self, d, desc, amt):
        b = {"id": None, "date": d, "desc": desc, "amt": round(amt, 2)}
        self.bank.append(b)
        return b

    def truth(self, lines, invs, tags):
        for i in invs:
            i["paid"] = True
        self.groups.append({"lines": lines, "invs": invs, "tags": sorted(set(tags))})

    # ------------------------------------------------------------------ email text
    def when(self, pay, sent):
        r = self.rng
        opts = ["on %02d %s" % (pay.day, MON[pay.month - 1]), "on %s" % pay.strftime("%d/%m/%Y")]
        if sent == pay:
            opts.append("today")
        if sent - pay == timedelta(days=1):
            opts.append("yesterday")
        if 1 < (sent - pay).days < 6:
            opts.append("on " + pay.strftime("%A"))
        return r.choice(opts)

    def amount_text(self, x):
        r = self.rng
        k = r.random()
        if k < 0.25:
            return "₹%.2f lakh" % (x / 1e5)
        if k < 0.5:
            return "Rs.%s" % inr(x)
        if k < 0.8:
            return "INR %s" % inr(x)
        return "₹%s" % inr(x)

    def ref_text(self, invs):
        r = self.rng
        out = []
        for i in invs:
            n = i["no"].split("/")[-1]
            out.append(r.choice([i["no"], "KS-" + n, "#%d" % int(n) if n.isdigit() else i["no"],
                                 "inv %d" % int(n) if n.isdigit() else i["no"],
                                 "bill no. %d" % int(n) if n.isdigit() else i["no"]]))
        return ", ".join(out)

    def email(self, c, sent, body, advice=None, signed=True, sender=None):
        mid = "msg_%04d" % (len(self.emails) + 1)
        who = sender or c["contacts"][0]
        addr = "%s@%s.example" % (who.lower(), c["domain"])
        head = "From: %s <%s>\nDate: %s\n" % (who, addr, sent.isoformat())
        att = None
        if advice is not None:
            ext = self.rng.choice([".jpg", ".jpg", ".jpg", ".jpeg", ".png"]) if self.name == "messy_io" else ".jpg"
            att = mid + "_advice" + ext
            head += "Attachment: %s\n" % att
        sig = "\n\nRegards,\n%s\n%s\n" % (who, c["name"]) if signed else "\n\nRegards,\n%s\n" % who
        self.emails.append({"id": mid, "text": head + "\n" + body + sig, "att": att, "advice": advice})
        return mid

    def pay_email(self, c, invs, pay_d, amt, utr=None, extra="", advice_p=0.15, wrong_ref=False,
                  ref=True, amount=True):
        r = self.rng
        sent = pay_d + timedelta(days=r.choice([0, 0, 1, 1, 2, 3]))
        shown = invs
        if wrong_ref:
            shown = [dict(i, no=i["no"][:-4] + "%04d" % (int(i["no"][-4:]) - 1)) for i in invs]
        bits = []
        if ref:
            bits.append("payment for %s" % self.ref_text(shown))
        else:
            i = invs[0]
            svc, city, mon = (i["desc"].split(" - ") + ["", "", ""])[:3]
            bits.append("payment for the %s %s invoice for %s" % (MONTH_FULL[MON.index(mon[:3])] if mon[:3] in MON else "",
                                                                   svc.lower(), city))
        if amount:
            bits.append("amount %s" % self.amount_text(amt))
        bits.append("paid %s" % self.when(pay_d, sent))
        if utr and r.random() < 0.7:
            bits.append("UTR %s" % utr)
        if r.random() < advice_p:
            adv = "PAYMENT ADVICE\n%s\nAdvice No: PA/%05d    Date: %s\nTo: Kestrel Supplies Pvt Ltd - Accounts Receivable\n\nSr  Particulars\n----------------------------------------\n1.  %s\n----------------------------------------\nTotal amount paid: %s\nValue date: %s\n%s\nThis is a system generated advice and does not require a signature." % (
                c["name"], r.randint(10000, 99999), sent.isoformat(), self.ref_text(shown) if ref else bits[0],
                self.amount_text(amt) if amount else "", pay_d.isoformat(), ("UTR: %s\n" % utr) if utr and r.random() < 0.5 else "")
            if extra:
                adv += "\nNote: " + extra
            body = r.choice(["PFA payment advice for the transfer.", "Kindly refer to the attached advice for details of our payment.",
                             "Sharing scan of payment advice. Pls acknowledge receipt."])
            return self.email(c, sent, body, advice=adv, signed=r.random() < 0.85)
        style = r.random()
        if style < 0.35:
            body = "Dear Accounts Team,\n\nThis is to inform you that we have made the %s. %s\n\nKindly confirm receipt." % (
                "; ".join(bits), extra)
        elif style < 0.6:
            body = "Hi team,\n\n%s. %s" % (", ".join(bits).capitalize(), extra)
        elif style < 0.8:
            body = ("Dear Kestrel Supplies Accounts Team,\n\nNamaste! Humne %s. %s\n\nBy the way, we recently welcomed a new "
                    "colleague to our team. Aapke saath kaam karke achha lagta hai." % ("; ".join(bits), extra))
        else:
            body = "Kestrel Supplies accounts team\n\n%s %s\n\nconfirm receipt" % (" ".join(bits), extra)
        return self.email(c, sent, body, signed=r.random() < 0.9)

    def noise_email(self, c):
        r = self.rng
        sent = self.day()
        body = r.choice([
            "Kindly provide us with a copy of the delivery challan related to our recent consignment.",
            "Hum apni records reconcile kar rahe hain, kindly updated statement of account bhej dijiye.",
            "Could you kindly confirm if an early-payment discount is available on future invoices?",
            "Please note our updated billing address effective immediately: 12 Business Park, Mumbai 400001.",
            "Noticed wrong rate applied on recent delivery, pls check and confirm.",
            "Please find below payments made:\n| Date | Item | Amount |\n| 2024-05-15 | Licence | $500.00 |\n| 2024-05-22 | Hardware | $1,200.00 |\nPlease send a statement.",
        ])
        self.email(c, sent, body)

    # ------------------------------------------------------------------ payment behaviours
    def pay_single(self, inv, style=None, fee_p=0.15, email_p=0.5, lag=None, tags=(), wrong_ref=False,
                   advice_p=0.15):
        r = self.rng
        c = inv["cust"]
        if style is None:
            style = "c" if c["trading"] else r.choices("abde", [35, 37, 23, 5])[0]
            if style == "e" and not (inv["po"].replace("-", "").isdigit() or len(inv["po"].replace("/", "")) >= 7):
                style = "a"
        lag = r.randint(-3, 15) if lag is None else lag
        d = max(inv["due"] + timedelta(days=lag), inv["inv_date"])
        amt = self.inr_value(inv, d + timedelta(days=r.choice([-1, 0, 1])))
        t = ["single", "desc_" + style] + list(tags)
        if inv["cur"] != "INR":
            amt *= 1 - r.uniform(0, 0.0049)
            t.append("fx")
        if style == "c":
            amt *= 1 - r.uniform(0.005, 0.025)
            t.append("gateway_fee")
        elif r.random() < fee_p:
            amt -= r.choice([5.9, 11.8, 17.7, 23.6, 29.5, 35.4, 47.2])
            t.append("bank_fee")
        utr = self.utr()
        b = self.line(d, self.desc(style, c, [inv], utr), amt)
        self.truth([b], [inv], t)
        if r.random() < (email_p if style != "d" else max(email_p, 0.6)):
            self.pay_email(c, [inv], d, amt if r.random() < 0.6 else inv["amount"], utr if "NEFT/" in b["desc"] or
                           "UPI" in b["desc"] or "INWARD" in b["desc"] or "IMPS-" in b["desc"] else None,
                           wrong_ref=wrong_ref, ref=r.random() < 0.85, advice_p=advice_p)
        return b

    def pay_batch(self, invs, style=None, email_p=0.6, tags=()):
        r = self.rng
        c = invs[0]["cust"]
        style = style or r.choice("aad")
        d = max(i["due"] for i in invs) + timedelta(days=r.randint(-3, 10))
        d = max(d, max(i["inv_date"] for i in invs))
        amt = sum(self.inr_value(i, d) for i in invs)
        t = ["batch", "desc_" + style] + list(tags)
        if any(i["cur"] != "INR" for i in invs):
            amt *= 1 - r.uniform(0, 0.004)
            t.append("fx")
        if r.random() < 0.15:
            amt -= 23.6
            t.append("bank_fee")
        utr = self.utr()
        b = self.line(d, self.desc(style, c, invs, utr), amt)
        self.truth([b], invs, t)
        if style == "d" or r.random() < email_p:
            self.pay_email(c, invs[:r.randint(1, len(invs))] if r.random() < 0.3 else invs, d, amt, utr)
        return b

    def pay_split(self, inv, parts=2, tags=()):
        r = self.rng
        c = inv["cust"]
        total = self.inr_value(inv, inv["due"])
        cuts = sorted(r.uniform(0.2, 0.8) for _ in range(parts - 1))
        shares = [round(total * x, -2) for x in ([cuts[0]] + [b - a for a, b in zip(cuts, cuts[1:])])]
        shares.append(round(total - sum(shares), 2))
        d0 = inv["due"] + timedelta(days=r.randint(-3, 8))
        lines = []
        for k, s in enumerate(shares):
            d = d0 + timedelta(days=k * r.randint(5, 12))
            style = "a" if k == 0 else r.choice("bd")
            utr = self.utr()
            lines.append(self.line(d, self.desc(style, c, [inv], utr), s))
            note = ("This is part %d of %d, balance to follow." % (k + 1, parts) if k < parts - 1
                    else "Final part, invoice now fully settled.")
            if k == 0 or style == "d" or r.random() < 0.5:
                self.pay_email(c, [inv], d, s, utr, extra=note, advice_p=0.1)
        self.truth(lines, [inv], ["split"] + list(tags))

    def bounce(self, inv, variant=None, repay=False):
        """A payment that is reversed: never settles anything."""
        r = self.rng
        c = inv["cust"]
        d = inv["due"] + timedelta(days=r.randint(-2, 10))
        utr = self.utr()
        variant = variant or r.choice(["full", "tail", "none", "cheque"])
        if variant == "none":
            desc = "NEFT CR %s BILL %s" % (c["name"].upper(), inv["no"][-4:])
        elif variant == "cheque":
            chq = "%06d" % r.randint(0, 999999)
            desc = "BY CLG %s" % chq
        else:
            desc = "NEFT/%s/%s/" % (utr, self.short(c))
        amt = self.inr_value(inv, d)
        self.line(d, desc, amt)
        rd = d + timedelta(days=r.randint(2, 12))
        rdesc = {"full": "RETURN NEFT %s ACCT CLOSED" % utr, "tail": "NEFT RTN %s INVALID A/C" % utr[-6:],
                 "none": "NEFT RTN %06d INVALID A/C" % r.randint(0, 999999),
                 "cheque": "CHQ RTN %s FUNDS INSUFFICIENT" % (desc.split()[-1])}[variant]
        self.line(rd, rdesc, -round(amt, 2))
        self.pay_email(c, [inv], d, inv["amount"], None, advice_p=0)
        if repay:
            inv2_d = rd + timedelta(days=r.randint(3, 12))
            utr2 = self.utr()
            b = self.line(inv2_d, self.desc("a", c, [inv], utr2), amt)
            self.truth([b], [inv], ["single", "desc_a", "bounce_repay"])

    def noncustomer(self, amount=None):
        r = self.rng
        open_inv = [i for i in self.invoices if not i["paid"] and i["cur"] == "INR"]
        if amount is None and open_inv and r.random() < 0.6:
            amount = r.choice(open_inv)["amount"]
        amount = amount or round(r.uniform(2000, 150000), 2)
        who = r.choice(FIRST).upper()
        contact = r.choice([c for c in self.customers])["contacts"][0].upper() if self.customers else who
        desc = r.choice(["INSURANCE CLAIM SETTL", "TRF FROM %s %s" % (who, r.choice(LAST).upper()),
                         "IMPS %s %06d PERSONAL" % (who, r.randint(0, 999999)), "GST REFUND CBIC",
                         "REFUND FROM SUPERFAST PVT LTD", "INT CREDIT SB A/C", "TRF FROM %s %06d" % (contact, r.randint(0, 999999)),
                         "NEFT CR-ACME ENTERPRISES-DEPOSIT RETURN", "SALARY REVERSAL %s" % who])
        self.line(self.day(), desc, amount)

    # ------------------------------------------------------------------ output
    def write(self, messy=False):
        r = self.rng
        root = os.path.join(OUT, self.name)
        rem = os.path.join(root, "remittances")
        os.makedirs(rem, exist_ok=True)
        for f in os.listdir(rem):
            os.remove(os.path.join(rem, f))
        self.invoices.sort(key=lambda i: i["no"])
        for k, inv in enumerate(self.invoices):
            inv["id"] = "I%04d" % (k + 1)
        order = list(range(len(self.bank)))
        r.shuffle(order)
        for k, idx in enumerate(order):
            self.bank[idx]["id"] = "B%04d" % (k + 1)
        enc = "utf-8-sig" if messy else "utf-8"
        nl = "\r\n" if messy else "\n"

        def w(name, header, rows):
            with open(os.path.join(root, name), "w", encoding=enc, newline="") as f:
                wr = csv.writer(f, lineterminator=nl)
                wr.writerow(header)
                wr.writerows(rows)

        w("customers.csv", ["customer_id", "legal_name", "known_aliases", "notes"],
          [[c["id"], (" " + c["name"] + " ") if messy and r.random() < 0.2 else c["name"],
            (" | " if messy and r.random() < 0.5 else "; ").join(c["aliases"]), c["notes"]] for c in self.customers])
        w("invoices.csv", ["invoice_id", "customer_id", "invoice_no", "po_number", "description", "amount", "currency",
                           "invoice_date", "due_date"],
          [[i["id"], i["cust"]["id"], i["no"], i["po"], i["desc"],
            inr(i["amount"]) if messy and r.random() < 0.3 else ("%.2f" % i["amount"]).rstrip("0").rstrip("."),
            i["cur"].lower() if messy and r.random() < 0.3 else i["cur"], i["inv_date"].isoformat(),
            "" if messy and r.random() < 0.03 and i["paid"] is False else i["due"].isoformat()] for i in self.invoices])
        bank = sorted(self.bank, key=lambda b: (b["date"], b["id"]))
        w("bank.csv", ["txn_id", "date", "description", "amount_inr"],
          [[b["id"], b["date"].isoformat(), b["desc"] + ("  " if messy and r.random() < 0.2 else ""),
            ("%.2f" % b["amt"]).rstrip("0").rstrip(".") if not (messy and r.random() < 0.2) else inr(b["amt"])]
           for b in bank])
        w("fx_rates.csv", ["date", "currency", "inr_per_unit"],
          [[d.isoformat(), cur, v] for (d, cur), v in sorted(self.fx.items()) if not (messy and r.random() < 0.03)])
        for e in self.emails:
            text = e["text"]
            data = text.replace("\n", "\r\n").encode("utf-8") if messy and r.random() < 0.5 else text.encode("utf-8")
            if messy and r.random() < 0.05:
                data += b"\n\xff\xfe stray bytes \x92\n"
            with open(os.path.join(rem, e["id"] + ".txt"), "wb") as f:
                f.write(data)
            if e["att"]:
                if messy and r.random() < 0.1:
                    continue        # Attachment header pointing at a missing file
                p = os.path.join(rem, e["att"])
                render_advice(e["advice"], p, r)
                with open(p + ".truth.txt", "w", encoding="utf-8") as f:
                    f.write(e["advice"])
        groups = [{"bank_ids": sorted(b["id"] for b in g["lines"]), "invoice_ids": sorted(i["id"] for i in g["invs"]),
                   "tags": g["tags"]} for g in self.groups]
        with open(os.path.join(root, "answers.json"), "w") as f:
            json.dump({"seed": self.name, "groups": groups}, f, indent=0)
        return root


def render_advice(text, path, r):
    try:
        from PIL import Image, ImageDraw, ImageFont
    except ImportError:
        with open(path, "wb") as f:
            f.write(b"")
        return
    img = Image.new("RGB", (1000, 40 + 26 * (text.count("\n") + 2)), "white")
    dr = ImageDraw.Draw(img)
    try:
        font = ImageFont.truetype("/System/Library/Fonts/Supplemental/Arial.ttf", 20)
    except OSError:
        font = ImageFont.load_default()
    y = 20
    for ln in text.split("\n"):
        dr.text((40, y), ln, fill="black", font=font)
        y += 26
    if r.random() < 0.3:
        img = img.rotate(r.uniform(-2, 2), expand=True, fillcolor="white")
    fmt = "PNG" if path.lower().endswith(".png") else "JPEG"
    img.save(path, fmt)


# ============================================================================ datasets

def base_world(w, n_cust, n_single, n_batch, n_split, n_gw, n_fx_cust, n_retainer=3, n_noise=13,
               n_bounce=5, n_unpaid=30, n_promise=3, wrong_ref_cust=1, n_noise_email=12, n_disc=2):
    r = w.rng
    custs = [w.customer() for _ in range(n_cust)]
    gws = [w.customer(gateway=True) for _ in range(n_gw)]
    fxc = [w.customer(cur=r.choice(["USD", "EUR"])) for _ in range(n_fx_cust)]
    every = custs + gws + fxc
    wrong = set(c["id"] for c in custs[:wrong_ref_cust])
    for _ in range(n_single):
        c = r.choice(every)
        inv = w.invoice(c)
        w.pay_single(inv, wrong_ref=c["id"] in wrong)
    for g in gws:
        for _ in range(2):
            w.pay_single(w.invoice(g), style="c")
    for _ in range(n_batch):
        c = r.choice(custs)
        d0 = w.day(-40, w.days - 40)
        invs = [w.invoice(c, inv_date=d0 + timedelta(days=k * r.randint(1, 5)), terms=30) for k in range(r.randint(2, 4))]
        w.pay_batch(invs)
    for _ in range(n_split):
        w.pay_split(w.invoice(r.choice(custs)))
    for _ in range(n_retainer):
        c = w.customer(retainer=True)
        amt = r.choice([70800.0, 88500.0, 59000.0])
        d0 = w.day(-30, 0)
        invs = [w.invoice(c, amount=amt, inv_date=d0 + timedelta(days=14 * k), terms=15) for k in range(6)]
        skip = r.randrange(1, 5)
        for k, inv in enumerate(invs):
            if k == skip or inv["due"] > w.start + timedelta(days=w.days - 5):
                continue
            w.pay_single(inv, style=r.choice("abd") if k > 0 else "a", fee_p=0, email_p=0.1, lag=r.randint(0, 6))
    for _ in range(n_disc):
        c = r.choice(custs)
        inv = w.invoice(c)
        pct = r.choice([1, 2])
        d = inv["due"] - timedelta(days=r.randint(5, 12))
        d = max(d, inv["inv_date"])
        disc = round(inv["amount"] * pct / 100, 2)
        amt = inv["amount"] - disc
        utr = w.utr()
        b = w.line(d, w.desc(r.choice("abd"), c, [inv], utr), amt)
        w.truth([b], [inv], ["single", "explained_discount"])
        w.pay_email(c, [inv], d, amt, utr, extra="We have deducted the %d%% early-payment discount of Rs.%s from the invoice total of INR %s." % (
            pct, inr(disc), inr(inv["amount"])), advice_p=0)
    for _ in range(n_bounce):
        w.bounce(w.invoice(r.choice(custs)))
    for _ in range(n_unpaid):
        w.invoice(r.choice(every))
    for _ in range(n_promise):
        c = r.choice(custs)
        inv = w.invoice(c)
        w.email(c, inv["due"], "Payment for %s of %s has been approved and will be released in the coming days." % (
            w.ref_text([inv]), w.amount_text(inv["amount"])))
    for _ in range(n_noise):
        w.noncustomer()
    for _ in range(n_noise_email):
        w.noise_email(r.choice(every))
    return custs


def novel(w):
    r = w.rng
    custs = base_world(w, 25, 30, 4, 2, 2, 2, n_noise=6)
    for _ in range(3):   # TDS on pre-GST value
        c = r.choice(custs)
        base = r.choice([20000, 50000, 120000, 240000])
        inv = w.invoice(c, amount=round(base * 1.18, 2))
        pct = r.choice([1, 2, 10])
        tds = round(base * pct / 100, 2)
        d = inv["due"] + timedelta(days=r.randint(0, 8))
        utr = w.utr()
        b = w.line(d, w.desc(r.choice("abd"), c, [inv], utr), inv["amount"] - tds)
        w.truth([b], [inv], ["single", "tds"])
        w.pay_email(c, [inv], d, inv["amount"] - tds, utr, extra=r.choice([
            "TDS @ %d%% amounting to Rs.%s deducted u/s 194C." % (pct, inr(tds)),
            "Paid after deducting %d%% TDS on the taxable value." % pct]), advice_p=0)
    for _ in range(2):   # credit note netted in a batch
        c = r.choice(custs)
        d0 = w.day(-20, w.days - 40)
        a, b2 = w.invoice(c, inv_date=d0, terms=30), w.invoice(c, inv_date=d0 + timedelta(days=3), terms=30)
        cn = w.invoice(c, amount=-round(a["amount"] * 0.1, 2), inv_date=d0 + timedelta(days=5), terms=30,
                       no="KS/CN/%s/%04d" % (w.fy, r.randint(1, 99)), desc="Credit note - rate difference")
        d = b2["due"] + timedelta(days=2)
        utr = w.utr()
        amt = a["amount"] + b2["amount"] + cn["amount"]
        bl = w.line(d, w.desc("a", c, [a, b2], utr), amt)
        w.truth([bl], [a, b2, cn], ["batch", "credit_note"])
        w.pay_email(c, [a, b2], d, amt, utr, extra="Net of credit note %s for Rs.%s." % (cn["no"], inr(-cn["amount"])), advice_p=0)
    for kind in ("interest", "roundoff", "roundoff"):
        c = r.choice(custs)
        inv = w.invoice(c)
        d = inv["due"] + timedelta(days=r.randint(5, 14))
        if kind == "interest":
            extra_amt = round(inv["amount"] * 0.012, 2)
            amt = inv["amount"] + extra_amt
            note = "Amount includes Rs.%s interest for the delayed payment." % inr(extra_amt)
            tag = "overpay_interest"
        else:
            amt = float(round(inv["amount"] / 10) * 10)
            note = "Amount rounded off to the nearest rupee ten."
            tag = "round_off"
        utr = w.utr()
        b = w.line(d, w.desc(r.choice("ab"), c, [inv], utr), amt)
        w.truth([b], [inv], ["single", tag])
        w.pay_email(c, [inv], d, amt, utr, extra=note, advice_p=0)
    for _ in range(2):   # third-party payer
        c = r.choice(custs)
        inv = w.invoice(c)
        d = inv["due"] + timedelta(days=r.randint(0, 9))
        utr = w.utr()
        payer = r.choice(["SUNRISE HOLDINGS PVT LTD", "NORTHSTAR GROUP SERVICES", "VAIBHAV INVESTMENTS LTD"])
        b = w.line(d, "NEFT/%s/%s/" % (utr, payer), inv["amount"])
        w.truth([b], [inv], ["single", "third_party"])
        w.email(c, d + timedelta(days=1), "Payment for %s of %s was made on our behalf by %s on %s, UTR %s." % (
            w.ref_text([inv]), w.amount_text(inv["amount"]), payer.title(), d.strftime("%d/%m/%Y"), utr))
    g = w.customer(gateway=True)   # gateway batch settlement
    invs = [w.invoice(g, inv_date=w.day(10, 30), terms=15) for _ in range(3)]
    d = max(i["due"] for i in invs) + timedelta(days=2)
    amt = sum(i["amount"] for i in invs) * (1 - r.uniform(0.01, 0.02))
    b = w.line(d, "RZP SETTLEMENT %s %s" % (g["trading"].upper(), d.strftime("%d%m")), amt)
    w.truth([b], invs, ["batch", "gw_batch", "gateway_fee"])
    w.pay_email(g, invs, d, amt, None, advice_p=0)
    w.pay_split(w.invoice(r.choice(custs)), parts=3, tags=["split3"])
    mc = w.customer(cur="USD")    # mixed-currency batch
    i1 = w.invoice(mc, inv_date=w.day(10, 40), terms=30)
    i2 = w.invoice(mc, cur="INR", amount=59000.0, inv_date=i1["inv_date"] + timedelta(days=2), terms=30)
    w.pay_batch([i1, i2], style="a", tags=["mixed_ccy"])
    for _ in range(2):   # advance payment with reference
        inv = w.invoice(r.choice(custs), terms=45)
        w.pay_single(inv, style="a", lag=-r.randint(10, 25), tags=["advance"], email_p=0.5)
    for _ in range(2):   # very late with reference
        inv = w.invoice(r.choice(custs), inv_date=w.day(-60, 0))
        w.pay_single(inv, style="a", lag=r.randint(40, 90), tags=["very_late"], email_p=0.5)
    c = r.choice(custs)   # duplicate payment
    inv = w.invoice(c)
    b1 = w.pay_single(inv, style="a", email_p=0, tags=["duplicate_first"])
    d2 = b1["date"] + timedelta(days=r.randint(3, 8))
    w.line(d2, w.desc("b", c, [inv]), b1["amt"])
    w.email(c, d2 + timedelta(days=2), "We have paid %s twice by mistake (second transfer %s on %s). Please refund the duplicate payment." % (
        w.ref_text([inv]), w.amount_text(b1["amt"]), d2.strftime("%d/%m/%Y")))
    w.bounce(w.invoice(r.choice(custs)), variant="full", repay=True)
    w.bounce(w.invoice(r.choice(custs)), variant="cheque")
    # invoice-number reuse across fiscal years
    c1, c2 = r.sample(custs, 2)
    n = r.randint(10, 99)
    old = w.invoice(c1, no="KS/26-27/%04d" % n, inv_date=w.start - timedelta(days=200), terms=30)
    new = w.invoice(c2, no="KS/%s/%04d" % (w.fy, n), inv_date=w.day(5, 40))
    w.pay_single(new, style="a", tags=["fy_reuse"], email_p=0.3)
    del old
    nf = w.customer()     # new invoice-number format
    for _ in range(2):
        w.seq += 1
        inv = w.invoice(nf, no="KSL-%d-%05d" % (2027, w.seq))
        w.pay_single(inv, style="a", tags=["new_format"])
    a, bcust = r.sample(custs, 2)   # email quoting another customer's invoice number
    ia, ib = w.invoice(a), w.invoice(bcust)
    utr = w.utr()
    d = ia["due"] + timedelta(days=3)
    bl = w.line(d, "NEFT/%s/" % utr, ia["amount"])
    w.truth([bl], [ia], ["single", "xcust_ref"])
    w.email(a, d, "Payment for %s of %s done on %s, UTR %s." % (ib["no"], w.amount_text(ia["amount"]), d.strftime("%d/%m/%Y"), utr))
    first = r.choice(PREFIX)      # two customers sharing a first word
    s1 = w.customer(name="%s Foods LLC" % first, cur="USD", domain=first.lower())
    s2 = w.customer(name="%s Packaging SAS" % first, cur="EUR", domain=first.lower())
    for s in (s1, s2):
        w.pay_single(w.invoice(s), style="b", tags=["shared_first_word"])
    kw = w.customer(name=r.choice(["Harmony Insurance Brokers LLP", "Sterling Refund Solutions Pvt Ltd",
                                   "Pioneer Deposit Services Ltd"]))
    for _ in range(2):
        w.pay_single(w.invoice(kw), style="a", tags=["keyword_name"])


def adversarial(w):
    r = w.rng
    custs = base_world(w, 25, 35, 5, 1, 1, 2, n_noise=4)
    for _ in range(8):    # personal transfers equal to open invoice amounts
        open_inv = [i for i in w.invoices if not i["paid"] and i["cur"] == "INR"] or [w.invoice(r.choice(custs))]
        tgt = r.choice(open_inv)
        nm = r.choice([tgt["cust"]["contacts"][0].upper(), r.choice(FIRST).upper()])
        w.line(tgt["due"] + timedelta(days=r.randint(0, 5)), r.choice(["TRF FROM %s %s" % (nm, r.choice(LAST).upper()),
               "IMPS %s %06d PERSONAL" % (nm, r.randint(0, 999999)), "TRF FROM %s %06d" % (nm, r.randint(0, 999999))]),
               tgt["amount"])
    for _ in range(3):    # two customers, same amount, same week, one nameless line
        a, b = r.sample(custs, 2)
        amt = r.choice(GST_AMOUNTS)
        d0 = w.day(0, w.days - 40)
        ia, ib = w.invoice(a, amount=round(amt, 2), inv_date=d0, terms=30), w.invoice(b, amount=round(amt, 2), inv_date=d0 + timedelta(days=2), terms=30)
        bl = w.line(ia["due"] + timedelta(days=4), w.desc("d", a, [ia]), ia["amount"])
        w.truth([bl], [ia], ["single", "desc_d", "adv_same_amount"])
        del ib
    for _ in range(3):    # subset-sum collision
        c = r.choice(custs)
        d0 = w.day(0, w.days - 50)
        x, y = 23600.0, 35400.0
        invs = [w.invoice(c, amount=v, inv_date=d0 + timedelta(days=k), terms=30) for k, v in enumerate([x, y, x + y, 11800.0])]
        bl = w.line(invs[2]["due"] + timedelta(days=3), w.desc("b", c, invs), x + y)
        w.truth([bl], [invs[0], invs[1]], ["batch", "adv_subset_collision"])
    for _ in range(3):    # email amount matches a different invoice of the same customer
        c = r.choice(custs)
        i1, i2 = w.invoice(c), w.invoice(c)
        utr = w.utr()
        d = i2["due"] + timedelta(days=2)
        bl = w.line(d, "NEFT/%s/" % utr, i2["amount"])
        w.truth([bl], [i2], ["single", "desc_d", "adv_email_other_amount"])
        w.email(c, d, "Paid %s %s on %s, UTR %s." % (w.ref_text([i1]), w.amount_text(i2["amount"]), d.strftime("%d/%m/%Y"), utr))
    for _ in range(2):    # reversal of a line with no UTR among same-amount lines
        c = w.customer(retainer=True)
        invs = [w.invoice(c, amount=88500.0, inv_date=w.day(0, 10) + timedelta(days=14 * k), terms=15) for k in range(3)]
        b0 = w.pay_single(invs[0], style="b", fee_p=0, email_p=0, lag=2, tags=["adv_reversal_nouid"])
        bad = w.line(invs[1]["due"] + timedelta(days=1), "NEFT CR %s" % w.short(c), 88500.0)
        w.line(bad["date"] + timedelta(days=3), "NEFT RTN %06d INVALID A/C" % r.randint(0, 999999), -88500.0)
        del b0
    for _ in range(3):
        w.bounce(w.invoice(r.choice(custs)), variant="tail")


def holdout_unknown(w):
    """Behaviours with no email and no rule: the engine must abstain (0 wrong)."""
    r = w.rng
    custs = base_world(w, 20, 25, 3, 1, 1, 1, n_noise=4)
    for _ in range(4):   # unexplained short payment 3-8%
        c = r.choice(custs)
        inv = w.invoice(c)
        d = inv["due"] + timedelta(days=3)
        b = w.line(d, w.desc("b", c, [inv]), inv["amount"] * (1 - r.uniform(0.03, 0.08)))
        w.truth([b], [inv], ["single", "hold_short"])
    for _ in range(4):   # 40-80 days late, no reference
        c = r.choice(custs)
        inv = w.invoice(c, inv_date=w.day(-60, 0))
        b = w.line(inv["due"] + timedelta(days=r.randint(40, 80)), w.desc("b", c, [inv]), inv["amount"])
        w.truth([b], [inv], ["single", "hold_late"])
    for _ in range(3):   # one line pays two customers' invoices
        a, bb = r.sample(custs, 2)
        ia, ib = w.invoice(a, inv_date=w.day(0, 40)), w.invoice(bb, inv_date=w.day(0, 40))
        d = max(ia["due"], ib["due"]) + timedelta(days=2)
        b = w.line(d, w.desc("d", a, [ia]), ia["amount"] + ib["amount"])
        w.truth([b], [ia, ib], ["batch", "hold_cross_customer"])
    for _ in range(3):   # partial payment, no email, no second part
        c = r.choice(custs)
        inv = w.invoice(c)
        b = w.line(inv["due"] + timedelta(days=2), w.desc("a", c, [inv]), round(inv["amount"] * 0.6, -2))
        w.truth([b], [inv], ["single", "hold_partial"])
    for _ in range(3):   # unexplained overpayment
        c = r.choice(custs)
        inv = w.invoice(c)
        b = w.line(inv["due"] + timedelta(days=2), w.desc("b", c, [inv]), inv["amount"] + r.choice([500, 1000, 2500]))
        w.truth([b], [inv], ["single", "hold_overpay"])
    for _ in range(3):   # FX paid with a 2% spread
        c = w.customer(cur="USD")
        inv = w.invoice(c)
        d = inv["due"] + timedelta(days=2)
        b = w.line(d, w.desc("b", c, [inv]), w.inr_value(inv, d) * 0.98)
        w.truth([b], [inv], ["single", "fx", "hold_fx_spread"])
    for _ in range(3):   # named customer A pays sister company B's invoice, no email
        a, bb = r.sample(custs, 2)
        ib = w.invoice(bb)
        b = w.line(ib["due"] + timedelta(days=2), w.desc("b", a, [ib]), ib["amount"])
        w.truth([b], [ib], ["single", "hold_wrong_name"])


def mirror(w):
    base_world(w, 30, 70, 12, 2, 3, 3)


def scale(w):
    base_world(w, 300, 1450, 220, 40, 30, 40, n_retainer=25, n_noise=180, n_bounce=60, n_unpaid=600,
               n_promise=40, wrong_ref_cust=8, n_noise_email=250, n_disc=20)


def messy(w):
    base_world(w, 25, 50, 6, 2, 2, 2)


DATASETS = {
    "mirror_1x": (mirror, 101),
    "scale_19x": (scale, 202),
    "novel": (novel, 303),
    "adversarial": (adversarial, 404),
    "holdout_unknown": (holdout_unknown, 505),
    "messy_io": (messy, 606),
}


def build(name):
    fn, seed = DATASETS[name]
    w = World(name, seed)
    fn(w)
    root = w.write(messy=(name == "messy_io"))
    print("%-16s bank=%d invoices=%d emails=%d advices=%d groups=%d -> %s" % (
        name, len(w.bank), len(w.invoices), len(w.emails), sum(1 for e in w.emails if e["att"]), len(w.groups), root))


if __name__ == "__main__":
    for n in (sys.argv[1:] or list(DATASETS)):
        build(n)
