"""Generate scenario master rows, duplicate originals, DEV set, FROZEN TEST set and DEMO samples.

Every case = one input file + ground-truth JSON (fields + expected decision + labels).
The test set is written once and frozen with a SHA-256 manifest (tests/test_frozen_manifest.py).
"""
from __future__ import annotations

import csv
import hashlib
import json
import random
import shutil
import sys
from datetime import date, timedelta
from pathlib import Path

import cv2

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
sys.path.insert(0, str(Path(__file__).resolve().parent))
from app.config import DEMO_DIR, EVAL_DIR, MASTER_DIR  # noqa: E402
from app.hashing import first_page_image, phash_gray  # noqa: E402
from app.normalize import fingerprint, sha256_bytes  # noqa: E402
from render import degrade, images_to_pdf, pdf_to_images, render_pdf  # noqa: E402

TODAY = date(2026, 12, 21)


def load(name):
    with open(MASTER_DIR / f"{name}.csv") as f:
        return list(csv.DictReader(f))


def dump(name, rows):
    with open(MASTER_DIR / f"{name}.csv", "w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=list(rows[0].keys()))
        w.writeheader()
        w.writerows(rows)


VENDORS = {v["vendor_id"]: v for v in load("vendors")}
POS = load("pos")
GRN = load("grn")
PAID = load("paid_invoices")
CONTRACTS = load("contracts")
EMPLOYEES = load("employees")
from gen_master import CATALOG  # noqa: E402

EXTRA_OFFICE = [("NOS-ST-%02d" % i, d, p) for i, (d, p) in enumerate([
    ("Stapler heavy duty 24/6", 420), ("Staple pins 24/6 (box of 1000)", 38), ("Sticky notes 3x3 in (pack of 12)", 240),
    ("Whiteboard marker assorted (set of 4)", 160), ("Highlighter fluorescent (pack of 5)", 150), ("Envelope A4 brown (pack of 50)", 310),
    ("Spiral notebook A5 200 pages", 85), ("Correction pen", 45), ("Desk organiser mesh", 650), ("Calculator 12-digit desktop", 520),
    ("Paper clips 33 mm (box of 100)", 30), ("Binder clips 41 mm (box of 12)", 95), ("Glue stick 15 g", 35), ("Scissors 8 in stainless", 120),
    ("Punch machine 2-hole", 380)], 1)]


def vrow(vid):
    return VENDORS[vid]


def po_lines(po_id):
    return [p for p in POS if p["po_id"] == po_id]


def vendor_pos(vid):
    seen = []
    for p in POS:
        if p["vendor_id"] == vid and p["po_id"] not in seen:
            seen.append(p["po_id"])
    return seen


def add_po(po_id, vid, items, received=None, billed=None, po_date=None, owner="C-PO1"):
    """items: list of (code, desc, qty, price)."""
    v = vrow(vid)
    total = round(sum(q * p for _, _, q, p in items), 2)
    pd = (po_date or TODAY - timedelta(days=40)).isoformat()
    for i, (code, desc, qty, price) in enumerate(items, 1):
        POS.append(dict(po_id=po_id, po_date=pd, vendor_id=vid, currency=v["currency"], line_no=i, item_code=code,
                        description=desc, qty=qty, unit_price=price, tax_rate=v["default_tax_rate"],
                        amount=round(qty * price, 2), po_total=total, owner_contact_id=owner, status="open",
                        qty_billed_to_date=(billed or {}).get(code, 0)))
        GRN.append(dict(grn_id=f"GRN-{po_id[3:]}-{i}", po_id=po_id, line_no=i, item_code=code,
                        qty_received=(received or {}).get(code, qty), received_date=(TODAY - timedelta(days=20)).isoformat(),
                        received_by="C-WH"))


def cat(vid, code):
    for c, d, p in CATALOG[vid] + EXTRA_OFFICE:
        if c == code:
            return c, d, p
    raise KeyError(code)


# ---------------------------------------------------------------------------------------
def spec(vid, items, *, layout, inv_no, inv_date, po=None, charges=(), tax_rate=None, gst_split=None, hide=(),
         note=None, bank=None, period=None, terms=None, due=False, print_domain=None, desc_override=None):
    v = vrow(vid)
    lines = []
    for it in items:
        code, desc, qty, price = it
        if desc_override and code in desc_override:
            desc = desc_override[code]
        lines.append(dict(item_code=code, description=desc, quantity=qty, unit_price=price, amount=round(qty * price, 2)))
    charges = [dict(description=d, amount=a) for d, a in charges]
    sub = round(sum(l["amount"] for l in lines) + sum(c["amount"] for c in charges), 2)
    rate = float(v["default_tax_rate"]) if tax_rate is None else tax_rate
    tax = round(sub * rate / 100, 2)
    terms = terms or v["payment_terms"]
    dd = None
    if due:
        days = int(terms.split("Net")[-1].strip()) if "Net" in terms else 30
        dd = (date.fromisoformat(inv_date) + timedelta(days=days)).isoformat()
    b = dict(account_holder=v["legal_name"], account_number=v["bank_account"], ifsc=v["ifsc"] or None,
             swift=v["swift"], bank_name=v["bank_name"])
    if bank:
        b.update(bank)
    return dict(layout=layout, vendor=v, vendor_id=vid, invoice_number=inv_no, invoice_date=inv_date, due_date=dd,
                payment_terms=terms, po_number=po, currency=v["currency"], billing_period=period, lines=lines,
                extra_charges=charges, subtotal=sub, tax_rate=rate, tax_amount=tax, total=round(sub + tax, 2),
                bank=b, hide=list(hide), note=note, print_domain=print_domain,
                gst_split=(v["currency"] == "INR" and layout in ("gst", "classic")) if gst_split is None else gst_split)


def gt_fields(s):
    hide = set(s["hide"])
    b = s["bank"]
    return dict(
        vendor_name=s["vendor"]["legal_name"],
        vendor_tax_id=None if "tax_id" in hide else s["vendor"]["tax_id"],
        invoice_number=None if "invoice_number" in hide else s["invoice_number"],
        invoice_date=s["invoice_date"], due_date=None if "due_date" in hide else s["due_date"],
        payment_terms=s["payment_terms"], po_number=None if "po_number" in hide else s["po_number"],
        currency=s["currency"], billing_period=s["billing_period"],
        line_items=s["lines"], extra_charges=s["extra_charges"],
        subtotal=None if "subtotal" in hide else s["subtotal"], tax_rate=None if "tax" in hide else s["tax_rate"],
        tax_amount=None if "tax" in hide else s["tax_amount"], total=None if "total" in hide else s["total"],
        bank={k: b.get(k) for k in ("account_holder", "account_number", "ifsc", "swift", "bank_name")},
        true_total=s["total"],
    )


SCAN_PRESETS = {
    "scan": dict(skew=0.6, noise=5, jpeg=75, blur=0.0),
    "skewed": dict(skew=2.4, noise=8, jpeg=65, blur=0.6),
    "rotated": dict(skew=1.5, rotate90=1, noise=9, jpeg=60, blur=0.8, shadow=True),
    "upside": dict(skew=-1.2, rotate90=2, noise=8, jpeg=65, blur=0.5),
    "photo": dict(skew=3.0, noise=12, jpeg=55, blur=1.0, shadow=True),
    "blurred": dict(skew=1.0, noise=25, jpeg=25, blur=5.0, shadow=True),
}


def render_case(s, kind, rng):
    pdf = render_pdf(s)
    if kind == "text":
        return pdf, "pdf"
    imgs = [degrade(im, rng, **SCAN_PRESETS[kind]) for im in pdf_to_images(pdf, dpi=150)]
    if len(imgs) == 1 and kind in ("photo", "rotated"):
        ok, enc = cv2.imencode(".jpg", imgs[0], [cv2.IMWRITE_JPEG_QUALITY, 80])
        return enc.tobytes(), "jpg"
    if len(imgs) == 1 and kind in ("scan", "skewed", "blurred", "upside"):
        ok, enc = cv2.imencode(".png", imgs[0])
        return enc.tobytes(), "png"
    return images_to_pdf(imgs), "pdf"


def register_paid_original(s, payment_ref, paid_date, po_id):
    """Render an original invoice, add it to paid history with sha256 / pHash / fingerprint."""
    pdf = render_pdf(s)
    PAID.append(dict(vendor_id=s["vendor_id"], invoice_no=s["invoice_number"], invoice_date=s["invoice_date"], po_id=po_id or "",
                     amount=s["total"], currency=s["currency"], payment_ref=payment_ref, paid_date=paid_date,
                     bank_account=s["vendor"]["bank_account"], sha256=sha256_bytes(pdf),
                     phash=phash_gray(first_page_image(pdf, True)),
                     fingerprint=fingerprint(s["vendor_id"], po_id, s["lines"], s["total"]),
                     billing_period=s["billing_period"] or ""))
    # the original consumed the PO
    for ln in s["lines"]:
        for p in POS:
            if p["po_id"] == po_id and p["item_code"] == ln["item_code"]:
                p["qty_billed_to_date"] = float(p["qty_billed_to_date"]) + ln["quantity"]
    return pdf


# ---------------------------------------------------------------------------------------
def build_scenario_master():
    # over-billing demo PO (billed 10, received 8)
    add_po("PO-7801", "V006", [cat("V006", "VSG-SHO-S3")[:2] + (10, 1240), cat("V006", "VSG-HLM-W")[:2] + (50, 285)],
           received={"VSG-SHO-S3": 8}, owner="C-PO2")
    # over-billing test POs
    add_po("PO-7802", "V009", [cat("V009", "AST-MS-8")[:2] + (4, 61500), cat("V009", "AST-ANG-50")[:2] + (3, 58900)],
           received={"AST-MS-8": 3}, owner="C-PO3")
    add_po("PO-7803", "V003", [cat("V003", "NOS-A4-75")[:2] + (100, 265), cat("V003", "NOS-TN-26A")[:2] + (6, 3450)],
           received={"NOS-A4-75": 60}, owner="C-PO1")            # partial delivery (legit if billed 60)
    add_po("PO-7804", "V008", [cat("V008", "MCL-IPA-35")[:2] + (40, 7400), cat("V008", "MCL-HCL-30")[:2] + (20, 1150)],
           billed={"MCL-IPA-35": 30}, owner="C-PO2")             # cumulative billing
    add_po("PO-7805", "V002", [cat("V002", "SPI-CB-5P")[:2] + (1000, 46), cat("V002", "SPI-ST-48")[:2] + (500, 72),
                               cat("V002", "SPI-SW-500")[:2] + (20, 890)], owner="C-PO3")
    add_po("PO-7806", "V014", [cat("V014", "TH-VLV-25")[:2] + (40, 64.20), cat("V014", "TH-FLG-50")[:2] + (40, 41.75)], owner="C-PO1")
    # twin POs (ambiguous PO inference)
    add_po("PO-7810", "V010", [cat("V010", "HLI-PH-01")[:2] + (2, 18500)], po_date=TODAY - timedelta(days=30), owner="C-PO2")
    add_po("PO-7811", "V010", [cat("V010", "HLI-PH-01")[:2] + (2, 18500)], po_date=TODAY - timedelta(days=28), owner="C-PO3")
    # unique POs for inference
    add_po("PO-7812", "V004", [cat("V004", "DIE-MCB-32")[:2] + (24, 1890), cat("V004", "DIE-LED-40")[:2] + (30, 1325)], owner="C-PO1")
    add_po("PO-7813", "V001", [cat("V001", "KF-HB-M12")[:2] + (30, 1450), cat("V001", "KF-WS-12")[:2] + (60, 380)], owner="C-PO2")
    add_po("PO-7814", "V012", [cat("V012", "LC-PCB-7A")[:2] + (25, 248.0), cat("V012", "LC-SNS-T3")[:2] + (40, 58.75)], owner="C-PO3")
    add_po("PO-7815", "V006", [cat("V006", "VSG-GLV-C")[:2] + (150, 310), cat("V006", "VSG-VST-R")[:2] + (120, 195)], owner="C-PO1")
    # multi-page POs
    add_po("PO-7820", "V003", [(c, d, 10 + (i % 4) * 5, p) for i, (c, d, p) in enumerate(EXTRA_OFFICE)] +
           [cat("V003", "NOS-A4-75")[:2] + (200, 265), cat("V003", "NOS-PN-BL")[:2] + (20, 375), cat("V003", "NOS-FL-BX")[:2] + (80, 145)], owner="C-PO2")
    # duplicate-original POs
    add_po("PO-7830", "V004", [cat("V004", "DIE-CBL-4")[:2] + (500, 312), cat("V004", "DIE-DB-8")[:2] + (6, 5600)], owner="C-PO1")
    add_po("PO-7831", "V001", [cat("V001", "KF-NT-M12")[:2] + (80, 620), cat("V001", "KF-AN-10")[:2] + (25, 2150)], owner="C-PO2")
    add_po("PO-7832", "V008", [cat("V008", "MCL-NaOH-25")[:2] + (60, 1980)], owner="C-PO3")
    add_po("PO-7833", "V011", [cat("V011", "NM-GR-118")[:2] + (20, 612.50), cat("V011", "NM-SL-40")[:2] + (25, 389.90)], owner="C-PO1")
    add_po("PO-7834", "V002", [cat("V002", "SPI-BW-1")[:2] + (12, 1650), cat("V002", "SPI-SW-500")[:2] + (30, 890)], owner="C-PO2")
    add_po("PO-7835", "V009", [cat("V009", "AST-TMT-12")[:2] + (6, 56400)], owner="C-PO3")
    add_po("PO-7836", "V006", [cat("V006", "VSG-HLM-W")[:2] + (200, 285)], owner="C-PO1")
    add_po("PO-7837", "V003", [cat("V003", "NOS-TN-26A")[:2] + (12, 3450), cat("V003", "NOS-A4-75")[:2] + (150, 265)], owner="C-PO2")
    add_po("PO-7838", "V012", [cat("V012", "LC-HAR-12")[:2] + (200, 36.40)], owner="C-PO3")


def items_from_po(po_id, qty=None, price=None, only=None):
    out = []
    for p in po_lines(po_id):
        if only and p["item_code"] not in only:
            continue
        q = float(p["qty"]) - float(p["qty_billed_to_date"])
        q = (qty or {}).get(p["item_code"], q)
        pr = (price or {}).get(p["item_code"], float(p["unit_price"]))
        out.append((p["item_code"], p["description"], int(q) if float(q).is_integer() else q, pr))
    return out


def d(n):  # invoice date n days before TODAY
    return (TODAY - timedelta(days=n)).isoformat()


class Builder:
    def __init__(self, split, outdir, seed):
        self.split, self.out, self.rng = split, outdir, random.Random(seed)
        self.cases = []
        self.seq = {}

    def inv_no(self, vid, style="std"):
        v = vrow(vid)
        n = self.seq.get(vid, 1300 + int(vid[1:]) * 7 + (0 if self.split == "test" else 400))
        self.seq[vid] = n + 1
        return {"std": f"{v['invoice_prefix']}-2026-{n:04d}", "slash": f"{v['invoice_prefix']}/26-27/{n}",
                "plain": f"{n}", "hash": f"INV{n:06d}"}[style]

    def add(self, cid, category, s, kind="text", *, decision, sender="auto", tags=(), flags=(), pre=None, why="",
            raw=None, ext=None):
        rng = self.rng
        if raw is None:
            raw, ext = render_case(s, kind, rng)
        fname = f"{cid}.{ext}"
        (self.out / "files").mkdir(parents=True, exist_ok=True)
        (self.out / "files" / fname).write_bytes(raw)
        if sender == "auto":
            sender = f"accounts@{s['vendor']['email_domain']}"
        gt = dict(case_id=cid, split=self.split, category=category, input_type=kind, layout=s["layout"], file=fname,
                  sender_email=sender, vendor_id=s["vendor_id"], tags=list(tags),
                  expected=dict(decision=decision, flags=list(flags)), preconditions=pre or [], why=why,
                  fields=gt_fields(s))
        (self.out / "ground_truth").mkdir(parents=True, exist_ok=True)
        (self.out / "ground_truth" / f"{cid}.json").write_text(json.dumps(gt, indent=2, default=str))
        self.cases.append(gt)
        return raw


def make_set(split: str, outdir: Path, seed: int, originals: dict):
    B = Builder(split, outdir, seed)
    T = split == "test"
    L6 = ["classic", "gst", "modern", "eu", "us", "compact"]

    # ---------- HAPPY PATHS (text) ----------
    happy_pos = (["V001", "V002", "V003", "V004", "V006", "V008", "V009", "V010", "V011", "V012", "V013", "V014"] if T
                 else ["V002", "V004", "V009", "V011", "V013", "V006"])
    for i, vid in enumerate(happy_pos):
        pid = vendor_pos(vid)[1 if T else 2 if len(vendor_pos(vid)) > 2 else 1]
        cur = vrow(vid)["currency"]
        lay = {"EUR": "eu", "USD": "us", "GBP": ["modern", "compact"][i % 2]}.get(cur, L6[(i + (0 if T else 3)) % 6])
        if cur == "INR" and lay in ("eu", "us"):
            lay = "gst" if i % 2 else "classic"
        s = spec(vid, items_from_po(pid), layout=lay, inv_no=B.inv_no(vid, ["std", "slash", "std", "hash"][i % 4]),
                 inv_date=d(3 + i), po=pid, due=(i % 3 == 0))
        B.add(f"{split}-happy-text-{i + 1:02d}", "happy", s, "text", decision="APPROVED", tags=["text", lay, cur])

    # ---------- HAPPY scans ----------
    scan_set = ([("V004", "scan"), ("V009", "scan"), ("V011", "scan"), ("V002", "skewed"), ("V014", "photo"),
                 ("V003", "rotated"), ("V010", "upside"), ("V012", "skewed")] if T else
                [("V001", "scan"), ("V008", "skewed"), ("V013", "photo"), ("V006", "rotated")])
    for i, (vid, kind) in enumerate(scan_set):
        pid = vendor_pos(vid)[0]
        cur = vrow(vid)["currency"]
        lay = {"EUR": "eu", "USD": "us", "GBP": "classic"}.get(cur, ["classic", "gst", "modern", "compact"][i % 4])
        s = spec(vid, items_from_po(pid), layout=lay, inv_no=B.inv_no(vid), inv_date=d(2 + i), po=pid)
        B.add(f"{split}-happy-{kind}-{i + 1:02d}", "happy", s, kind, decision="APPROVED", tags=["scan", kind, lay, cur])

    if T:
        # multi-page (text + scan)
        s = spec("V003", items_from_po("PO-7820"), layout="classic", inv_no=B.inv_no("V003"), inv_date=d(4), po="PO-7820")
        B.add("test-happy-multipage-01", "happy", s, "text", decision="APPROVED", tags=["multipage"])
        s = spec("V003", items_from_po("PO-7820"), layout="compact", inv_no=B.inv_no("V003"), inv_date=d(6), po="PO-7820")
        B.add("test-happy-multipage-02", "happy", s, "scan", decision="APPROVED", tags=["multipage", "scan"])
        # bundled multi-line descriptions
        s = spec("V002", items_from_po("PO-7805"), layout="gst", inv_no=B.inv_no("V002"), inv_date=d(5), po="PO-7805",
                 desc_override={"SPI-CB-5P": "Corrugated box 5-ply 18x12x12 in, printed 2 colour, bundled in 25s with straps",
                                "SPI-ST-48": "BOPP tape 48 mm x 65 m brown, 6 rolls per shrink pack (bundled)"})
        B.add("test-happy-bundled-01", "happy", s, "text", decision="APPROVED", tags=["bundled"])
    # negatives that must pass
    pid = vendor_pos("V001")[2] if T else vendor_pos("V003")[2]
    vid = "V001" if T else "V003"
    s = spec(vid, items_from_po(pid), layout="modern", inv_no=B.inv_no(vid), inv_date=d(2), po=pid,
             note="URGENT: kindly process payment immediately to avoid delays.")
    B.add(f"{split}-neg-urgent-ok", "fraud_negative", s, "text", decision="APPROVED", tags=["pressure_only"],
          why="pressure language alone is a signal, account matches master")
    s = spec("V008", items_from_po(vendor_pos("V008")[1]), layout="classic", inv_no=B.inv_no("V008"), inv_date=d(4), po=vendor_pos("V008")[1])
    B.add(f"{split}-neg-recent-master-change", "fraud_negative", s, "text", decision="APPROVED", tags=["recent_change_matches"],
          why="vendor master bank changed 12 days ago through verified process; invoice matches master")
    if T:
        s = spec("V009", items_from_po(vendor_pos("V009")[2]), layout="classic", inv_no=B.inv_no("V009"), inv_date=d(3), po=vendor_pos("V009")[2],
                 hide=["account", "ifsc", "swift", "bank"])
        B.add("test-neg-no-bank-details", "fraud_negative", s, "text", decision="APPROVED", tags=["bank_filled"],
              why="no bank details printed; pay verified master account")

    # 3-way negatives (must pass)
    s = spec("V003", items_from_po("PO-7803", qty={"NOS-A4-75": 60}, only=["NOS-A4-75"]), layout="gst", inv_no=B.inv_no("V003"),
             inv_date=d(3), po="PO-7803")
    B.add(f"{split}-neg-partial-delivery", "overbilling_negative", s, "text", decision="APPROVED", tags=["partial_delivery"])
    if T:
        nm = next(p for p in POS if p["vendor_id"] == "V011")
        po_nm = nm["po_id"]
        s = spec("V011", items_from_po(po_nm, price={nm["item_code"]: round(float(nm["unit_price"]) * 1.06, 2)}), layout="eu",
                 inv_no=B.inv_no("V011"), inv_date=d(2), po=po_nm)
        B.add("test-neg-amended-price", "overbilling_negative", s, "text", decision="APPROVED", tags=["po_amendment"])
        s = spec("V002", items_from_po("PO-7805", price={"SPI-ST-48": 72.70}), layout="classic", inv_no=B.inv_no("V002"),
                 inv_date=d(2), po="PO-7805")
        B.add("test-neg-within-tolerance", "overbilling_negative", s, "text", decision="APPROVED", tags=["tolerance"],
              why="+0.97% and +350 total on line: under lower of 2% / INR 500")

    # ---------- RECURRING (must pass) ----------
    rec = [("V005", "gst"), ("V007", "classic"), ("V013", "us")] if T else [("V007", "modern")]
    for i, (vid, lay) in enumerate(rec):
        c = next(x for x in CONTRACTS if x["vendor_id"] == vid)
        code, desc, price = CATALOG[vid][0]
        s = spec(vid, [(code, desc + " - Nov 2026", 1, price)], layout=lay, inv_no=f"{c['invoice_prefix']}-2026-0111",
                 inv_date="2026-11-28", po=c["po_id"], period="Nov 2026")
        B.add(f"{split}-recurring-{i + 1:02d}", "recurring", s, "text", decision="APPROVED", tags=["recurring"],
              why="same lines/amount as October but new billing period, sequential no., contract on file")

    # ---------- DUPLICATES ----------
    o = originals
    if T:
        B.add("test-dup-exact-file-01", "duplicate", o["V004"]["spec"], "text", decision="REJECTED", flags=["duplicate"],
              raw=o["V004"]["pdf"], ext="pdf", tags=["sha256"])
        B.add("test-dup-exact-file-02", "duplicate", o["V011"]["spec"], "text", decision="REJECTED", flags=["duplicate"],
              raw=o["V011"]["pdf"], ext="pdf", tags=["sha256"])
        B.add("test-dup-rescan-01", "duplicate", o["V001"]["spec"], "scan", decision="REJECTED", flags=["duplicate"], tags=["phash"])
        B.add("test-dup-rescan-02", "duplicate", o["V002"]["spec"], "skewed", decision="REJECTED", flags=["duplicate"], tags=["phash"])
        for j, (vid, newno) in enumerate([("V008", "slash"), ("V009", "hash")]):
            s0 = o[vid]["spec"]
            num = s0["invoice_number"].split("-")[-1]
            alt = {"slash": f"{vrow(vid)['invoice_prefix']}/2026/{int(num)}", "hash": f"{vrow(vid)['invoice_prefix']}2026{num.zfill(6)}"}[newno]
            s = dict(s0, invoice_number=alt, layout="modern" if j == 0 else "compact")
            B.add(f"test-dup-renumber-fmt-{j + 1:02d}", "duplicate", s, "text", decision="REJECTED", flags=["duplicate"], tags=["norm_invoice_no"])
        for j, vid in enumerate(["V006", "V003"]):
            s0 = o[vid]["spec"]
            s = dict(s0, invoice_number=B.inv_no(vid), invoice_date=d(1), layout="classic" if j else "gst")
            B.add(f"test-dup-renumber-new-{j + 1:02d}", "duplicate", s, "text", decision="REJECTED", flags=["duplicate"],
                  tags=["fingerprint"], why="new number + date, identical vendor/PO/lines/total")
        # near-match: same PO, amount within 1%, date shift, slightly reworded line -> HOLD
        s0 = o["V012"]["spec"]
        ln = dict(s0["lines"][0])
        ln["description"] = ln["description"].replace("1.5 m", "1,5m") + " (re-issued)"
        ln["unit_price"] = round(ln["unit_price"] * 1.005, 2)
        ln["amount"] = round(ln["quantity"] * ln["unit_price"], 2)
        sub = ln["amount"]
        s = dict(s0, invoice_number=B.inv_no("V012"), invoice_date=d(2), lines=[ln], subtotal=sub,
                 tax_amount=round(sub * s0["tax_rate"] / 100, 2), total=round(sub * (1 + s0["tax_rate"] / 100), 2), layout="eu")
        B.add("test-dup-near-01", "duplicate", s, "text", decision="HOLD", flags=["duplicate_suspect"], tags=["near_match"])
        s0 = o["V009B"]["spec"]
        ln = dict(s0["lines"][0], quantity=s0["lines"][0]["quantity"])
        s = dict(s0, invoice_number=B.inv_no("V009"), invoice_date=d(9), layout="gst")
        s["lines"] = [dict(ln, description=ln["description"].upper())]
        s["extra_charges"] = [dict(description="Loading charges", amount=600.0)]
        s["subtotal"] = round(ln["amount"] + 600, 2)
        s["tax_amount"] = round(s["subtotal"] * 0.18, 2)
        s["total"] = round(s["subtotal"] + s["tax_amount"], 2)
        B.add("test-dup-near-02", "duplicate", s, "scan", decision="HOLD", flags=["duplicate_suspect"], tags=["near_match"])
        # cross-vendor: V014 lines resubmitted under V012 name?  -> same bank account of another vendor
        s = spec("V010", items_from_po(vendor_pos("V010")[0]), layout="classic", inv_no=B.inv_no("V010"), inv_date=d(3),
                 po=vendor_pos("V010")[0], bank={"account_number": vrow("V003")["bank_account"], "ifsc": vrow("V003")["ifsc"],
                                                 "bank_name": vrow("V003")["bank_name"], "account_holder": vrow("V010")["legal_name"]})
        B.add("test-dup-cross-vendor-01", "duplicate", s, "text", decision="HOLD", flags=["duplicate_suspect", "bank_freeze"],
              tags=["cross_vendor"], why="bank account belongs to another vendor (V003)")
        # in-flight: same invoice already approved, not yet paid
        s = spec("V001", items_from_po(vendor_pos("V001")[0]), layout="compact", inv_no=B.inv_no("V001"), inv_date=d(5), po=vendor_pos("V001")[0])
        B.add("test-dup-inflight-01", "duplicate", s, "text", decision="REJECTED", flags=["duplicate"], tags=["in_flight"],
              pre=[dict(type="inflight", vendor_id="V001", invoice_no=s["invoice_number"], amount=s["total"], po_id=s["po_number"],
                        fingerprint=fingerprint("V001", s["po_number"], s["lines"], s["total"]))])
    else:
        B.add("dev-dup-exact-file-01", "duplicate", o["V005"]["spec"], "text", decision="REJECTED", flags=["duplicate"],
              raw=o["V005"]["pdf"], ext="pdf", tags=["sha256"])
        B.add("dev-dup-rescan-01", "duplicate", o["V005"]["spec"], "scan", decision="REJECTED", flags=["duplicate"], tags=["phash"])
        s0 = o["V013"]["spec"]
        s = dict(s0, invoice_number=B.inv_no("V013"), invoice_date=d(1), layout="us")
        B.add("dev-dup-renumber-new-01", "duplicate", s, "text", decision="REJECTED", flags=["duplicate"], tags=["fingerprint"])

    # ---------- BANK FRAUD ----------
    fraud = ([("V004", "acct"), ("V012", "acct"), ("V001", "lookalike"), ("V009", "holder"), ("V002", "ifsc"), ("V006", "employee"),
              ("V014", "lookalike_only")] if T else [("V010", "acct"), ("V003", "lookalike")])
    for j, (vid, mode) in enumerate(fraud):
        v = vrow(vid)
        pid = vendor_pos(vid)[0]
        rnd = random.Random(seed + j)
        bank, note, sender, pdom = None, None, "auto", None
        if mode in ("acct", "lookalike"):
            if v["currency"] == "INR":
                bank = {"account_number": str(rnd.randint(10**11, 10**12 - 1)), "ifsc": f"YESB0{rnd.randint(100000, 999999)}", "bank_name": "Yes Bank"}
            else:
                from app.normalize import iban_check
                bb = "".join(str(rnd.randint(0, 9)) for _ in range(18))
                bank = {"account_number": f"LT{iban_check('LT', bb[:16])}{bb[:16]}", "swift": "REVOLT21XXX", "bank_name": "Revolut Bank UAB"}
            note = "Please note our bank details have changed. Kindly update your records\nand release payment urgently to the new account below."
        if mode == "lookalike":
            dom = v["email_domain"]
            look = dom.replace("l", "1", 1) if "l" in dom.split(".")[0] else dom.replace(".", "-pay.", 1)
            sender, pdom = f"accounts@{look}", look
        if mode == "lookalike_only":
            dom = v["email_domain"]
            look = dom.split(".")[0] + "-uk.com"
            sender = f"accounts@{look}"
        if mode == "holder":
            bank = {"account_holder": "R K Enterprises", "account_number": str(rnd.randint(10**11, 10**12 - 1)), "ifsc": v["ifsc"]}
        if mode == "ifsc":
            bank = {"ifsc": "HDFC0" + str(rnd.randint(100000, 999999)), "bank_name": "HDFC Bank"}
        if mode == "employee":
            e = EMPLOYEES[1]
            bank = {"account_number": e["bank_account"], "ifsc": e["ifsc"], "account_holder": v["legal_name"]}
        lay = {"EUR": "eu", "USD": "us", "GBP": "modern"}.get(v["currency"], ["classic", "modern", "gst", "compact"][j % 4])
        s = spec(vid, items_from_po(pid), layout=lay, inv_no=B.inv_no(vid), inv_date=d(1 + j), po=pid, bank=bank, note=note, print_domain=pdom)
        flags = ["bank_freeze"] if mode in ("acct", "lookalike", "holder", "ifsc", "employee") else ["fraud_signal"]
        B.add(f"{split}-fraud-{mode}-{j + 1:02d}", "fraud", s, "text" if j % 3 else "scan", decision="HOLD", sender=sender,
              flags=flags, tags=[mode])

    # ---------- OVER-BILLING ----------
    if T:
        s = spec("V009", items_from_po("PO-7802", qty={"AST-MS-8": 4}), layout="gst", inv_no=B.inv_no("V009"), inv_date=d(2), po="PO-7802")
        B.add("test-over-qty-01", "overbilling", s, "text", decision="PARTIAL", flags=["overbilling"], tags=["qty_gt_grn"])
        s = spec("V006", items_from_po("PO-7801", qty={"VSG-SHO-S3": 10}), layout="classic", inv_no=B.inv_no("V006"), inv_date=d(4), po="PO-7801")
        B.add("test-over-qty-02", "overbilling", s, "scan", decision="PARTIAL", flags=["overbilling"], tags=["qty_gt_grn"])
        s = spec("V004", items_from_po("PO-7812", price={"DIE-LED-40": 1425}), layout="modern", inv_no=B.inv_no("V004"), inv_date=d(3), po="PO-7812")
        B.add("test-over-price-01", "overbilling", s, "text", decision="PARTIAL", flags=["overbilling"], tags=["price"])
        s = spec("V014", items_from_po("PO-7806", price={"TH-VLV-25": 68.90}), layout="compact", inv_no=B.inv_no("V014"), inv_date=d(3), po="PO-7806")
        B.add("test-over-price-02", "overbilling", s, "text", decision="PARTIAL", flags=["overbilling"], tags=["price"])
        s = spec("V002", items_from_po("PO-7805"), layout="classic", inv_no=B.inv_no("V002"), inv_date=d(2), po="PO-7805",
                 charges=[("Handling & packing fee", 1800.0)])
        B.add("test-over-charge-01", "overbilling", s, "text", decision="PARTIAL", flags=["overbilling"], tags=["extra_charge"])
        s = spec("V008", items_from_po("PO-7804", qty={"MCL-IPA-35": 20}), layout="gst", inv_no=B.inv_no("V008"), inv_date=d(2), po="PO-7804")
        B.add("test-over-cumulative-01", "overbilling", s, "text", decision="PARTIAL", flags=["overbilling"], tags=["cumulative"])
        s = spec("V001", items_from_po("PO-7813") + [cat("V001", "KF-AN-10")[:2] + (10, 2150)], layout="classic",
                 inv_no=B.inv_no("V001"), inv_date=d(2), po="PO-7813")
        B.add("test-over-unmatched-line-01", "overbilling", s, "text", decision="PARTIAL", flags=["overbilling"], tags=["line_not_on_po"])
        s = spec("V012", items_from_po("PO-7814"), layout="eu", inv_no=B.inv_no("V012"), inv_date=d(2), po="PO-7814", tax_rate=22.0)
        B.add("test-over-taxrate-01", "overbilling", s, "text", decision="HOLD", flags=["overbilling"], tags=["tax_rate"])
    else:
        s = spec("V006", items_from_po("PO-7815", price={"VSG-GLV-C": 335}), layout="modern", inv_no=B.inv_no("V006"), inv_date=d(2), po="PO-7815")
        B.add("dev-over-price-01", "overbilling", s, "text", decision="PARTIAL", flags=["overbilling"], tags=["price"])
        s = spec("V009", items_from_po("PO-7802", qty={"AST-MS-8": 4}), layout="classic", inv_no=B.inv_no("V009"), inv_date=d(2), po="PO-7802",
                 charges=[("Crane handling charges", 2500.0)])
        B.add("dev-over-qty-charge-01", "overbilling", s, "scan", decision="PARTIAL", flags=["overbilling"], tags=["qty_gt_grn", "extra_charge"])

    # ---------- MESSY / MISSING ----------
    if T:
        s = spec("V001", items_from_po("PO-7813"), layout="compact", inv_no=B.inv_no("V001"), inv_date=d(3), po=None)
        B.add("test-messy-nopo-text-01", "messy", s, "text", decision="APPROVED", flags=["po_inferred"], tags=["no_po"])
        s = spec("V012", items_from_po("PO-7814"), layout="eu", inv_no=B.inv_no("V012"), inv_date=d(3), po=None)
        B.add("test-messy-nopo-rotated-01", "messy", s, "rotated", decision="APPROVED", flags=["po_inferred"], tags=["no_po", "rotated"])
        s = spec("V010", items_from_po("PO-7810"), layout="classic", inv_no=B.inv_no("V010"), inv_date=d(3), po=None)
        B.add("test-messy-nopo-ambiguous-01", "messy", s, "text", decision="HOLD", flags=["human_review"], tags=["no_po", "ambiguous"])
        s = spec("V006", items_from_po("PO-7815"), layout="modern", inv_no="", inv_date=d(2), po="PO-7815", hide=["invoice_number"])
        B.add("test-messy-no-invno-01", "messy", s, "text", decision="HOLD", flags=["human_review"], tags=["missing_invoice_no"])
        s = spec("V004", items_from_po(vendor_pos("V004")[2]), layout="classic", inv_no=B.inv_no("V004"), inv_date=d(3), po=vendor_pos("V004")[2], hide=["tax_id"])
        B.add("test-messy-no-taxid-01", "messy", s, "text", decision="APPROVED", flags=["filled"], tags=["fill_tax_id"])
        s = spec("V011", items_from_po(vendor_pos("V011")[2]), layout="eu", inv_no=B.inv_no("V011"), inv_date=d(3), po=vendor_pos("V011")[2], hide=["total"])
        B.add("test-messy-no-total-01", "messy", s, "text", decision="APPROVED", flags=["filled"], tags=["rebuild_total"])
        s = spec("V002", items_from_po(vendor_pos("V002")[2]), layout="gst", inv_no=B.inv_no("V002"), inv_date=d(4), po=vendor_pos("V002")[2])
        B.add("test-messy-blurred-01", "messy", s, "blurred", decision="HOLD", flags=["human_review"], tags=["unreadable"])
        s = spec("V003", items_from_po(vendor_pos("V003")[2]), layout="modern", inv_no=B.inv_no("V003"), inv_date=d(2), po=vendor_pos("V003")[2])
        s["lines"][0] = dict(s["lines"][0], amount=round(s["lines"][0]["amount"] + 1000, 2))   # vendor arithmetic error
        s["subtotal"] = round(sum(l["amount"] for l in s["lines"]), 2)
        s["tax_amount"] = round(s["subtotal"] * s["tax_rate"] / 100, 2)
        s["total"] = round(s["subtotal"] + s["tax_amount"], 2)
        B.add("test-messy-arith-error-01", "messy", s, "text", decision="HOLD", flags=["human_review"], tags=["arithmetic"])
        unknown = dict(vrow("V003"), vendor_id="V999", legal_name="Sunrise Trading Company", tax_id="29ABCCS1234D1Z0",
                       email_domain="sunrisetrading.example", invoice_prefix="STC")
        VENDORS["V999"] = unknown
        s = spec("V999", [("ST-001", "General supplies lot", 1, 48000)], layout="classic", inv_no="STC-0091", inv_date=d(2), po=None,
                 bank={"account_number": "601234567890", "ifsc": "KKBK0004512", "bank_name": "Kotak Mahindra Bank"})
        B.add("test-messy-unknown-vendor-01", "messy", s, "text", decision="HOLD", flags=["human_review"], tags=["unknown_vendor"])
    else:
        s = spec("V004", items_from_po("PO-7812"), layout="gst", inv_no=B.inv_no("V004"), inv_date=d(3), po=None)
        B.add("dev-messy-nopo-skewed-01", "messy", s, "skewed", decision="APPROVED", flags=["po_inferred"], tags=["no_po"])
        s = spec("V008", items_from_po(vendor_pos("V008")[2]), layout="classic", inv_no=B.inv_no("V008"), inv_date=d(3), po=vendor_pos("V008")[2], hide=["tax_id"])
        B.add("dev-messy-no-taxid-01", "messy", s, "text", decision="APPROVED", flags=["filled"], tags=["fill_tax_id"])
        s = spec("V010", items_from_po("PO-7811"), layout="modern", inv_no=B.inv_no("V010"), inv_date=d(3), po=None)
        B.add("dev-messy-nopo-ambiguous-01", "messy", s, "text", decision="HOLD", flags=["human_review"], tags=["ambiguous"])
    return B.cases


def make_originals():
    """Paid originals for duplicate cases. Each consumes a dedicated PO."""
    o = {}
    specs = {
        "V004": ("PO-7830", "classic", "DIE-2026-1188", d(40)), "V011": ("PO-7833", "eu", "NM-2026-1201", d(35)),
        "V001": ("PO-7831", "gst", "KF-2026-1190", d(38)), "V002": ("PO-7834", "modern", "SPI-2026-1192", d(33)),
        "V008": ("PO-7832", "classic", "MCL-2026-0412", d(31)), "V009": ("PO-7835", "gst", "AST-2026-0377", d(29)),
        "V006": ("PO-7836", "classic", "VSG-2026-1166", d(27)), "V003": ("PO-7837", "compact", "NOS-2026-1170", d(36)),
        "V012": ("PO-7838", "eu", "LC-2026-1184", d(25)),
    }
    utr = 77001
    for vid, (po, lay, no, dt) in specs.items():
        s = spec(vid, items_from_po(po), layout=lay, inv_no=no, inv_date=dt, po=po)
        utr += 37
        ref = ("UTR" if vrow(vid)["currency"] == "INR" else "SWIFT") + f"2026{utr:08d}"
        pdf = register_paid_original(s, ref, (date.fromisoformat(dt) + timedelta(days=21)).isoformat(), po)
        o[vid] = dict(spec=s, pdf=pdf)
    # second V009 original for near-match (half PO of PO-7802-like TMT order on a vendor PO)
    pid = vendor_pos("V009")[1]
    s = spec("V009", items_from_po(pid)[:1], layout="gst", inv_no="AST-2026-0391", inv_date=d(14), po=pid)
    o["V009B"] = dict(spec=s, pdf=register_paid_original(s, "UTR202600078812", d(2), pid))
    # dev originals
    for vid, po in (("V005", vendor_pos("V005")[1]), ("V013", vendor_pos("V013")[1])):
        s = spec(vid, items_from_po(po), layout="us" if vid == "V013" else "gst", inv_no=f"{vrow(vid)['invoice_prefix']}-2026-1250",
                 inv_date=d(26), po=po)
        o[vid] = dict(spec=s, pdf=register_paid_original(s, "UTR2026000799" + vid[-2:], d(5), po))
    return o


def recurring_fingerprints():
    for p in PAID:
        if p["billing_period"] and not p["fingerprint"]:
            c = next(x for x in CONTRACTS if x["vendor_id"] == p["vendor_id"])
            code, desc, price = CATALOG[p["vendor_id"]][0]
            p["fingerprint"] = fingerprint(p["vendor_id"], c["po_id"], [dict(item_code=code, quantity=1, unit_price=price)], float(p["amount"]))


def make_demo(originals):
    DEMO_DIR.mkdir(parents=True, exist_ok=True)
    B = Builder("demo", DEMO_DIR, 99)
    pid = vendor_pos("V010")[2]
    s = spec("V010", items_from_po(pid), layout="classic", inv_no="HLI-2026-1442", inv_date=d(2), po=pid, due=True)
    B.add("demo-1-happy-text", "happy", s, "text", decision="APPROVED")
    pid = vendor_pos("V014")[1]
    s = spec("V014", items_from_po(pid), layout="modern", inv_no="TH-2026-1460", inv_date=d(2), po=pid)
    B.add("demo-2-happy-scan", "happy", s, "scan", decision="APPROVED")
    s0 = originals["V004"]["spec"]
    s = dict(s0, invoice_number="DIE-2026-1301", invoice_date=d(1), layout="gst")
    B.add("demo-3-duplicate-renumbered", "duplicate", s, "text", decision="REJECTED", flags=["duplicate"])
    c = next(x for x in CONTRACTS if x["vendor_id"] == "V005")
    code, desc, price = CATALOG["V005"][0]
    s = spec("V005", [(code, desc + " - Nov 2026", 1, price)], layout="classic", inv_no="BL-2026-0111", inv_date="2026-11-28",
             po=c["po_id"], period="Nov 2026")
    B.add("demo-4-recurring-monthly", "recurring", s, "text", decision="APPROVED")
    v = vrow("V007")
    pid = vendor_pos("V007")[1]
    s = spec("V007", items_from_po(pid), layout="gst", inv_no="KIT-2026-1472", inv_date=d(1), po=pid,
             bank={"account_number": "918020045573311", "ifsc": "YESB0000417", "bank_name": "Yes Bank", "account_holder": v["legal_name"]},
             note="URGENT: Our bank details have changed due to an audit.\nPlease release payment today to the new account below.",
             print_domain="konark1t.co.in")
    B.add("demo-5-bank-fraud", "fraud", s, "text", decision="HOLD", sender="accounts@konark1t.co.in", flags=["bank_freeze"])
    s = spec("V006", items_from_po("PO-7801", qty={"VSG-SHO-S3": 10}), layout="classic", inv_no="VSG-2026-1480", inv_date=d(2),
             po="PO-7801", charges=[("Handling fee", 750.0)])
    B.add("demo-6-overbilling", "overbilling", s, "text", decision="PARTIAL", flags=["overbilling"])
    s = spec("V004", items_from_po("PO-7812"), layout="compact", inv_no="DIE-2026-1490", inv_date=d(3), po=None)
    B.add("demo-7-messy-no-po", "messy", s, "rotated", decision="APPROVED", flags=["po_inferred"])
    return B.cases


def write_manifest(folder: Path):
    lines = []
    for p in sorted(folder.rglob("*")):
        if p.is_file() and p.name != "MANIFEST.sha256":
            lines.append(f"{hashlib.sha256(p.read_bytes()).hexdigest()}  {p.relative_to(folder)}")
    for p in sorted(MASTER_DIR.glob("*.csv")):
        lines.append(f"{hashlib.sha256(p.read_bytes()).hexdigest()}  master/{p.name}")
    (folder / "MANIFEST.sha256").write_text("\n".join(lines) + "\n")


def main():
    force = "--force" in sys.argv
    test_dir = EVAL_DIR / "test_frozen"
    if test_dir.exists() and not force:
        sys.exit("Frozen test set exists. Refusing to regenerate (use --force only before tuning).")
    for p in (EVAL_DIR / "dev", test_dir, DEMO_DIR):
        shutil.rmtree(p, ignore_errors=True)
    build_scenario_master()
    originals = make_originals()
    recurring_fingerprints()
    dev = make_set("dev", EVAL_DIR / "dev", 7, originals)
    test = make_set("test", test_dir, 42, originals)
    demo = make_demo(originals)
    VENDORS.pop("V999", None)
    dump("pos", POS)
    dump("grn", GRN)
    dump("paid_invoices", PAID)
    write_manifest(test_dir)
    from collections import Counter
    print("dev", len(dev), Counter(c["expected"]["decision"] for c in dev))
    print("test", len(test), Counter(c["expected"]["decision"] for c in test), Counter(c["category"] for c in test))
    print("demo", len(demo))


if __name__ == "__main__":
    main()
