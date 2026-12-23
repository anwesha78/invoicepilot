"""Isolated live latency sample: what ONE user sees for one invoice, as opposed to the campaign figure.

The campaign figure (results/metrics.json, latency_s) is measured while hundreds of invoices run back to back on free tiers: each case waits
for the client-side pacing gap (Gemini 6.5 s between calls), and quota-exhausted models fall back to slower ones. Here every run:
  * starts with an EMPTY cache (fresh CACHE_DIR: no LLM answer, no OCR result reused), so every reader call is live;
  * runs alone, at least GAP_S after the previous run, so the pacer never waits;
  * uses dev / demo files only (never test v1 or v2).

    python -m eval.latency --per-format 20            # writes results/latency_isolated.json and .md
"""
from __future__ import annotations

import argparse
import glob
import json
import os
import shutil
import statistics as st
import subprocess
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
FORMATS = ["born_digital", "scan300", "scan150", "photo", "rot90", "jpg", "png"]
GAP_S = 8.0
QUOTA = ROOT / "results" / "latency_quota.json"     # the sample's own quota memory (starts from the live one)

ONE = r'''
import json, sys, time, warnings
warnings.filterwarnings("ignore")
from datetime import date
from pathlib import Path
from app import llm, pipeline
from app.db import init_db
llm.warm_clients()                      # the server warms its clients at start-up; a user's run does not pay for imports
gt = json.loads(Path(sys.argv[1]).read_text())
extra = Path(sys.argv[1]).parent.parent / "master_extra"
db = init_db(Path(sys.argv[2]), extra_dirs=[extra] if extra.exists() else None)
data = (Path(sys.argv[1]).parent.parent / "files" / gt["file"]).read_bytes()
t = time.perf_counter()
r = pipeline.process(db, data, gt["file"], gt.get("sender_email"), opts=pipeline.Options(today=date(2026, 12, 21), send_email=False))
wall = time.perf_counter() - t
print(json.dumps(dict(case=gt["case_id"], wall_s=round(wall, 2), timings=r.get("timings"), decision=r["decision"],
                      readers={k: dict(model=v.get("model"), ms=v.get("ms"), cached=v.get("cached"), tried=[x["model"] for x in v.get("tried") or []])
                               for k, v in (r.get("readers") or {}).items()})))
'''


def files_by_format():
    by: dict[str, list[Path]] = {}
    for p in sorted(glob.glob(str(ROOT / "data" / "eval" / "dev" / "ground_truth" / "*.json"))) + \
            sorted(glob.glob(str(ROOT / "data" / "demo" / "ground_truth" / "*.json"))):
        g = json.loads(Path(p).read_text())
        if g["format"] in FORMATS and g["expected"]["decision"] != "SPLIT":
            by.setdefault(g["format"], []).append(Path(p))
    return by


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--per-format", type=int, default=20)
    ap.add_argument("--formats", default=",".join(FORMATS))
    a = ap.parse_args(argv)
    by = files_by_format()
    out_p = ROOT / "results" / "latency_isolated.json"
    live_q = ROOT / ".cache" / "quota.json"
    if not QUOTA.exists() and live_q.exists():
        shutil.copy(live_q, QUOTA)
    rows = json.loads(out_p.read_text()) if out_p.exists() else []
    done = {}
    for r in rows:
        done[r["format"]] = done.get(r["format"], 0) + 1
    last = 0.0
    for fmt in a.formats.split(","):
        files = by.get(fmt) or []
        if not files:
            print("no files for", fmt)
            continue
        i = done.get(fmt, 0)
        while i < a.per_format:
            g = files[i % len(files)]
            tmp = Path(tempfile.mkdtemp(prefix="lat-"))
            # fresh LLM + OCR cache, but the server's quota memory carries over (a running server remembers a 429 across requests)
            (tmp / "cache").mkdir(parents=True)
            if QUOTA.exists():
                shutil.copy(QUOTA, tmp / "cache" / "quota.json")
            env = dict(os.environ, CACHE_DIR=str(tmp / "cache"), RUNTIME_DIR=str(tmp / "rt"), EMAIL_MODE="log", LLM_CACHE_FIRST="0",
                       PADDLE_PDX_DISABLE_MODEL_SOURCE_CHECK="True", PYTHONPATH=str(ROOT))
            wait = GAP_S - (time.time() - last)
            if wait > 0:
                time.sleep(wait)
            p = subprocess.run([sys.executable, "-W", "ignore", "-c", ONE, str(g), str(tmp / "rt" / "lat.db")], env=env, cwd=ROOT,
                               capture_output=True, text=True, timeout=600)
            last = time.time()
            if (tmp / "cache" / "quota.json").exists():
                shutil.copy(tmp / "cache" / "quota.json", QUOTA)
            shutil.rmtree(tmp, ignore_errors=True)
            line = next((x for x in p.stdout.splitlines()[::-1] if x.startswith("{")), None)
            if not line:
                print("FAILED", fmt, g.name, p.stderr[-300:])
                i += 1
                continue
            r = json.loads(line)
            r.update(format=fmt, at=time.strftime("%Y-%m-%d %H:%M:%S"))
            rows.append(r)
            out_p.write_text(json.dumps(rows, indent=1))
            print(fmt, r["case"], r["wall_s"], "s", {k: (v["model"], v["ms"]) for k, v in r["readers"].items()}, flush=True)
            i += 1
    report(rows)


def report(rows):
    L = ["| Format | n | p50 (s) | p95 (s) | LLM call p50 (s) | Models used |", "|---|---|---|---|---|---|"]
    for fmt in FORMATS:
        rs = [r for r in rows if r["format"] == fmt and all(not v.get("cached") for v in r["readers"].values())]
        if not rs:
            continue
        w = sorted(r["wall_s"] for r in rs)
        llm_ms = sorted(max((v.get("ms") or 0) for v in r["readers"].values()) / 1000 for r in rs)
        models = {}
        for r in rs:
            for v in r["readers"].values():
                models[v["model"]] = models.get(v["model"], 0) + 1
        L.append(f"| {fmt} | {len(rs)} | {st.median(w):.1f} | {w[min(len(w) - 1, int(round(0.95 * (len(w) - 1))))]:.1f} | {st.median(llm_ms):.1f} | "
                 + ", ".join(f"{k} {v}" for k, v in sorted(models.items(), key=lambda x: -x[1])) + " |")
    (ROOT / "results" / "latency_isolated.md").write_text("\n".join(L) + "\n")
    print("\n".join(L))


if __name__ == "__main__":
    main()
