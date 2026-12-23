"""Scenario engine: builds per-case master data (POs, GRNs, history) + invoice specs + ground truth expectations."""
from __future__ import annotations

import hashlib
import random
from datetime import date, timedelta

from master import BUYERS, TODAY, baseline_history
from templates import ALL_TEMPLATES, SEEN, amount_words, einvoice_token

from app.normalize import fingerprint, gstin_checksum, iban_check

FORMATS = ["born_digital", "scan300", "scan150", "photo", "rot90", "rot180", "landscape", "jpg", "png"]
INR_ONLY = {"gst_tax", "gst_einvoice", "gst_bilingual"}


def d(n: int) -> str:
    return (TODAY - timedelta(days=n)).isoformat()


class Gen:
    def __init__(self, split: str, seed: int, vendors: list[dict], templates: list[str], po_base: int):
        self.split, self.r = split, random.Random(seed)
        self.vendors = vendors
        self.vmap = {v["vendor_id"]: v for v in vendors}
        self.templates = templates
        self.po_seq = po_base
        self.pos, self.grn, self.paid, self.amend, self.contracts = [], [], [], [], []
        self.extra_vendors = []
        self.cases: list[dict] = []
        self.inv_seq = {}
        self.t_i = 0
        self.f_i = 0
        self.v_i = {}
        self.used_vendors: set = set()
        self.reserved_vendors: set = set()
        self.bank_change_pool: list = []
        for v in vendors:
            self.paid += baseline_history(self.r, v)

    # ------------------------------------------------------------ choices
    def compatible(self, tpl: str) -> list[dict]:
        vs = [v for v in self.vendors if not v.get("dup_of")]
        if tpl in INR_ONLY:
            return [v for v in vs if v["currency"] == "INR" and not v["freelancer"]]
        if tpl == "eu_vat":
            return [v for v in vs if v["currency"] == "EUR"]
        if tpl == "us_sales_tax":
            return [v for v in vs if v["currency"] == "USD"]
        if tpl == "freelancer":
            return [v for v in vs if v["freelancer"]]
        if tpl == "utility":
            return [v for v in vs if v["category"] == "services" and not v["freelancer"]]
        return [v for v in vs if not v["freelancer"]]

    def reserve_bank_change_vendors(self, n: int):
        """Set aside n vendors whose master bank account will change (verified). Done before any scenario so
        that no other case prints their (then stale) account."""
        vs = [v for v in self.compatible("corporate")]
        vs = vs[len(vs) // 2:] + vs[:len(vs) // 2]
        self.bank_change_pool = vs[:n]
        self.reserved_vendors |= {v["vendor_id"] for v in self.bank_change_pool}

    def pick_template(self, allowed=None, exclude=("credit_note",)) -> str:
        pool = [t for t in (allowed or self.templates) if t in self.templates and t not in exclude]
        t = pool[self.t_i % len(pool)]
        self.t_i += 1
        return t

    def pick_vendor(self, tpl: str, currency: str | None = None, cond=None, strict=False) -> dict:
        vs = self.compatible(tpl)
        if currency:
            vs = [v for v in vs if v["currency"] == currency] or vs
        vs = [v for v in vs if v["vendor_id"] not in self.reserved_vendors]
        if cond:
            vs = [v for v in vs if cond(v)] or ([] if strict else vs)
        if not vs:
            raise RuntimeError(f"no vendor in {self.split} pool fits template {tpl} / {currency}")
        i = self.v_i.get(tpl, 0)
        self.v_i[tpl] = i + 1
        v = vs[(i * 7 + len(self.cases)) % len(vs)]
        self.used_vendors.add(v["vendor_id"])
        return v

    def pick_format(self, allowed=None) -> str:
        pool = allowed or FORMATS
        f = pool[self.f_i % len(pool)]
        self.f_i += 1
        return f

    def inv_no(self, v: dict, style: int | None = None) -> str:
        n = self.inv_seq.get(v["vendor_id"], 1000 + self.r.randint(100, 800))
        self.inv_seq[v["vendor_id"]] = n + self.r.randint(1, 4)
        style = self.r.randint(0, 4) if style is None else style
        p = v["invoice_prefix"]
        return [f"{p}-{n}", f"{p}/26-27/{n:04d}", f"INV-{n:05d}", f"{p}{n}", f"{n}"][style]

    # ------------------------------------------------------------ master data
    def new_po(self, v, items, received=None, billed=None, po_date=None, rates=None, owner=None, qty_override=None) -> str:
        """items: list of (catalog_item, qty). received/billed: dict line_no -> qty."""
        self.po_seq += self.r.randint(1, 3)
        po_id = f"PO-{self.po_seq}"
        pd = po_date or d(self.r.randint(25, 90))
        total = sum(q * it["unit_price"] for it, q in items)
        for i, (it, q) in enumerate(items, 1):
            rate = (rates or {}).get(i, v["default_tax_rate"])
            self.pos.append(dict(po_id=po_id, po_date=pd, vendor_id=v["vendor_id"], currency=v["currency"], line_no=i, item_code=it["item_code"],
                                 description=it["description"], qty=q, unit_price=it["unit_price"], tax_rate=rate,
                                 amount=round(q * it["unit_price"], 2), po_total=round(total, 2),
                                 owner_contact_id=owner or f"C-PO{1 + (self.po_seq % 3)}", status="open",
                                 qty_billed_to_date=(billed or {}).get(i, 0)))
            self.grn.append(dict(grn_id=f"GRN-{po_id[3:]}-{i}", po_id=po_id, line_no=i, item_code=it["item_code"],
                                 qty_received=(received or {}).get(i, q), received_date=d(self.r.randint(5, 20)), received_by="C-WH"))
        return po_id

    def po_lines(self, po_id):
        return [p for p in self.pos if p["po_id"] == po_id]

    def items(self, v, n=None, big=False):
        cat = v["catalog"]
        n = n or self.r.randint(2, min(4, len(cat)))
        chosen = self.r.sample(cat, k=min(n, len(cat)))
        out = []
        for it in chosen:
            p = it["unit_price"]
            q = (self.r.choice([2, 3, 4, 5, 6]) if p > 20000 else self.r.choice([5, 8, 10, 12, 20, 25]) if p > 1000
                 else self.r.choice([20, 40, 50, 60, 100, 120]) if p > 100 else self.r.choice([100, 200, 250, 500]))
            if v["currency"] != "INR":
                q = self.r.choice([2, 4, 5, 10, 12, 20, 25])
            out.append((it, q))
        return out

    def many_items(self, v, n):
        """50+ lines: cycle through catalog with variant descriptions (batches / sizes)."""
        out = []
        for i in range(n):
            it = dict(v["catalog"][i % len(v["catalog"])])
            it["item_code"] = f"{it['item_code']}-{i // len(v['catalog']) + 1:02d}"
            it["description"] = f"{it['description']} - lot {i // len(v['catalog']) + 1}"
            out.append((it, self.r.choice([2, 3, 4, 5, 10])))
        return out

    def register_paid(self, spec: dict, file_bytes: bytes, phash: str, days_ago_paid=10, ref=None) -> dict:
        v = spec["vendor"]
        row = dict(vendor_id=v["vendor_id"], invoice_no=spec["invoice_number"], invoice_date=spec["invoice_date"], po_id=spec.get("po_number") or "",
                   amount=spec["total"], currency=spec["currency"],
                   payment_ref=ref or (("UTR" if spec["currency"] == "INR" else "SWIFT") + f"2026{self.r.randint(10**7, 10**8 - 1)}"),
                   paid_date=d(days_ago_paid), bank_account=v["bank_account"], sha256=hashlib.sha256(file_bytes).hexdigest(), phash=phash,
                   fingerprint=fingerprint(v.get("entity_id") or v["vendor_id"], spec.get("po_number"), spec["lines"], spec["total"]),
                   billing_period=spec.get("billing_period") or "")
        self.paid.append(row)
        for ln in spec["lines"]:   # original consumed the PO
            for p in self.pos:
                if p["po_id"] == spec.get("po_number") and p["item_code"] == ln["item_code"]:
                    p["qty_billed_to_date"] = float(p["qty_billed_to_date"]) + ln["quantity"]
        return row

    # ------------------------------------------------------------ spec
    def spec(self, v, template, po_id=None, lines=None, *, inv_no=None, inv_date=None, doc_type="invoice", charges=(), discount=None,
             tax_mode=None, rate=None, period=None, due=None, notes=(), bank=None, print_po=True, sender="auto", **kw) -> dict:
        lines = lines if lines is not None else [dict(item_code=p["item_code"], description=p["description"],
                                                      quantity=float(p["qty"]) - float(p["qty_billed_to_date"]),
                                                      unit_price=p["unit_price"], tax_rate=p["tax_rate"], hsn=_hsn(v, p["item_code"]))
                                                 for p in self.po_lines(po_id)]
        cur = v["currency"]
        if tax_mode is None:
            if cur == "INR":
                tax_mode = "zero" if v["default_tax_rate"] == 0 else "exclusive"
            elif v["country"] in ("FR", "NL"):
                tax_mode = "reverse"
            elif v["country"] == "GB":
                tax_mode = "zero"
            else:
                tax_mode = "exclusive"
        s = dict(template=template, doc_type=doc_type, vendor=v, buyer=BUYERS[cur], currency=cur,
                 invoice_number=inv_no if inv_no is not None else self.inv_no(v), invoice_date=inv_date or d(self.r.randint(1, 6)),
                 due_date=None, payment_terms=v["payment_terms"], po_number=po_id if print_po else None, billing_period=period,
                 lines=[dict(l) for l in lines], charges=[dict(description=a, amount=b) for a, b in charges], discount=discount,
                 tax_mode=tax_mode, rate=v["default_tax_rate"] if rate is None else rate,
                 gst_mode=("cgst_sgst" if v.get("state") == "29" else "igst") if cur == "INR" else None,
                 bank=dict(account_holder=v["legal_name"], account_number=v["bank_account"], ifsc=v["ifsc"] or None, swift=v["swift"],
                           bank_name=v["bank_name"]),
                 notes=list(notes), hide=[], sender="auto" if sender == "auto" else sender, logo=self.r.random() < 0.5,
                 logo_shape=self.r.randint(0, 1), labels=kw.pop("labels", None))
        if s["labels"] is None:
            s.pop("labels")
        if template == "freelancer" and v["default_tax_rate"] == 0:
            s["zero_label"] = "GST not applicable (unregistered supplier)"
        if cur == "GBP":
            s["zero_label"] = "VAT 0% - zero-rated export"
        if cur == "USD" and v.get("category") == "services":
            pass
        if bank:
            s["bank"].update(bank)
        if due:
            days = int(s["payment_terms"].split("Net")[-1]) if "Net" in s["payment_terms"] else 30
            s["due_date"] = (date.fromisoformat(s["invoice_date"]) + timedelta(days=days)).isoformat()
        if template == "utility" and not period:
            s["billing_period"] = "Nov 2026"
            s["customer_account"] = f"CA-{self.r.randint(10**6, 10**7 - 1)}"
        s.update(kw)
        return finalize(s)

    def add(self, sid, spec, fmt, *, decision, defences=(), defects=(), hard_negative=False, rules=(), autofills=(), corrections=(),
            vendor_request=(), damage=None, pre=None, original=None, children=None, raw=None, note="", extra=None, payable=None):
        cid = f"{self.split}-{len(self.cases) + 1 + getattr(self, 'id_offset', 0):03d}-{sid}"
        case = dict(case_id=cid, split=self.split, scenario=sid, spec=spec, format=fmt, damage=damage or {},
                    expected=dict(decision=decision, doc_type=(spec or {}).get("doc_type", "invoice"), rule_ids=list(rules),
                                  autofills=list(autofills), corrections=list(corrections), vendor_request=list(vendor_request),
                                  children=children or [], payable=payable),
                    defences=list(defences), defects=list(defects), hard_negative=hard_negative, preconditions=pre or [],
                    original=original, raw=raw, note=note, extra=extra or {})
        self.cases.append(case)
        return case


def _hsn(v, code):
    for it in v["catalog"]:
        if code and code.startswith(it["item_code"]):
            return it["hsn"]
    return ""


def finalize(s: dict) -> dict:
    """Compute amounts. Printed values default to true values unless a defect overrides them later."""
    for ln in s["lines"]:
        if "amount" not in ln or ln.get("recompute", True):
            ln["amount"] = round(ln["quantity"] * ln["unit_price"], 2)
        ln.pop("recompute", None)
    charges = sum(c["amount"] for c in s["charges"])
    disc = s["discount"]["amount"] if s.get("discount") else 0.0
    net = round(sum(l["amount"] for l in s["lines"]) + charges - disc, 2)
    mode = s["tax_mode"]
    rate = float(s["rate"])
    if mode == "multi":
        by = {}
        for l in s["lines"]:
            by.setdefault(float(l["tax_rate"]), 0.0)
            by[float(l["tax_rate"])] += l["amount"]
        if charges or disc:
            top = max(by)
            by[top] += charges - disc
        s["tax_breakdown"] = [dict(rate=r, taxable=round(t, 2), tax=round(t * r / 100, 2)) for r, t in sorted(by.items())]
        tax = round(sum(b["tax"] for b in s["tax_breakdown"]), 2)
        s["rate"] = None
        sub, total = net, round(net + tax, 2)
    elif mode in ("zero", "reverse"):
        tax, sub, total = 0.0, net, net
        s["rate"] = 0.0
    elif mode == "inclusive":
        total = net
        tax = round(total - total / (1 + rate / 100), 2)
        sub = round(total - tax, 2)
    else:
        tax = round(net * rate / 100, 2)
        sub, total = net, round(net + tax, 2)
    s.update(subtotal=sub, tax_amount=tax, total=total)
    s.setdefault("printed_subtotal", net if mode != "inclusive" else total)
    s.setdefault("printed_tax", tax)
    s.setdefault("printed_rate", s["rate"] if s["rate"] is not None else 0)
    s.setdefault("printed_total", total)
    tpl_words = s["template"] in ("corporate", "gst_tax", "gst_einvoice", "gst_bilingual", "handwritten", "letterhead", "credit_note")
    if s["currency"] == "INR" and tpl_words and "amount_words" not in s:
        s["amount_words"] = amount_words(s["printed_total"], "INR")
    if s["template"] == "gst_einvoice" and "einvoice" not in s:
        attach_einvoice(s)
    return s


def attach_einvoice(s: dict, qr_override: dict | None = None, tamper=False):
    v = s["vendor"]
    try:
        _d = date.fromisoformat(s["invoice_date"])
        fy = f"{_d.year}-{(_d.year + 1) % 100:02d}" if _d.month >= 4 else f"{_d.year - 1}-{_d.year % 100:02d}"
    except ValueError:
        fy = "2026-27"
    irn = hashlib.sha256(f"{v['tax_id']}{fy}INV{s['invoice_number']}".encode()).hexdigest()
    payload = dict(SellerGstin=v["tax_id"], BuyerGstin=s["buyer"]["tax_id"], DocNo=s["invoice_number"], DocTyp="INV",
                   DocDt=date.fromisoformat(s["invoice_date"]).strftime("%d/%m/%Y") if len(s["invoice_date"]) == 10 and s["invoice_date"][:4].isdigit() else s["invoice_date"],
                   TotInvVal=s["printed_total"], ItemCnt=len(s["lines"]), MainHsnCode=s["lines"][0].get("hsn") or "", Irn=irn,
                   IrnDt=s["invoice_date"] + " 10:12:00")
    if qr_override:
        payload.update(qr_override)
    s["einvoice"] = dict(irn=irn, ack_no=str(int(irn[:12], 16))[:15], ack_date=s["invoice_date"], payload=payload,
                         token=einvoice_token(payload, tamper=tamper))
    return s


def gt_fields(s: dict) -> dict:
    """Ground truth = what is PRINTED (extraction target)."""
    hide = set(s["hide"])
    b = s["bank"] if "bank" not in hide else {}
    mode = s["tax_mode"]
    lines = []
    for l in s["lines"]:
        lines.append(dict(item_code=l.get("printed_code", l.get("item_code")) or None, description=l["description"],
                          quantity=None if "quantity" in l.get("hide", []) else l["quantity"], unit_price=l["unit_price"], amount=l["amount"]))
    return dict(
        document_type=s["doc_type"],
        vendor_name=None if "vendor_name" in hide else (s.get("printed_vendor_name") or s["vendor"]["legal_name"]),
        vendor_tax_id=None if "tax_id" in hide else (s.get("printed_tax_id") or s["vendor"]["tax_id"]),
        invoice_number=None if "invoice_number" in hide else (s.get("invoice_number") or None),
        invoice_date=None if "invoice_date" in hide else s.get("invoice_date"),
        due_date=s.get("due_date"), payment_terms=s.get("payment_terms"),
        po_number=None if "po_number" in hide else s.get("po_number"),
        currency=s["currency"], billing_period=s.get("billing_period"),
        line_items=lines, extra_charges=[dict(c) for c in s["charges"]],
        subtotal=None if ("subtotal" in hide or mode == "inclusive") else s["printed_subtotal"],
        tax_rate=None if ("tax" in hide or mode == "multi") else s["printed_rate"],
        tax_amount=None if "tax" in hide else s["printed_tax"],
        total=None if "total" in hide else s["printed_total"],
        amount_in_words=s.get("amount_words") if "total" not in hide else None,
        prices_include_tax=mode == "inclusive",
        bank={k: b.get(k) for k in ("account_holder", "account_number", "ifsc", "swift", "bank_name")},
    )


def truth(s: dict) -> dict:
    return dict(subtotal=s["subtotal"], tax_amount=s["tax_amount"], total=s["total"], vendor_id=s["vendor"]["vendor_id"],
                po_id=s.get("true_po") or s.get("po_number"), invoice_number=s.get("true_invoice_number") or s.get("invoice_number"))


def bad_gstin(g: str) -> str:
    good = g[14]
    alt = "0123456789ABCDEFGHIJKLMNOPQRSTUVWXYZ"
    return g[:14] + next(ch for ch in alt if ch != good and ch != gstin_checksum(g[:14]))


# OCR look-alikes of a GSTIN check character (digits and letters both occur in the check position)
LOOKALIKE_CHECK = {"0": "O", "O": "0", "D": "0", "Q": "0", "1": "I", "I": "1", "L": "1", "5": "S", "S": "5", "8": "B", "B": "8",
                   "2": "Z", "Z": "2", "6": "G", "G": "6", "U": "V", "V": "U"}


def lookalike_bad_gstin(g: str) -> str:
    """Invalid GSTIN whose wrong check character is an OCR look-alike of the right one (e.g. right 'D', printed '0'): a reader that
    misreads it back, or a look-alike repair, lands on the valid master GSTIN (test-v2 error analysis, t2-100)."""
    bad = LOOKALIKE_CHECK[g[14]]
    assert bad != g[14] and gstin_checksum(g[:14]) != bad
    return g[:14] + bad


def bad_iban(i: str) -> str:
    digits = list(i)
    digits[-1] = str((int(digits[-1]) + 3) % 10)
    return "".join(digits)


def foreign_iban(r: random.Random, cc="LT"):
    bban = "".join(str(r.randint(0, 9)) for _ in range(16))
    return f"{cc}{iban_check(cc, bban)}{bban}"


def lookalike_domain(dom: str, k: int) -> str:
    name, _, tld = dom.partition(".")
    opts = [name.replace("l", "1", 1) if "l" in name else name + "s",
            name.replace("o", "0", 1) if "o" in name else name[:-1] + name[-1] * 2,
            name.replace("m", "rn", 1) if "m" in name else name.replace("i", "l", 1) if "i" in name else name + "-in",
            name + "-billing", name[:3] + name[4:] if len(name) > 6 else name + "x"]
    return opts[k % len(opts)] + "." + tld


LOOKALIKE_MAP = str.maketrans({"0": "O", "1": "l", "5": "S", "8": "B"})


def lookalike_id(s: str, k: int = 2) -> str:
    """Replace up to k digits with OCR look-alike letters (0->O, 1->l, 5->S, 8->B)."""
    out, n = [], 0
    for ch in s:
        if ch in "0158" and n < k:
            out.append(ch.translate(LOOKALIKE_MAP))
            n += 1
        else:
            out.append(ch)
    return "".join(out)


__all__ = ["Gen", "FORMATS", "ALL_TEMPLATES", "SEEN", "gt_fields", "truth", "finalize", "attach_einvoice", "bad_gstin", "bad_iban",
           "foreign_iban", "lookalike_domain", "lookalike_id", "d"]
