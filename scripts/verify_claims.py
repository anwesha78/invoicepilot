"""Recompute README / interview-note claims about test v3 from results/ (nothing typed by hand).

  .venv/bin/python scripts/verify_claims.py

Sources: results/cases/test_v3/*.json (one file per case, as scored) and the two logs of the single v3 run,
results/logs/test_v3_pass1.log (the --run-test-v3-once pass) and results/logs/test_v3_skip_done.log (the --skip-done
batches that ran only the cases deferred for quota).
"""
from __future__ import annotations

import json
import re
from collections import Counter, defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
CASES = ROOT / "results" / "cases" / "test_v3"
LOGS = ROOT / "results" / "logs"
LINE = re.compile(r"^(OK|XX|--) (t3-\S+)\s+(.*)$")


def cases() -> dict[str, dict]:
    return {p.stem: json.loads(p.read_text()) for p in sorted(CASES.glob("*.json"))}


def correct(c) -> bool:
    """Same definition as eval/metrics.py: the decision equals the expected decision."""
    return c["decision"] == c["gt"]["expected"]["decision"]


def text_model(c) -> str:
    """Same definition as eval/metrics.py Table 7b: the text reader on text PDFs, the OCR+text reader on scans."""
    rd = c.get("readers") or {}
    r = rd.get("text") or rd.get("ocr") or {}
    return (r.get("model") if r.get("ok") else None) or "no text/OCR reading"


def log_cases(name: str) -> dict[str, str]:
    out = {}
    for ln in (LOGS / name).read_text().splitlines():
        m = LINE.match(ln)
        if m:
            out[m.group(2)] = m.group(1)          # last status wins
    return out


def main():
    cs = cases()
    print(f"test v3 case files: {len(cs)}")

    # 1. per-format correctness
    print("\n1. Decision correctness by format (ok = decision equals the ground truth)")
    by = defaultdict(lambda: [0, 0])
    for c in cs.values():
        f = c["gt"]["format"]
        by[f][0] += correct(c)
        by[f][1] += 1
    for f in ("photo", "scan150", "born_digital"):
        k, n = by[f]
        print(f"   {f:13s} {k} of {n}   wrong: {[c['case_id'] for c in cs.values() if c['gt']['format'] == f and not correct(c)]}")

    # 2. deferred cases
    p1 = log_cases("test_v3_pass1.log")
    deferred = sorted(cid for cid, st in p1.items() if st == "--")
    decided1 = sorted(cid for cid, st in p1.items() if st != "--")
    p2 = log_cases("test_v3_skip_done.log")
    print("\n2. Deferred cases")
    print(f"   pass 1 (--run-test-v3-once): {len(decided1)} decided, {len(deferred)} deferred")
    print(f"   --skip-done batches ran {len(p2)} cases; same set as the deferred ones: {sorted(p2) == deferred}")
    print(f"   any pass-1 decided case re-run: {bool(set(p2) & set(decided1))}")
    ok28 = sum(correct(cs[c]) for c in deferred)
    print(f"   correct among the {len(deferred)} deferred (from case files): {ok28} of {len(deferred)}; "
          f"wrong: {[c for c in deferred if not correct(cs[c])]}")
    mix_def = Counter(text_model(cs[c]) for c in deferred)
    mix_rest = Counter(text_model(cs[c]) for c in decided1)
    print(f"   text/OCR reader, deferred {len(deferred)}: {dict(mix_def)}")
    print(f"   text/OCR reader, other {len(decided1)}: {dict(mix_rest)}")
    g120 = [c for c in cs if text_model(cs[c]) == "groq:openai/gpt-oss-120b"]
    print(f"   gpt-oss-120b text reads: {len(g120)}; inside the deferred set: {sum(c in deferred for c in g120)}")
    ok1 = sum(correct(cs[c]) for c in decided1)
    print(f"   pass-1 correct: {ok1} of {len(decided1)}")

    # 3. list-price cost: needs token counts per call and a cited price list
    print("\n3. List-price cost equivalent")
    keys = set()

    def walk(o):
        if isinstance(o, dict):
            for k, v in o.items():
                if "token" in k.lower():
                    keys.add(k)
                walk(v)
        elif isinstance(o, list):
            for v in o:
                walk(v)
    for c in cs.values():
        walk(c)
    print(f"   token-count fields in the case files: {sorted(keys) or 'none'}")
    print(f"   cost_usd present in {sum('cost_usd' in c for c in cs.values())} case files, but only as a computed total "
          "(tokens x the unsourced PRICES table in app/llm.py; tokens kept only in the git-ignored LLM cache)")
    print("   -> not reproducible from results/: the claim is removed from the README, report and notes")


if __name__ == "__main__":
    main()
