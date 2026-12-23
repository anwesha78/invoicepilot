"""Build everything: master data, DEV (~80, seen templates only), FROZEN TEST (~250), DEMO (separate), manifest, datasheet.

    python data/generator/build.py            # refuses if the frozen test set exists
    python data/generator/build.py --force    # only before any tuning
"""
from __future__ import annotations

import csv
import hashlib
import json
import shutil
import sys
import zlib
from collections import Counter
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent.parent
sys.path[:0] = [str(HERE), str(ROOT)]

import cv2  # noqa: E402
import fitz  # noqa: E402
import numpy as np  # noqa: E402

import degrade as D  # noqa: E402
import scenarios as S  # noqa: E402
from cases import Gen, gt_fields, truth  # noqa: E402
from master import TODAY, _name_key, vendor_pool  # noqa: E402
from templates import ALL_TEMPLATES, SEEN, T, UNSEEN, fmt_date, fmt_num, irp_public_pem, render  # noqa: E402

from app.hashing import first_page_image, phash_gray  # noqa: E402

DATA = ROOT / "data"
MASTER = DATA / "master"
EVAL = DATA / "eval"
DEMO = DATA / "demo"

TEST_COUNTS = dict(
    happy=24, clean_scans=10,
    d1=dict(exact=4, rescan=4, renumber_fmt=4, renumber_new=3, near=3, vendor_record=2, same_day=3, recurring=4, same_amount_other_vendor=3, split_po=3),
    d2=dict(changed=5, lookalike=4, holder=3, country=3, pressure_change=3, reused=3, verified_change=4, urgent_ok=4, no_bank=2),
    d3=dict(qty_over=5, price_up=5, cumulative=3, fee=4, tax_rate=3, cancel_out=2, tolerance=4, partial_ok=3, amendment=3),
    d4=dict(rotated=4, blurry=4, photo=4, lowres=4, nopo_unique=4, nopo_two=3, total_rebuild=3),
    combined=dict(dup_bank=3, typo_over=3, credit_note=3, currency=3, unknown_vendor=3),
    defects={"5a": 10, "5b": 8, "5c": 8, "5d": 8, "5e": 6, "5f": 5, "5g": 5, "5h": 5, "5i": 6, "5j": 6, "5k": 5, "5l": 5, "5m": 6},
)
DEV_COUNTS = dict(
    happy=10, clean_scans=3,
    d1=dict(exact=1, rescan=2, renumber_fmt=2, renumber_new=1, near=1, vendor_record=1, same_day=1, recurring=2, same_amount_other_vendor=1, split_po=1),
    d2=dict(changed=2, lookalike=1, holder=1, country=1, pressure_change=1, reused=1, verified_change=2, urgent_ok=1, no_bank=1),
    d3=dict(qty_over=2, price_up=1, cumulative=1, fee=1, tax_rate=1, cancel_out=1, tolerance=1, partial_ok=1, amendment=1),
    d4=dict(rotated=2, blurry=2, photo=1, lowres=1, nopo_unique=1, nopo_two=1, total_rebuild=1),
    combined=dict(dup_bank=1, typo_over=1, credit_note=1, currency=1, unknown_vendor=1),
    defects={"5a": 3, "5b": 3, "5c": 2, "5d": 2, "5e": 2, "5f": 1, "5g": 1, "5h": 2, "5i": 2, "5j": 2, "5k": 1, "5l": 2, "5m": 2},
)


def seed_of(s: str) -> int:
    return zlib.crc32(s.encode())


class Renderer:
    def born(self, spec: dict) -> bytes:
        return render(spec)

    def born_with_phash(self, spec: dict):
        pdf = render(spec)
        return pdf, phash_gray(first_page_image(pdf, True))


def img_pdf(imgs: list[np.ndarray], q=80) -> bytes:
    doc = fitz.open()
    for img in imgs:
        ok, enc = cv2.imencode(".jpg", img, [cv2.IMWRITE_JPEG_QUALITY, q])
        h, w = img.shape[:2]
        page = doc.new_page(width=w * 72 / 200, height=h * 72 / 200)
        page.insert_image(page.rect, stream=enc.tobytes())
    return doc.tobytes(garbage=3, deflate=True)


def enc(img, ext, q=78) -> bytes:
    if ext == "png":
        return cv2.imencode(".png", img, [cv2.IMWRITE_PNG_COMPRESSION, 9])[1].tobytes()
    return cv2.imencode(".jpg", img, [cv2.IMWRITE_JPEG_QUALITY, q])[1].tobytes()


def field_text(spec, field) -> str | None:
    tpl = T[spec["template"]]
    ns, ds = tpl["num"], tpl["date"]
    if field == "total":
        return fmt_num(spec["printed_total"], ns)
    if field == "invoice_date":
        return fmt_date(spec["invoice_date"], ds)
    if field == "invoice_number":
        return spec.get("invoice_number")
    if field == "line_description":
        return spec["lines"][0]["description"] if spec.get("lines") else None
    return None


