"""Run the pipeline on a split. One fresh DB snapshot per case (+ its preconditions), no real email, per-case JSON written to
results/cases/<split>/<case>.json so metrics can be recomputed without re-calling any LLM (LLM calls are disk-cached anyway).

  python -m eval.run --split dev [--only PATTERN] [--jobs 2]
"""
from __future__ import annotations

import argparse
import glob
import json
import sys
import time
import traceback
import warnings
from concurrent.futures import ThreadPoolExecutor
from datetime import date
from pathlib import Path

warnings.filterwarnings("ignore")
ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from app import config, llm, pipeline  # noqa: E402
from app.db import init_db, snapshot_copy  # noqa: E402

SPLITS = {"dev": config.EVAL_DIR / "dev", "test": config.EVAL_DIR / "test_frozen", "test_v2": config.EVAL_DIR / "test_v2",
          "test_v3": config.EVAL_DIR / "test_v3", "demo": config.DEMO_DIR}
# test v2 stays locked until every fix is done and verified on dev (owner's instruction, 2026-12-23); unlock with the flag below
V2_UNLOCK_FLAG = "--run-test-v2-once"
V3_UNLOCK_FLAG = "--run-test-v3-once"     # test v3: pre-registered final evaluation, locked until the v2 fixes pass on dev
TODAY = date(2026, 12, 21)        # the dataset's fixed "today"


def apply_preconditions(db, gt):
    for p in gt.get("preconditions") or []:
        if p["type"] == "inflight":
            db.insert("payments", dict(payment_id=f"PAY-PRE-{p['invoice_no_norm']}", run_id="PRE", vendor_id=p["vendor_id"], invoice_no=p["invoice_no"],
                                       invoice_no_norm=p["invoice_no_norm"], amount=p["amount"], currency=p["currency"], status="ready", kind="invoice",
                                       fingerprint=p.get("fingerprint"), created_at=f"{TODAY}T08:00:00", note=f"in flight: {p.get('submitted')}"))
            db.insert("runs", dict(run_id=f"PRE-{p['invoice_no_norm']}", created_at=f"{TODAY}T08:00:00", vendor_id=p["vendor_id"], invoice_no=p["invoice_no"],
                                   invoice_no_norm=p["invoice_no_norm"], po_id=p.get("po_id"), currency=p["currency"], total=p["amount"],
                                   fingerprint=p.get("fingerprint"), decision="APPROVED", status="done", invoice_date=str(TODAY)))
        else:
            raise ValueError(f"unknown precondition {p['type']}")


