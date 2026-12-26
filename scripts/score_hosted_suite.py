"""Score a hosted-suite run against tests/fixtures/hosted_suite/expected.json (expectations written before any run).

  python scripts/score_hosted_suite.py results/hosted_suite/cloud-r1 [--md]

Counts the three outcomes that must never happen on a live upload: a real invoice REJECTED, a false APPROVE, a crash.
A HOLD where APPROVED was expected is a safe miss (a person looks), reported separately.
"""
from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
EXP = ROOT / "tests" / "fixtures" / "hosted_suite" / "expected.json"


def norm(s):
    return re.sub(r"[^A-Z0-9]", "", str(s or "").upper())


def score(run_dir: Path):
    rows = []
    for e in json.loads(EXP.read_text()):
        f = run_dir / (Path(e["file"]).stem + ".json")
        if not f.exists():
            rows.append(dict(e, got="MISSING", ok=False, verdict="missing", why="", fields="-"))
            continue
        r = json.loads(f.read_text())
        got = r["decision"]
        docs = r.get("docs") or []
        failed = {x.split(":")[0] for d in docs for x in d.get("failed", [])}
        reasons_ok = all(x in failed for x in e["reasons"])
        if got == "SPLIT":
            reasons_ok = len(docs) == len(e.get("truth") or docs)
        ok = got == e["expected"] and reasons_ok
        # fields: invoice number + total for every document that has truth
        fields = "-"
        if e.get("truth"):
            bad = [] if len(docs) == len(e["truth"]) else ["document count"]
            for d, t in zip(docs, e["truth"]):
                x = d["ext"]
                if norm(x.get("invoice_number")) != norm(t["invoice_number"]):
                    bad.append(f"invoice_number {x.get('invoice_number')!r}")
                if x.get("total") is None or abs(x["total"] - t["total"]) > 0.02:
                    bad.append(f"total {x.get('total')}")
                if t.get("vendor_name") and norm(x.get("vendor_name")) != norm(t["vendor_name"]):
                    bad.append(f"vendor_name {x.get('vendor_name')!r}")
                if t.get("currency") and x.get("currency") != t["currency"]:
                    bad.append(f"currency {x.get('currency')}")
                if t.get("invoice_date") and x.get("invoice_date") != t["invoice_date"]:
                    bad.append(f"invoice_date {x.get('invoice_date')}")
            fields = "y" if not bad else "n: " + "; ".join(bad)
        verdict = "ok" if ok else (
            "CRASH" if got in ("CRASH", "ERROR") else
            "WRONG REJECT" if got == "REJECTED" and e["real_invoice"] and e["expected"] != "REJECTED" else
            "FALSE APPROVE" if got == "APPROVED" and e["expected"] != "APPROVED" else
            "safe miss" if got == "HOLD" and e["expected"] in ("APPROVED", "REJECTED") else
            "reason differs" if got == e["expected"] else "mismatch")
        why = (r.get("reason") or "")
        rows.append(dict(e, got=got, ok=ok, verdict=verdict, why=why, fields=fields, failed=sorted(failed), wall=r.get("wall_s")))
    return rows


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("run_dir")
    ap.add_argument("--md", action="store_true")
    a = ap.parse_args()
    rows = score(Path(a.run_dir))
    if a.md:
        print("| File | Expected | Got | Verdict | Fields | Reason (short) |")
        print("|---|---|---|---|---|---|")
    for x in rows:
        short = re.sub(r"\s+", " ", x["why"])[:150].replace("|", "/")
        if a.md:
            print(f"| {x['file']} | {x['expected']} {'+'.join(x['reasons'])} | {x['got']} | {x['verdict']} | {x['fields']} | {short} |")
        else:
            print(f"{x['file'][:36]:37}{x['expected']:9}{x['got']:9}{x['verdict']:15}{x['fields'][:3]:3}{','.join(x.get('failed') or [])[:40]:41}{short[:90]}")
    n = len(rows)
    c = lambda v: sum(1 for x in rows if x["verdict"] == v)  # noqa: E731
    print(f"\n{n} files: {c('ok')} as expected; wrong REJECT {c('WRONG REJECT')}, false APPROVE {c('FALSE APPROVE')}, crash {c('CRASH')}, "
          f"safe miss {c('safe miss')}, reason differs {c('reason differs')}, other mismatch {c('mismatch')}, missing {c('missing')}; "
          f"fields correct {sum(1 for x in rows if x['fields'] == 'y')}/{sum(1 for x in rows if x['fields'] != '-')}")
    for x in rows:
        if x["fields"].startswith("n"):
            print(f"  fields wrong in {x['file']}: {x['fields'][3:]}")
    return rows


if __name__ == "__main__":
    sys.exit(main() and 0)