def crop_fraction(pdf: bytes, spec: dict, kind: str) -> float:
    """crop_amounts: cut the right side just left of every printed money figure (each line amount, the subtotal and the total), so no
    amount the vendor billed is left on the page. crop_margin: cut only blank right margin (pass-case: nothing printed is lost)."""
    doc = fitz.open(stream=pdf, filetype="pdf")
    width = doc[0].rect.width
    if kind == "crop_margin":
        right = max(w[2] for pg in doc for w in pg.get_text("words"))
        return (width - right) * 0.45 / width
    ns = T[spec["template"]]["num"]
    figs = [spec.get("printed_total"), spec.get("printed_subtotal")] + [ln.get("amount") for ln in spec.get("lines") or []]
    xs = [r.x0 for v in figs if v for pg in doc for r in pg.search_for(fmt_num(v, ns))]
    if not xs:
        raise ValueError("crop_amounts: no printed amount located")
    return 1 - (min(xs) - 3) / width


def produce(case: dict, R: Renderer) -> tuple[bytes, str]:
    spec, fmt, dmg = case["spec"], case["format"], case["damage"]
    sd = seed_of(case["case_id"])
    if case.get("raw") is not None:
        return case["raw"], "pdf"
    if fmt == "landscape":
        spec["landscape"] = True
    pdf = R.born(spec)
    if fmt == "two_in_one":
        a = fitz.open(stream=pdf, filetype="pdf")
        b = fitz.open(stream=R.born(case["extra"]["second_spec"]), filetype="pdf")
        a.insert_pdf(b)
        return a.tobytes(), "pdf"
    if fmt == "password":
        doc = fitz.open(stream=pdf, filetype="pdf")
        return doc.tobytes(encryption=fitz.PDF_ENCRYPT_AES_256, user_pw="vendor@123", owner_pw="vendor-owner"), "pdf"
    if fmt == "corrupt":
        return pdf[: int(len(pdf) * 0.45)] + b"\x00\x13garbage-trailer", "pdf"
    if fmt in ("born_digital", "landscape") and not dmg:
        return pdf, "pdf"
    if fmt == "born_digital" and dmg and dmg.get("kind") in ("stamp", "handwritten_correction", "handwritten_note"):
        return pdf, "pdf"
    dpi = {"scan300": 300, "scan150": 150, "photo": 200}.get(fmt, 200)
    imgs = D.pdf_to_images(pdf, dpi)
    # localised damage on page with the field (last page for totals)
    if dmg:
        k = dmg.get("kind")
        if k in ("blur", "stain", "fade_field"):
            t = field_text(spec, dmg.get("field"))
            pg = -1 if dmg.get("field") == "total" else 0
            box = D.locate(pdf, t, dpi, pg) if t else None
            if box:
                if k == "blur":
                    imgs[pg] = D.blur_region(imgs[pg], box, 31 if dpi >= 300 else 17)
                elif k == "stain":
                    imgs[pg] = D.stain_region(imgs[pg], box, sd)
            case["damage"]["box_px"] = list(box) if box else None
        if k == "crop":
            imgs = [D.crop_right(im, 0.16) for im in imgs]
        if k in ("crop_amounts", "crop_margin"):     # added after the test-v2 error analysis: crop placed by where the text actually is
            frac = crop_fraction(pdf, spec, k)
            imgs = [D.crop_right(im, frac) for im in imgs]
            case["damage"]["crop_frac"] = round(frac, 4)
    out = []
    for i, im in enumerate(imgs):
        if fmt in ("scan300", "landscape", "jpg", "png", "blankpage") or (dmg and fmt == "scan300"):
            im = D.augment(im, "fade" if dmg.get("kind") == "fade" else "scan", sd + i)
            im = D.rotate(im, (sd % 13 - 6) / 10.0)
        elif fmt == "scan150":
            im = D.augment(im, "lowres", sd + i)
            im = D.rotate(im, (sd % 17 - 8) / 8.0)
        elif fmt == "photo":
            im = D.photo(D.augment(im, "scan", sd + i), sd + i)
        elif fmt in ("rot90", "rot180"):
            im = D.augment(im, "scan", sd + i)
            im = D.rot90(D.rotate(im, (sd % 9 - 4) / 2.0), 2 if fmt == "rot180" else (1 if sd % 2 else 3))
        elif fmt in ("blur_heavy", "blur_mild"):
            im = D.augment(im, "scan", sd + i)
            k = 9 if fmt == "blur_heavy" else 3
            im = cv2.GaussianBlur(im, (k * 2 + 1, k * 2 + 1), k * (1.6 if fmt == "blur_heavy" else 0.7))
            if fmt == "blur_heavy":
                im = cv2.resize(cv2.resize(im, None, fx=0.35, fy=0.35), (im.shape[1], im.shape[0]))
        out.append(im)
        if fmt == "blankpage" and i == 0:
            out.append(D.blank_page_like(im))
    if fmt == "blankpage" and len(out) == 1:
        out.append(D.blank_page_like(out[0]))
    multi = len(out) > 1
    if fmt in ("scan300", "blankpage", "landscape") or multi:
        return img_pdf(out, 75 if fmt != "scan300" else 82), "pdf"
    if fmt in ("png",):
        return enc(out[0], "png"), "png"
    if fmt in ("rot180",):
        return img_pdf(out, 78), "pdf"
    return enc(out[0], "jpg", 60 if fmt == "scan150" else 78), "jpg"