def run_case(gt_path: Path, split: str, clean: Path, workdir: Path, opts_kw: dict) -> dict:
    gt = json.loads(gt_path.read_text())
    cid = gt["case_id"]
    chain = [opts_kw.get("text_model")] + pipeline.TEXT_FALLBACKS if opts_kw.get("text_model") else pipeline.TEXT_FALLBACKS
    if all(llm.exhausted_until(s) > time.time() for s in chain if s):     # every text model is out of quota: don't even OCR
        return dict(case_id=cid, split=split, gt=gt, ok=False, decision="DEFERRED", deferred_readers=["text"], wall_s=0)
    db = snapshot_copy(clean, workdir / f"{cid}.db")
    apply_preconditions(db, gt)
    data = (gt_path.parent.parent / "files" / gt["file"]).read_bytes()
    t = time.perf_counter()
    out = dict(case_id=cid, split=split, gt=gt)
    try:
        r = pipeline.process(db, data, gt["file"], gt.get("sender_email"), opts=pipeline.Options(today=TODAY, send_email=False, **opts_kw),
                             run_id=f"E-{cid}")
        out.update(ok=True, decision=r["decision"], reason=r["reason"], kind=r.get("kind"), rules=[x for x in r.get("rules", []) if not x["passed"]],
                   ext=r.get("ext"), ext_read=r.get("ext_read"), fills=r.get("fills"), corrections=r.get("corrections"), missing=r.get("missing"),
                   timings=r.get("timings"), cost_usd=r.get("cost_usd", 0), cached=r.get("cached"), readers=r.get("readers"), quality=r.get("quality"),
                   vendor_id=r.get("vendor_id"), po_id=r.get("po_id"), po_source=r.get("po_source"), internal_ref=r.get("internal_ref"),
                   payable=(r.get("d3") or {}).get("payable_net", 0) + (r.get("d3") or {}).get("payable_tax", 0) if (r.get("d3") or {}).get("applicable") else None,
                   children=r.get("children"), audit=db.q("SELECT event, data FROM audit_log WHERE run_id LIKE ?", (f"E-{cid}%",)),
                   notifications=db.q("SELECT kind, to_role, to_email, subject, status FROM notifications"),
                   tasks=db.q("SELECT type, title, assignee_role FROM tasks"))
        if r.get("children"):
            out["child_results"] = []
            for c in r["children"]:
                row = json.loads(db.q1("SELECT result FROM runs WHERE run_id=?", (c["run_id"],))["result"] or "{}")
                row.update(run_id=c["run_id"], decision=c["decision"])
                out["child_results"].append(row)
            for c in out["child_results"]:
                c.pop("prov", None)
        # a reader that failed only because of quota or network trouble is not a system decision: defer, re-run later
        qf = [n for n, rd in (r.get("readers") or {}).items()
              if not rd.get("ok") and rd.get("tried") and all(llm.is_transient_error(t.get("error")) for t in rd["tried"])]
        if qf:
            out.update(decision="DEFERRED", deferred_readers=qf)
        if r.get("system_error"):           # the pipeline holds on an internal error; evaluation still counts it as an error
            out.update(ok=False, decision="ERROR")
    except Exception as e:
        out.update(ok=False, decision="ERROR", reason=f"{type(e).__name__}: {e}", trace=traceback.format_exc()[-3000:])
    out["wall_s"] = round(time.perf_counter() - t, 2)
    for suf in ("", "-wal", "-shm"):
        Path(str(workdir / f"{cid}.db") + suf).unlink(missing_ok=True)
    return out


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--split", default="dev", choices=list(SPLITS))
    ap.add_argument("--only", default="")
    ap.add_argument(V2_UNLOCK_FLAG, action="store_true", dest="v2_unlock")
    ap.add_argument(V3_UNLOCK_FLAG, action="store_true", dest="v3_unlock")
    ap.add_argument("--jobs", type=int, default=2)
    ap.add_argument("--text-model")
    ap.add_argument("--vision-model")
    ap.add_argument("--ocr")
    ap.add_argument("--no-vision", action="store_true")
    ap.add_argument("--tag", default="", help="results subfolder suffix (for reader benchmarks)")
    ap.add_argument("--skip-done", action="store_true")
    a = ap.parse_args(argv)
    base = SPLITS[a.split]
    outdir = config.RESULTS / "cases" / (a.split + (f"-{a.tag}" if a.tag else ""))
    outdir.mkdir(parents=True, exist_ok=True)
    work = config.RUNTIME / "eval"
    work.mkdir(parents=True, exist_ok=True)
    if a.split == "test_v2" and not a.v2_unlock:
        sys.exit(f"test v2 is locked until all fixes are verified on dev; pass {V2_UNLOCK_FLAG} to run it.")
    if a.split == "test_v3" and not a.v3_unlock:
        sys.exit(f"test v3 (the pre-registered final evaluation) is locked until the fixes pass on dev; pass {V3_UNLOCK_FLAG} to run it.")
    if a.split in ("test_v2", "test_v3") and any(outdir.glob("*.json")) and not a.skip_done:
        sys.exit(f"{a.split} has already been run once; only --skip-done (finish cases deferred for quota) is allowed.")
    clean = work / f"clean-{a.split}.db"
    extra = base / "master_extra"
    init_db(clean, extra_dirs=[extra] if extra.exists() else None)
    gts = [Path(p) for p in sorted(glob.glob(str(base / "ground_truth" / "*.json"))) if a.only in Path(p).name]
    if a.skip_done:
        gts = [g for g in gts if not (outdir / g.name).exists() or json.loads((outdir / g.name).read_text()).get("decision") in ("ERROR", "DEFERRED")]
    kw = dict(text_model=a.text_model, vision_model=a.vision_model, ocr_engine=a.ocr, use_vision=not a.no_vision)
    n_ok = n_def = 0

    def one(g):
        return run_case(g, a.split, clean, work, kw)

    with ThreadPoolExecutor(a.jobs) as ex:
        for res in ex.map(one, gts):
            (outdir / f"{res['case_id']}.json").write_text(json.dumps(res, default=str, indent=1))
            exp = res["gt"]["expected"]["decision"]
            if res["decision"] == "DEFERRED":
                n_def += 1
                print(f"-- {res['case_id']:<52} DEFERRED (quota/network: {','.join(res['deferred_readers'])})", flush=True)
                continue
            good = res["decision"] == exp
            n_ok += good
            print(f"{'OK' if good else 'XX'} {res['case_id']:<52} exp {exp:<9} got {res['decision']:<9} {res['wall_s']:>6.1f}s"
                  + ("" if good else f"\n     {str(res.get('reason'))[:300]}"), flush=True)
    print(f"\n{n_ok}/{len(gts) - n_def} decisions correct ({a.split}); {n_def} deferred for quota", flush=True)
    return dict(total=len(gts), deferred=n_def, correct=n_ok)


if __name__ == "__main__":
    main()
