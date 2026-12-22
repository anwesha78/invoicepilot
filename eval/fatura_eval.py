"""FATURA subset + field-accuracy run (see eval/fatura.py for download + licence)."""
from __future__ import annotations

import csv
import json
import random
import re
import sys
import time
import warnings
from collections import defaultdict
from pathlib import Path

warnings.filterwarnings("ignore")
ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

import cv2  # noqa: E402
import numpy as np  # noqa: E402

from app import config  # noqa: E402

EXT = ROOT / "data" / "external" / "fatura"
RAW = EXT / "raw" / "invoices_dataset_final"
SUB = EXT / "subset"
SEED = 7
PER_TEMPLATE = 4

FIELD_MAP = {"NUMBER": "invoice_number", "DATE": "invoice_date", "DUE_DATE": "due_date", "SELLER_NAME": "vendor_name",
             "SUB_TOTAL": "subtotal", "TOTAL": "total", "PO_NUMBER": "po_number", "GSTIN_SELLER": "vendor_tax_id"}
NUM = re.compile(r"-?\d[\d,]*(?:\.\d+)?")


def _value(field: str, text: str):
    """Strip the printed label from FATURA's annotated text and normalise the value."""
    t = text.strip()
    if field in ("subtotal", "total"):
        nums = NUM.findall(t.replace(" ", ""))
        return float(nums[-1].replace(",", "")) if nums else None
    if ":" in t:
        t = t.split(":", 1)[1].strip()
    if field == "vendor_tax_id":
        return re.sub(r"[\s()]", "", t) or None
    if field in ("invoice_number", "po_number"):
        toks = [x for x in re.split(r"\s+", t) if re.search(r"\d", x)]
        return toks[-1].strip(".,;#") if toks else None
    if field in ("invoice_date", "due_date"):
        from app.normalize import parse_date
        d = parse_date(t)
        return d.isoformat() if d else t
    return t or None


def subset():
    """Stratified: PER_TEMPLATE invoices from each of the 50 templates, drawn from FATURA's own test split; plus degraded copies."""
    test_ids = set()
    with open(RAW / "strat1_test.csv") as f:
        for row in csv.reader(f):
            for c in row:
                if c.endswith(".jpg"):
                    test_ids.add(Path(c).stem)
    by_t = defaultdict(list)
    for p in sorted((RAW / "images").glob("*.jpg")):
        if test_ids and p.stem not in test_ids:
            continue
        by_t[p.stem.split("_")[0]].append(p)
    rnd = random.Random(SEED)
    pick = []
    for t in sorted(by_t, key=lambda x: int(x.replace("Template", ""))):
        pick += rnd.sample(by_t[t], min(PER_TEMPLATE, len(by_t[t])))
    (SUB / "clean").mkdir(parents=True, exist_ok=True)
    (SUB / "degraded").mkdir(parents=True, exist_ok=True)
    sys.path.insert(0, str(ROOT / "data" / "generator"))
    import degrade  # the same Augraphy scan pipeline used for our synthetic scans
    degrade.seed_all(SEED)
    gts = {}
    for i, p in enumerate(pick):
        ann = json.loads((RAW / "Annotations" / "Original_Format" / f"{p.stem}.json").read_text())
        gts[p.stem] = {v: _value(v, ann[k]["text"]) for k, v in FIELD_MAP.items() if k in ann and ann[k].get("text")}
        (SUB / "clean" / p.name).write_bytes(p.read_bytes())
        img = cv2.imread(str(p))
        out = degrade.augment(img, ["scan", "lowres", "fade", "photocopy"][i % 4], SEED + i)
        cv2.imwrite(str(SUB / "degraded" / p.name), out, [cv2.IMWRITE_JPEG_QUALITY, 80])
    (SUB / "ground_truth.json").write_text(json.dumps(gts, indent=1))
    print(f"subset: {len(pick)} invoices from {len(by_t)} templates (+ {len(pick)} degraded) -> {SUB}")


def run(limit: int | None = None):
    from app import llm, pipeline
    from app.readers.text import layout_text
    from eval.metrics import same
    gts = json.loads((SUB / "ground_truth.json").read_text())
    res = {}
    deferred = 0
    for cond in ("clean", "degraded"):
        ok = n = 0
        per = defaultdict(lambda: [0, 0])
        lat = []
        scored = 0
        for k, (stem, gt) in enumerate(sorted(gts.items())):
            if limit and k >= limit:
                break
            data = (SUB / cond / f"{stem}.jpg").read_bytes()
            doc = pipeline.read_document(data, f"{stem}.jpg", pipeline.Options())
            if doc["error"]:
                continue
            r = pipeline._llm_chain(llm.extract_text, pipeline.TEXT_FALLBACKS, layout_text(doc["pages"]))
            if r.data is None and all(llm.is_transient_error(t.get("error")) for t in r.extra.get("tried", [])):
                deferred += 1          # quota, not a reading error: not scored; a re-run completes it from cache
                continue
            pred = r.data.model_dump() if r.data else {}
            if not r.cached:
                lat.append((r.ms + doc["ocr_ms"]) / 1000)
            for f, v in gt.items():
                if v is None:
                    continue
                good = same(f, v, pred.get(f))
                ok += good
                n += 1
                per[f][0] += good
                per[f][1] += 1
            scored += 1
            print(".", end="", flush=True)
        res[cond] = dict(field_accuracy=round(ok / n, 4) if n else None, fields=n, per_field={f: round(a / b, 4) for f, (a, b) in per.items()},
                         invoices=scored, latency_p50_s=sorted(lat)[len(lat) // 2] if lat else None)
        print(f"\n{cond}: {res[cond]['field_accuracy']} over {n} fields")
    res["_meta"] = dict(deferred=deferred, complete=deferred == 0)
    (config.RESULTS / "fatura.json").write_text(json.dumps(res, indent=1))
    md = ["| Condition | Invoices | Fields | Field accuracy | " + " | ".join(sorted(FIELD_MAP.values())) + " |",
          "|---|---|---|---|" + "---|" * len(FIELD_MAP)]
    for c, r in res.items():
        if c == "_meta":
            continue
        md.append(f"| {c} | {r['invoices']} | {r['fields']} | {r['field_accuracy']:.1%} | " +
                  " | ".join(f"{r['per_field'][f]:.0%}" if f in r["per_field"] else "-" for f in sorted(FIELD_MAP.values())) + " |")
    md.append("\nFATURA (Limam et al., 2023; CC BY 4.0): 4 invoices from each of its 50 templates (its own test split), read by the production "
              "OCR + text-LLM reader. Degraded = the same images through our Augraphy scan/low-res/fade/photocopy pipelines. FATURA has no POs, GRNs or "
              "vendor master, so **decisions are evaluated only on our synthetic set**; this table is field reading only. Ground-truth values are parsed "
              "from FATURA's annotated text (labels stripped).")
    if deferred:
        md.append(f"\n**PARTIAL: {deferred} invoices deferred for free-tier quota; re-run to complete.**")
    (config.RESULTS / "fatura.md").write_text("\n".join(md) + "\n")
    return res["_meta"]
    print("\n".join(md))