def write_case(case: dict, folder: Path, R: Renderer, templates_seen: set):
    raw, ext = produce(case, R)
    (folder / "files").mkdir(parents=True, exist_ok=True)
    (folder / "ground_truth").mkdir(parents=True, exist_ok=True)
    fname = f"{case['case_id']}.{ext}"
    (folder / "files" / fname).write_bytes(raw)
    s = case["spec"]
    sender = s.get("sender")
    if sender == "auto":
        sender = f"accounts@{s['vendor']['email_domain']}"
    gt = dict(case_id=case["case_id"], split=case["split"], scenario=case["scenario"], template=s["template"],
              template_seen=s["template"] in templates_seen, format=case["format"], file=fname, file_type=ext, currency=s["currency"],
              vendor_id=s["vendor"]["vendor_id"], sender_email=sender, defences=case["defences"], defects=case["defects"],
              hard_negative=case["hard_negative"], expected=case["expected"], fields=gt_fields(s), truth=truth(s),
              preconditions=case["preconditions"], damage=case["damage"], note=case["note"], extra={k: v for k, v in case["extra"].items() if k != "second_spec"},
              original=({k: case["original"][k] for k in ("invoice_no", "payment_ref", "paid_date", "amount", "vendor_id")} if case.get("original") else None))
    if case["format"] == "two_in_one":
        gt["children_fields"] = [gt_fields(s), gt_fields(case["extra"]["second_spec"])]
    (folder / "ground_truth" / f"{case['case_id']}.json").write_text(json.dumps(gt, indent=1, default=str))
    return gt


def run_split(name, vendors, templates, counts, po_base, seed, employees, used):
    g = Gen(name, seed, vendors, templates, po_base)
    g.employees, g.vendor_updates, g.used_names = employees, [], used
    R = Renderer()
    g.reserve_bank_change_vendors(counts["d2"].get("verified_change", 0))
    S.happy(g, counts["happy"], R)
    S.clean_scans(g, counts["clean_scans"], R)
    S.d1(g, counts["d1"], R)
    S.d2(g, counts["d2"], R)
    S.d3(g, counts["d3"], R)
    S.d4(g, counts["d4"], R)
    S.combined(g, counts["combined"], R)
    S.defects(g, counts["defects"], R)
    return g


def demo_split(vendors, employees, used):
    g = Gen("demo", 333, vendors, [t for t in ALL_TEMPLATES if t != "freelancer"], 90000)
    g.employees, g.vendor_updates, g.used_names = employees, [], used
    R = Renderer()
    S.happy(g, 2, R)
    g.cases[0]["format"], g.cases[1]["format"] = "born_digital", "scan300"
    S.d1(g, dict(recurring=1, renumber_new=1, rescan=1, near=1), R)
    S.d2(g, dict(pressure_change=1, lookalike=1, reused=1), R)
    S.d3(g, dict(qty_over=1, fee=1, price_up=1), R)
    S.d4(g, dict(nopo_unique=1, total_rebuild=1, nopo_two=1, rotated=1), R)
    return g


CONTACTS = [
    dict(contact_id="C-AP1", role="ap", name="Riya Menon", alias="ap", phone="+91 80 4100 2201", vendor_id=""),
    dict(contact_id="C-FC", role="finance_controller", name="Vikram Rao", alias="controller", phone="+91 80 4100 2202", vendor_id=""),
    dict(contact_id="C-FH", role="finance_head", name="Meera Iyer", alias="financehead", phone="+91 80 4100 2203", vendor_id=""),
    dict(contact_id="C-WH", role="warehouse", name="Suresh Patil", alias="warehouse", phone="+91 80 4100 2204", vendor_id=""),
    dict(contact_id="C-PO1", role="po_owner", name="Arjun Kulkarni", alias="po.arjun", phone="+91 80 4100 2211", vendor_id=""),
    dict(contact_id="C-PO2", role="po_owner", name="Neha Bhatt", alias="po.neha", phone="+91 80 4100 2212", vendor_id=""),
    dict(contact_id="C-PO3", role="po_owner", name="Farhan Qureshi", alias="po.farhan", phone="+91 80 4100 2213", vendor_id=""),
]
VENDOR_COLS = ["vendor_id", "entity_id", "legal_name", "tax_id", "address", "email_domain", "phone", "bank_account", "ifsc", "swift", "bank_name",
               "bank_country", "last_bank_change_date", "bank_change_verified_by", "currency", "default_tax_rate", "category", "industry",
               "invoice_prefix", "payment_terms", "state", "country", "freelancer", "split"]


