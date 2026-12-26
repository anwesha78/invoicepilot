"""Run files through the full pipeline the way the hosted app does (fresh copy of the demo master data per file, no email sent).

  READER_MODE=cloud python scripts/run_hosted_suite.py tests/fixtures/hosted_suite [--only T0] [--out results/hosted_suite/cloud]

Prints decision + reason + D0.2 evidence per file and writes one JSON per file. Not an evaluation: these files are a robustness
suite for live uploads, written after the pre-registered test v3 and never used for any reported number.
"""
from __future__ import annotations

import argparse
import json
import sys
import tempfile
import time
import traceback
import warnings
from datetime import date
from pathlib import Path

warnings.filterwarnings("ignore")
ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from app import config, pipeline  # noqa: E402
from app.db import init_db, snapshot_copy  # noqa: E402

EXTS = {".pdf", ".jpg", ".jpeg", ".png", ".heic", ".webp", ".tif", ".tiff"}
TODAY = date(2026, 12, 21)        # the hosted app's DEMO_TODAY (app/api.py)


def run_file(path: Path, clean: Path, work: Path) -> dict:
    db = snapshot_copy(clean, work / f"{path.stem}.db")
    t = time.perf_counter()
    out = dict(file=path.name, mode=config.READER_MODE)
    try:
        r = pipeline.process(db, path.read_bytes(), path.name, None, opts=pipeline.Options(today=TODAY, send_email=False),
                             run_id=f"H-{path.stem[:24]}")
        out.update(decision="CRASH" if r.get("system_error") else r["decision"], reason=r.get("reason"), children=r.get("children"))
        ids = [c["run_id"] for c in r.get("children") or []] or [r["run_id"]]
        out["docs"] = []
        for rid in ids:
            run = db.q1("SELECT decision, reason, result, llm_cached FROM runs WHERE run_id=?", (rid,))
            res = json.loads(run["result"] or "{}")
            rules = db.q("SELECT rule_id, passed, severity, message, evidence FROM rule_results WHERE run_id=?", (rid,))
            for q in rules:
                q["evidence"] = json.loads(q["evidence"]) if isinstance(q["evidence"], str) else q["evidence"]
            ext = res.get("ext") or {}
            out["docs"].append(dict(
                run_id=rid, decision=run["decision"], reason=run["reason"],
                failed=[f"{q['rule_id']}:{q['severity']}" for q in rules if not q["passed"]],
                d02=next((q for q in rules if q["rule_id"] == "D0.2"), None),
                ext={k: ext.get(k) for k in ("document_type", "vendor_name", "vendor_tax_id", "invoice_number", "invoice_date", "due_date",
                                            "po_number", "currency", "subtotal", "tax_amount", "total")},
                lines=[[l.get("quantity"), l.get("unit_price"), l.get("amount")] for l in ext.get("line_items") or []], bank=ext.get("bank"),
                cached=bool(run["llm_cached"]), readers={k: (v or {}).get("ok") for k, v in (res.get("readers") or {}).items()}))
    except Exception as e:
        out.update(decision="CRASH", reason=f"{type(e).__name__}: {e}", trace=traceback.format_exc()[-1200:])
    out["wall_s"] = round(time.perf_counter() - t, 1)
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("folder")
    ap.add_argument("--only", default="")
    ap.add_argument("--out", default="")
    a = ap.parse_args()
    files = sorted(p for p in Path(a.folder).iterdir() if p.suffix.lower() in EXTS and a.only in p.name)
    work = Path(tempfile.mkdtemp(prefix="hosted-"))
    clean = work / "clean.db"
    init_db(clean)
    outdir = Path(a.out) if a.out else None
    if outdir:
        outdir.mkdir(parents=True, exist_ok=True)
    for p in files:
        r = run_file(p, clean, work)
        if outdir:
            (outdir / f"{p.stem}.json").write_text(json.dumps(r, indent=1, default=str))
        print(f"== {p.name} [{r['mode']}] -> {r['decision']}  ({r['wall_s']}s)")
        print(f"   reason: {(r.get('reason') or '')[:400]}")
        for d in r.get("docs") or []:
            q = d.get("d02") or {}
            print(f"   doc: {d['decision']} failed={d['failed']} cached={d['cached']} readers={d['readers']}")
            print(f"   D0.2: {q.get('severity') if not q.get('passed') else 'pass'} | {q.get('message')} | ev={q.get('evidence')}")
            print(f"   ext: {d['ext']} lines={len(d['lines'])} bank={d['bank']}")
        if r.get("trace"):
            print(r["trace"])


if __name__ == "__main__":
    main()
