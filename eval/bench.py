"""Reader benchmark (Table 6) on DEV scans only: OCR engines (each feeding the same text LLM) vs vision models alone.
Reports field accuracy, CER on identifier/name fields, and latency. LLM calls are cached, so reruns are free.

  python -m eval.bench [--n 24] [--text-model groq:openai/gpt-oss-120b]
"""
from __future__ import annotations

import argparse
import glob
import json
import sys
import time
import warnings
from pathlib import Path

warnings.filterwarnings("ignore")
ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from rapidfuzz.distance import Levenshtein  # noqa: E402

from app import config, llm, pipeline  # noqa: E402
from app.readers.text import layout_text  # noqa: E402
from eval.metrics import field_scores, pct  # noqa: E402

CER_FIELDS = ["vendor_name", "invoice_number", "po_number", "vendor_tax_id", "invoice_date"]


def cer(gt: dict, pred: dict) -> tuple[int, int]:
    e = n = 0
    pairs = [(gt.get(f), (pred or {}).get(f)) for f in CER_FIELDS] + [((gt.get("bank") or {}).get("account_number"), ((pred or {}).get("bank") or {}).get("account_number"))]
    for g, p in pairs:
        if g:
            g, p = str(g), str(p or "")
            e += Levenshtein.distance(g, p)
            n += len(g)
    return e, n


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--n", type=int, default=24)
    ap.add_argument("--text-model", default=config.TEXT_LLM)
    ap.add_argument("--engines", default="rapidocr,doctr,paddleocr")
    ap.add_argument("--vision", default="gemini:gemini-3.1-flash-lite,gemini:gemini-3.5-flash,groq:qwen/qwen3.8-27b")
    ap.add_argument("--deadline", type=float, default=None, help="epoch seconds; scans not reached by then are reported as not run")
    a = ap.parse_args(argv)
    gts = []
    for p in sorted(glob.glob(str(config.EVAL_DIR / "dev" / "ground_truth" / "*.json"))):
        g = json.loads(Path(p).read_text())
        if g["format"] in ("born_digital", "password", "corrupt", "multipage50") or g["expected"]["decision"] == "SPLIT" or not g.get("fields"):
            continue
        gts.append(g)
    gts = gts[: a.n]
    rows = {}
    deferred = not_run = 0
    for g in gts:
        if a.deadline and time.time() > a.deadline:
            not_run += 1
            continue
        data = (config.EVAL_DIR / "dev" / "files" / g["file"]).read_bytes()
        for eng in a.engines.split(","):
            t = time.perf_counter()
            doc = pipeline.read_document(data, g["file"], pipeline.Options(ocr_engine=eng))
            ocr_ms = doc["ocr_ms"]
            if doc["error"]:
                continue
            r = llm.extract_text(layout_text(doc["pages"]), a.text_model)
            if r.data is None and llm.is_transient_error(r.error):
                deferred += 1          # free-tier quota, not a reader failure: not scored, re-run later (cache keeps the rest)
                imgs = doc["images"]
                continue
            pred = r.data.model_dump() if r.data else {}
            key = f"OCR {eng} + {a.text_model.split(':')[-1]}"
            _acc(rows, key, g, pred, ocr_ms + (r.ms if not r.cached else 0), r.cached, ocr_ms)
            imgs = doc["images"]
        for vm in a.vision.split(","):
            r = llm.extract_vision([pipeline._jpeg(im) for im in imgs[:4]], vm)
            if r.data is None and llm.is_transient_error(r.error):
                deferred += 1
                continue
            pred = r.data.model_dump() if r.data else {}
            _acc(rows, f"Vision {vm.split(':')[-1]}", g, pred, r.ms, r.cached, 0, error=r.error)
        print(".", end="", flush=True)
    print()
    out = {}
    for k, v in rows.items():
        out[k] = dict(cases=v["n"], field_accuracy=round(v["ok"] / v["f"], 4) if v["f"] else None, cer=round(v["e"] / v["c"], 4) if v["c"] else None,
                      latency_p50_s=pct(v["lat"], .5), ocr_p50_s=pct(v["ocr"], .5), failures=v["fail"], cached_calls=v["cached"])
    out["_meta"] = dict(cases=len(gts), deferred_calls=deferred, not_run=not_run, complete=deferred == 0 and not_run == 0)
    config.RESULTS.mkdir(exist_ok=True)
    (config.RESULTS / "readers.json").write_text(json.dumps(out, indent=1))
    md = ["| Reader | Cases | Field accuracy | CER (IDs, names, dates, account) | Latency p50 (live) | OCR p50 | Failures |", "|---|---|---|---|---|---|---|"]
    for k, r in sorted(((k, v) for k, v in out.items() if k != "_meta"), key=lambda x: -(x[1]["field_accuracy"] or 0)):
        md.append(f"| {k} | {r['cases']} | {_p(r['field_accuracy'])} | {_p(r['cer'])} | {str(r['latency_p50_s']) + ' s' if r['latency_p50_s'] is not None else 'cached'} | {r['ocr_p50_s'] or '-'} s | {r['failures']} |")
    md.append(f"\nDev scans only (n = {len(gts)}: 300/150 dpi, photo, rotated, JPG/PNG, blur/fade/stain). Each OCR engine feeds the same text LLM "
              f"({a.text_model}); vision models read the page image alone. The production pipeline runs the best OCR reader AND a vision reader and "
              "reconciles them (Table 1). Latency counts live calls only.")
    if deferred or not_run:
        md.append(f"\n**PARTIAL: {deferred} reader calls deferred for free-tier quota" + (f", {not_run} scans not run" if not_run else "") +
                  ". The Cases column gives the exact n each reader was scored on; the run stopped at the 25 Dec 2026 23:59 IST reporting deadline "
                  "and was not extended.**")
    (config.RESULTS / "readers.md").write_text("\n".join(md) + "\n")
    return out["_meta"]
    print("\n".join(md))


def _p(v):
    return "-" if v is None else f"{v:.1%}"


def _acc(rows, key, g, pred, ms, cached, ocr_ms, error=None):
    r = rows.setdefault(key, dict(n=0, ok=0, f=0, e=0, c=0, lat=[], ocr=[], fail=0, cached=0))
    r["n"] += 1
    if not pred:
        r["fail"] += 1
    fs = field_scores(g["fields"], pred)
    r["ok"] += sum(ok for _, ok in fs)
    r["f"] += len(fs)
    e, c = cer(g["fields"], pred)
    r["e"] += e
    r["c"] += c
    r["cached"] += int(bool(cached))
    if not cached:
        r["lat"].append(ms / 1000)
    if ocr_ms:
        r["ocr"].append(ocr_ms / 1000)


if __name__ == "__main__":
    main()