def dump(name, rows, cols=None, dest=None):
    cols = cols or list(rows[0].keys())
    with open((dest or MASTER) / f"{name}.csv", "w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=cols, extrasaction="ignore")
        w.writeheader()
        for r in rows:
            w.writerow({c: r.get(c, "") for c in cols})


def manifest(folder: Path):
    lines = []
    for p in sorted(folder.rglob("*")):
        if p.is_file() and p.name != "MANIFEST.sha256":
            lines.append(f"{hashlib.sha256(p.read_bytes()).hexdigest()}  {p.relative_to(folder)}")
    for p in sorted(MASTER.glob("*")):
        lines.append(f"{hashlib.sha256(p.read_bytes()).hexdigest()}  master/{p.name}")
    (folder / "MANIFEST.sha256").write_text("\n".join(lines) + "\n")


def datasheet(test, dev, demo):
    def table(title, counter, head):
        out = [f"### {title}", "", f"| {head} | n |", "|---|---|"]
        for k, v in sorted(counter.items(), key=lambda x: (-x[1], str(x[0]))):
            out.append(f"| {k} | {v} |")
        return "\n".join(out) + "\n"

    def cross(title, rows, a, b):
        ka = sorted({r[a] for r in rows})
        kb = sorted({str(r[b]) for r in rows})
        out = [f"### {title}", "", "| " + a + " \\ " + b + " | " + " | ".join(kb) + " |", "|---" * (len(kb) + 1) + "|"]
        for x in ka:
            out.append(f"| {x} | " + " | ".join(str(sum(1 for r in rows if r[a] == x and str(r[b]) == y)) for y in kb) + " |")
        return "\n".join(out) + "\n"

    flat = []
    for gt in test:
        flat.append(dict(format=gt["format"], template=gt["template"], currency=gt["currency"], decision=gt["expected"]["decision"],
                         defence="+".join(gt["defences"]) or "-", defect="+".join(gt["defects"]) or "-", seen="seen" if gt["template_seen"] else "UNSEEN"))
    md = ["# Dataset datasheet", "",
          f"Generated by `data/generator/build.py` (fixed seeds). Reference date {TODAY}. All vendors, people, addresses, IDs and amounts are fictional.",
          "", f"* **Test (frozen):** {len(test)} invoices. **Dev:** {len(dev)}. **Demo:** {len(demo)} (separate files, never in test).",
          f"* Templates: {len(ALL_TEMPLATES)} ({', '.join(ALL_TEMPLATES)}). Held out of dev (test-only): {', '.join(UNSEEN)}.",
          "* Vendor pools are disjoint across dev / test / demo, so vendor names and amounts in test never appear in dev.",
          "* GSTINs (mod-36 check character) and IBANs (mod-97) are valid except where an invalid one is the test (defect 5e).",
          "* E-invoice QR codes are RS256 JWTs signed with a synthetic 'IRP' test key; public key at `data/master/irp_public.pem`.",
          "* Degradation: Augraphy (ink bleed, paper texture, low-ink lines, photocopy noise) + OpenCV (perspective, shadow, uneven light, skew, "
          "rotation) + localised damage on a located field (blur, stain, fade, crop, stamp, handwritten correction).", "",
          "## Generation method", "", "1. Vendor pools and catalogs (`master.py`). 2. Per-case POs / GRNs / amendments / contracts / paid history "
          "(`cases.py`, `scenarios.py`). 3. Render with one of 13 ReportLab templates (`templates.py`). 4. Convert to the target format and "
          "degrade (`degrade.py`). 5. Write ground truth (printed fields, true values, expected decision, rule ids, fills, corrections). "
          "6. SHA-256 manifest over files + master data; `tests/test_frozen_manifest.py` fails on any change.", "",
          "## Coverage (test set)", "",
          table("Expected decision", Counter(r["decision"] for r in flat), "decision"),
          table("Format", Counter(r["format"] for r in flat), "format"),
          table("Template", Counter(r["template"] for r in flat), "template"),
          table("Currency", Counter(r["currency"] for r in flat), "currency"),
          table("Defence", Counter(r["defence"] for r in flat), "defence"),
          table("Defect type", Counter(r["defect"] for r in flat), "defect"),
          table("Seen vs unseen template", Counter(r["seen"] for r in flat), "templates"),
          table("Hard negatives per defence", Counter("+".join(g["defences"]) for g in test if g["hard_negative"]), "defence"),
          cross("Format x expected decision", flat, "format", "decision"),
          cross("Defence x expected decision", flat, "defence", "decision"),
          cross("Defect x expected decision", flat, "defect", "decision"),
          cross("Template x format", flat, "template", "format"),
          "## Limits", "",
          "* Synthetic layouts are cleaner and more regular than real supplier invoices; FATURA is used as an external extraction check.",
          "* Hindi text is rendered without complex-script shaping; labels were chosen to avoid conjuncts and pre-base vowel signs.",
          "* Degradations are simulated; real phone photos have more varied lighting, folds and motion blur.",
          "* Scenario labels encode our policy (e.g. a watermark alone does not block payment); another company could choose differently.",
          "* Decision ground truth depends on the master data in `data/master/`; it is part of the frozen manifest.", ""]
    (ROOT / "docs").mkdir(exist_ok=True)
    log = ROOT / "docs" / "dataset_changelog.md"
    if log.exists():
        md += ["", log.read_text()]
    (ROOT / "docs" / "dataset.md").write_text("\n".join(md))


def main():
    if (EVAL / "test_frozen").exists() and "--force" not in sys.argv:
        sys.exit("Frozen test set exists; refusing to regenerate (use --force only before tuning).")
    for p in (EVAL, DEMO, MASTER):
        shutil.rmtree(p, ignore_errors=True)
        p.mkdir(parents=True)
    used: set = set()
    dev_v = vendor_pool(11, "D", 14, ["DE", "FR", "US", "GB"], used, freelancers=0, karnataka=2)
    test_v = vendor_pool(22, "T", 18, ["DE", "FR", "US", "GB", "NL", "US"], used, freelancers=2, karnataka=3)
    demo_v = vendor_pool(33, "M", 10, ["DE", "US", "GB"], used, freelancers=0, karnataka=2)
    from app.normalize import iban_check  # noqa: F401
    import random
    er = random.Random(5)
    employees = [dict(employee_id=f"E{100 + i}", name=n, bank_account=str(er.randint(10**11, 10**13)), ifsc=f"HDFC0{er.randint(100000, 999999)}")
                 for i, n in enumerate(["Rohan Das", "Kavya Nair", "Amit Shah", "Pooja Reddy", "Sanjay Gupta"])]
    for pool, tag in ((dev_v, "dev"), (test_v, "test"), (demo_v, "demo")):
        for v in pool:
            v["split"] = tag
            v["entity_id"] = v["vendor_id"]
            v["bank_change_verified_by"] = ""
    gens = {}
    print("scenarios...", flush=True)
    gens["test"] = run_split("test", test_v, ALL_TEMPLATES, TEST_COUNTS, 50000, 22, employees, used)
    gens["dev"] = run_split("dev", dev_v, SEEN, DEV_COUNTS, 30000, 11, employees, used)
    gens["demo"] = demo_split(demo_v, employees, used)
    R = Renderer()
    out = {}
    for name, folder in (("test", EVAL / "test_frozen"), ("dev", EVAL / "dev"), ("demo", DEMO)):
        g = gens[name]
        seen = set(SEEN)
        out[name] = []
        for i, c in enumerate(g.cases):
            out[name].append(write_case(c, folder, R, seen))
            if i % 25 == 0:
                print(f"  {name}: {i}/{len(g.cases)} {c['case_id']}", flush=True)
        print(name, len(out[name]), dict(Counter(x["expected"]["decision"] for x in out[name])))
    # master data
    vendors = [v for g in gens.values() for v in g.vendors]
    seen_ids, uniq = set(), []
    for v in vendors:
        if v["vendor_id"] not in seen_ids:
            seen_ids.add(v["vendor_id"])
            uniq.append(v)
    dump("vendors", uniq, VENDOR_COLS)
    dump("pos", [p for g in gens.values() for p in g.pos])
    dump("grn", [p for g in gens.values() for p in g.grn])
    dump("paid_invoices", [p for g in gens.values() for p in g.paid])
    amend = [p for g in gens.values() for p in g.amend]
    dump("po_amendments", amend or [dict(amendment_id="", po_id="", line_no="", field="", old_value="", new_value="", approved_by="", approved_date="", reason="")],
         ["amendment_id", "po_id", "line_no", "field", "old_value", "new_value", "approved_by", "approved_date", "reason"])
    dump("contracts", [p for g in gens.values() for p in g.contracts])
    contacts = list(CONTACTS) + [dict(contact_id=f"C-{v['vendor_id']}", role="vendor", name=f"Accounts team, {v['legal_name']}",
                                      alias=f"vendor.{v['vendor_id'].lower()}", phone=v["phone"], vendor_id=v["vendor_id"]) for v in uniq]
    dump("contacts", contacts)
    dump("employees", employees)
    (MASTER / "irp_public.pem").write_bytes(irp_public_pem())
    (MASTER / "catalogs.json").write_text(json.dumps({v["vendor_id"]: v["catalog"] for v in uniq}, indent=0))
    manifest(EVAL / "test_frozen")
    datasheet(out["test"], out["dev"], out["demo"])
    # disjointness checks
    tv = {g["vendor_id"] for g in out["test"]}
    dv = {g["vendor_id"] for g in out["dev"]}
    ta = {g["fields"]["total"] for g in out["test"] if g["fields"]["total"]}
    da = {g["fields"]["total"] for g in out["dev"] if g["fields"]["total"]}
    print("vendor overlap dev/test:", tv & dv, "| amount overlap:", len(ta & da))



# ---------------------------------------------------------------------------------------------------------------------------------
# Extensions added after the test-v1 error analysis (2026-12-23). They never touch data/master or the v1 files: each writes its own
# master rows to <split folder>/master_extra/, which the evaluator loads on top of data/master for that split only.
#
#   python data/generator/build.py --extend-dev     # 16 dev cases: the four v1 failure types + their pass-cases (dev seed, new dev vendors)
#   python data/generator/build.py --test-v2        # fresh frozen test v2 (new seed, new vendors), own SHA-256 manifest

V2_COUNTS = dict(
    happy=9, clean_scans=5,
    d1=dict(exact=2, rescan=2, renumber_fmt=1, renumber_new=2, near=1, vendor_record=1, same_day=1, recurring=2, same_amount_other_vendor=2, split_po=1),
    d2=dict(changed=2, lookalike=1, holder=1, country=1, pressure_change=2, reused=1, verified_change=2, urgent_ok=2, no_bank=1),
    d3=dict(qty_over=2, price_up=2, cumulative=1, fee=1, tax_rate=2, cancel_out=1, tolerance=2, partial_ok=1, amendment=1),
    d4=dict(rotated=2, blurry=2, photo=2, lowres=2, nopo_unique=2, nopo_two=2, total_rebuild=2),
    combined=dict(dup_bank=1, typo_over=1, credit_note=2, currency=1, unknown_vendor=1),
    defects={"5a": 3, "5b": 8, "5c": 6, "5d": 7, "5e": 2, "5f": 2, "5g": 2, "5h": 2, "5i": 2, "5j": 2, "5k": 2, "5l": 2, "5m": 2},
)
# on top of the cyclic defaults above (which already contain one of each v1 failure type): one more of each failure type + pass-cases
V2_PICK = {"5b": ["handwritten_correction-total", "stain-invoice_number", "handwritten_note-page", "handwritten_note-page", "stain-line_description"],
           "5c": ["stated_vs_applied"], "5d": ["po_two_candidates", "po_typo_second_po_differs", "po_typo_second_po_differs"]}
DEV_EXT_PICK = {"5b": ["handwritten_correction-total"] * 2 + ["stain-invoice_number"] * 2 + ["handwritten_note-page"] * 2 + ["stain-total", "stain-line_description"],
                "5c": ["stated_vs_applied"] * 2 + ["rounding"] * 2,
                "5d": ["po_two_candidates"] * 2 + ["po_typo_second_po_differs"] * 2}
ZERO_DEFECTS = {k: 0 for k in TEST_COUNTS["defects"]}


def _existing_used() -> set:
    """Rebuild the name-word set of every vendor already in the master (dev, test v1, demo) so new pools never reuse a name."""
    used: set = set()
    vendor_pool(11, "D", 14, ["DE", "FR", "US", "GB"], used, freelancers=0, karnataka=2)
    vendor_pool(22, "T", 18, ["DE", "FR", "US", "GB", "NL", "US"], used, freelancers=2, karnataka=3)
    vendor_pool(33, "M", 10, ["DE", "US", "GB"], used, freelancers=0, karnataka=2)
    for vf in [MASTER / "vendors.csv"] + sorted(EVAL.glob("*/master_extra/vendors.csv")):
        with open(vf) as f:
            for r in csv.DictReader(f):
                used.add(r["legal_name"])
                used.add(_name_key(r["legal_name"]))
                w = r["legal_name"].split()
                used.update(" ".join(w[:k]) for k in range(1, len(w) + 1))      # every leading word run ("Cedar", "Cedar Ridge", ...)
    return used


def _employees():
    import random
    er = random.Random(5)
    return [dict(employee_id=f"E{100 + i}", name=n, bank_account=str(er.randint(10**11, 10**13)), ifsc=f"HDFC0{er.randint(100000, 999999)}")
            for i, n in enumerate(["Rohan Das", "Kavya Nair", "Amit Shah", "Pooja Reddy", "Sanjay Gupta"])]


def _tag(pool, split):
    for v in pool:
        v["split"], v["entity_id"], v["bank_change_verified_by"] = split, v["vendor_id"], ""


def _write_master_extra(dest: Path, g):
    dest.mkdir(parents=True, exist_ok=True)
    dump("vendors", g.vendors, VENDOR_COLS, dest)
    for name, rows in (("pos", g.pos), ("grn", g.grn), ("paid_invoices", g.paid), ("contracts", g.contracts), ("po_amendments", g.amend)):
        if rows:
            dump(name, rows, None, dest)
    dump("contacts", [dict(contact_id=f"C-{v['vendor_id']}", role="vendor", name=f"Accounts team, {v['legal_name']}", alias=f"vendor.{v['vendor_id'].lower()}",
                           phone=v["phone"], vendor_id=v["vendor_id"]) for v in g.vendors], None, dest)
    (dest / "catalogs.json").write_text(json.dumps({v["vendor_id"]: v["catalog"] for v in g.vendors if v.get("catalog")}, indent=0))


def _write(g, folder: Path) -> list[dict]:
    R = Renderer()
    out = []
    for i, c in enumerate(g.cases):
        out.append(write_case(c, folder, R, set(SEEN)))
        if i % 25 == 0:
            print(f"  {g.split}: {i}/{len(g.cases)} {c['case_id']}", flush=True)
    return out


def _existing_totals(*folders) -> set:
    tot = set()
    for fo in folders:
        for p in (fo / "ground_truth").glob("*.json"):
            t = json.loads(p.read_text())["fields"].get("total")
            if t:
                tot.add(t)
    return tot


def extend_dev():
    folder = EVAL / "dev"
    if (folder / "master_extra").exists():
        sys.exit("dev extension already exists")
    n0 = len(list((folder / "ground_truth").glob("*.json")))
    old_names = set()
    for vf in [MASTER / "vendors.csv"] + sorted(EVAL.glob("*/master_extra/vendors.csv")):
        with open(vf) as f:
            old_names |= {r["legal_name"] for r in csv.DictReader(f)}
    import master as MS
    # the default foreign name lists are used up by dev / test v1 / demo / test v2; extend them for this run only (the lists in
    # master.py stay as they are, so every earlier set regenerates unchanged)
    for cc, extra in {"DE": ["Moselhof"], "GB": ["Pembroke", "Whitcombe"], "US": ["Juniper Falls", "Silver Lake"], "FR": ["Vercors"]}.items():
        MS.FOREIGN_WORDS[cc] = MS.FOREIGN_WORDS[cc] + [w for w in extra if w not in MS.FOREIGN_WORDS[cc]]
    for seed in range(1101, 1200):       # dev seed family; the foreign name lists are nearly exhausted, so skip any seed whose pool reuses a name
        pool = vendor_pool(seed, "DN", 8, ["DE", "GB", "US"], _existing_used(), freelancers=0, karnataka=2)
        if not {v["legal_name"] for v in pool} & old_names:
            break
    else:
        sys.exit("no dev seed gives a clash-free vendor pool")
    used = _existing_used()
    _tag(pool, "dev")
    print("dev extension vendor seed", seed)
    g = Gen("dev", seed, pool, SEEN, 38000)
    g.employees, g.vendor_updates, g.used_names, g.id_offset = _employees(), [], used, n0
    S.defects(g, ZERO_DEFECTS, Renderer(), pick=DEV_EXT_PICK)
    out = _write(g, folder)
    _write_master_extra(folder / "master_extra", g)
    print("dev extension", len(out), dict(Counter(x["expected"]["decision"] for x in out)), [x["case_id"] for x in out])


def test_v2():
    folder = EVAL / "test_v2"
    if folder.exists():
        sys.exit("test v2 exists; refusing to regenerate (it is frozen)")
    used = _existing_used()
    pool = vendor_pool(44, "W", 18, ["DE", "FR", "US", "GB", "NL", "US"], used, freelancers=2, karnataka=3)
    _tag(pool, "test_v2")
    old_names = set()
    for vf in [MASTER / "vendors.csv"] + sorted(EVAL.glob("*/master_extra/vendors.csv")):
        with open(vf) as f:
            old_names |= {r["legal_name"] for r in csv.DictReader(f)}
    g = run_split("t2", pool, ALL_TEMPLATES, V2_COUNTS, 70000, 44, _employees(), used)
    S.defects(g, ZERO_DEFECTS, Renderer(), pick=V2_PICK)
    out = _write(g, folder)
    _write_master_extra(folder / "master_extra", g)
    manifest(folder)
    # disjointness: names and amounts must not appear in dev (incl. its extension) or test v1
    clash = {v["legal_name"] for v in g.vendors} & old_names
    old_tot = _existing_totals(EVAL / "dev", EVAL / "test_frozen")
    amt = {x["fields"]["total"] for x in out if x["fields"]["total"]} & old_tot
    print("test v2", len(out), dict(Counter(x["expected"]["decision"] for x in out)))
    print("vendor-name overlap with dev/v1/demo:", clash or "none", "| total-amount overlap with dev/v1:", len(amt))
    print("defects:", dict(Counter(x["scenario"] for x in out if x["scenario"].startswith("5"))))


# ---------------------------------------------------------------------------------------------------------------------------------
# Added after the test-v2 error analysis (2026-12-24). Test v3 is pre-registered as the final evaluation (README, dataset changelog).
#
#   python data/generator/build.py --extend-dev2    # 8 dev cases: the two v2 failure types + their pass-cases (dev seed, new dev vendors)
#   python data/generator/build.py --test-v3        # fresh frozen test v3 (new seed, new vendors), own SHA-256 manifest

DEV_EXT2_PICK = {"5b": ["crop_amounts-page"] * 2 + ["crop_margin-page"] * 2,
                 "5e": ["gstin_lookalike"] * 2 + ["gstin_lookalike_valid"] * 2}
# v3 = the v2 coverage mix (cyclic defaults + one more of each v1 failure type with pass-cases) + the two v2 failure types with pass-cases
V3_COUNTS = V2_COUNTS
V3_PICK = {"5b": V2_PICK["5b"] + ["crop_amounts-page"] * 2 + ["crop_margin-page"] * 2,
           "5c": V2_PICK["5c"], "5d": V2_PICK["5d"],
           "5e": ["gstin_lookalike"] * 2 + ["gstin_lookalike_valid"] * 2}
# foreign name words never used by dev, test v1, demo, test v2 or the dev extensions (the lists in master.py stay unchanged)
V3_FOREIGN = {"DE": ["Schwarzach", "Ostwald"], "FR": ["Vendome", "Aubrac"], "NL": ["Zeewolde", "Lingedal"],
              "US": ["Red Canyon", "Copper Hill", "Stone Harbor"], "GB": ["Hartwell", "Kingsbury"]}


def assert_unique_vendor_names(split_folder: Path | None):
    """No split may hold two vendor records with the same legal name (base master + the split's master_extra). The duplicate-vendor-record
    scenario is not an exception in practice: its twin carries a different printed name ('... (Unit 2)') and an entity_id link."""
    files = [MASTER / "vendors.csv"] + ([split_folder / "master_extra" / "vendors.csv"] if split_folder else [])
    names = Counter()
    for vf in files:
        if vf.exists():
            with open(vf) as f:
                names.update(" ".join(r["legal_name"].lower().split()) for r in csv.DictReader(f))
    dup = [n for n, k in names.items() if k > 1]
    if dup:
        raise SystemExit(f"duplicate vendor legal names in {split_folder}: {dup}")


def _append_master_extra(dest: Path, g):
    """Like _write_master_extra, but appends to an existing master_extra (second dev extension)."""
    def rows_of(name):
        p = dest / f"{name}.csv"
        if not p.exists():
            return [], None
        with open(p) as f:
            rd = csv.DictReader(f)
            return list(rd), rd.fieldnames
    for name, new, cols in (("vendors", g.vendors, VENDOR_COLS), ("pos", g.pos, None), ("grn", g.grn, None), ("paid_invoices", g.paid, None),
                            ("contracts", g.contracts, None), ("po_amendments", g.amend, None),
                            ("contacts", [dict(contact_id=f"C-{v['vendor_id']}", role="vendor", name=f"Accounts team, {v['legal_name']}",
                                               alias=f"vendor.{v['vendor_id'].lower()}", phone=v["phone"], vendor_id=v["vendor_id"]) for v in g.vendors], None)):
        old, ocols = rows_of(name)
        if not new and not old:
            continue
        dump(name, old + list(new), cols or ocols or list(new[0].keys()), dest)
    cat = dest / "catalogs.json"
    c = json.loads(cat.read_text()) if cat.exists() else {}
    c.update({v["vendor_id"]: v["catalog"] for v in g.vendors if v.get("catalog")})
    cat.write_text(json.dumps(c, indent=0))


def extend_dev2():
    folder = EVAL / "dev"
    if any((folder / "ground_truth").glob("*crop_amounts*")):
        sys.exit("dev extension 2 already exists")
    n0 = len(list((folder / "ground_truth").glob("*.json")))
    old_names = _all_names()
    for seed in range(1201, 1300):       # dev seed family; Indian vendors only (the 5e cases need GSTINs)
        pool = vendor_pool(seed, "DM", 8, [], _existing_used(), freelancers=0, karnataka=2)
        if not {v["legal_name"] for v in pool} & old_names:
            break
    else:
        sys.exit("no dev seed gives a clash-free vendor pool")
    used = _existing_used()
    _tag(pool, "dev")
    print("dev extension 2 vendor seed", seed)
    g = Gen("dev", seed, pool, SEEN, 39000)
    g.employees, g.vendor_updates, g.used_names, g.id_offset = _employees(), [], used, n0
    S.defects(g, ZERO_DEFECTS, Renderer(), pick=DEV_EXT2_PICK)
    out = _write(g, folder)
    _append_master_extra(folder / "master_extra", g)
    assert_unique_vendor_names(folder)
    print("dev extension 2", len(out), dict(Counter(x["expected"]["decision"] for x in out)), [x["case_id"] for x in out])


def _all_names() -> set:
    names = set()
    for vf in [MASTER / "vendors.csv"] + sorted(EVAL.glob("*/master_extra/vendors.csv")):
        with open(vf) as f:
            names |= {r["legal_name"] for r in csv.DictReader(f)}
    return names


def test_v3():
    folder = EVAL / "test_v3"
    if folder.exists():
        sys.exit("test v3 exists; refusing to regenerate (it is frozen)")
    old_names = _all_names()
    used = _existing_used()          # rebuilt from the unchanged word lists first ...
    import master as MS               # ... then the new words are added, so only this pool can use them
    for cc, extra in V3_FOREIGN.items():
        MS.FOREIGN_WORDS[cc] = MS.FOREIGN_WORDS[cc] + [w for w in extra if w not in MS.FOREIGN_WORDS[cc]]
    pool = vendor_pool(55, "V", 18, ["DE", "FR", "US", "GB", "NL", "US"], used, freelancers=2, karnataka=3)
    _tag(pool, "test_v3")
    g = run_split("t3", pool, ALL_TEMPLATES, V3_COUNTS, 80000, 55, _employees(), used)
    S.defects(g, ZERO_DEFECTS, Renderer(), pick=V3_PICK)
    out = _write(g, folder)
    _write_master_extra(folder / "master_extra", g)
    assert_unique_vendor_names(folder)
    manifest(folder)
    clash = {v["legal_name"] for v in g.vendors} & old_names
    old_tot = _existing_totals(EVAL / "dev", EVAL / "test_frozen", EVAL / "test_v2")
    amt = {x["fields"]["total"] for x in out if x["fields"]["total"]} & old_tot
    print("test v3", len(out), dict(Counter(x["expected"]["decision"] for x in out)))
    print("vendor-name overlap with dev/v1/v2/demo:", clash or "none", "| total-amount overlap with dev/v1/v2:", len(amt))
    print("defects:", dict(Counter(x["scenario"] for x in out if x["scenario"].startswith("5"))))


if __name__ == "__main__":
    if "--extend-dev" in sys.argv:
        extend_dev()
    elif "--extend-dev2" in sys.argv:
        extend_dev2()
    elif "--test-v2" in sys.argv:
        test_v2()
    elif "--test-v3" in sys.argv:
        test_v3()
    else:
        main()
