"""Multi-day evaluation campaign within free-tier limits.

Order: (a) frozen test set -> (b) reader benchmark -> (c) FATURA. Each batch runs until it completes or every model in the
fallback chain is out of quota; then it writes a progress note, sleeps until the earliest quota reset and resumes.
Everything is resumable: LLM answers are cached on disk, finished test cases are skipped, and a case whose reader failed only
because of quota is marked DEFERRED (re-run later, never scored). Nothing here changes the pipeline: no tuning on test.

  nohup caffeinate -i .venv/bin/python -m eval.campaign > results/campaign.log 2>&1 &
  kill $(cat results/campaign.pid)        # stop
"""
from __future__ import annotations

import json
import os
import sys
import time
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from app import config, llm, pipeline  # noqa: E402

STATE = config.RESULTS / "campaign.json"
NOTES = config.RESULTS / "progress.md"
STAGES = ["test", "bench", "fatura"]


def _state() -> dict:
    return json.loads(STATE.read_text()) if STATE.exists() else dict(stage="test", batches=[])


def _save(s):
    STATE.write_text(json.dumps(s, indent=1))


def _note(lines: list[str]):
    head = f"### {datetime.now():%Y-%m-%d %H:%M}"
    with NOTES.open("a") as f:
        f.write("\n".join([head, *lines, ""]) + "\n")
    print("\n".join([head, *lines]), flush=True)


def _wait_reset(chain):
    """Sleep until the earliest model in `chain` may be retried (daily caps are re-probed every 3 h)."""
    until = max(time.time() + 1800, min(llm.exhausted_until(s) for s in chain))   # at least 30 min between batches
    while time.time() < until:
        time.sleep(min(600, until - time.time() + 5))


def _test_counts():
    from eval.run import SPLITS
    gts = sorted(p.name for p in (SPLITS["test"] / "ground_truth").glob("*.json"))
    out = config.RESULTS / "cases" / "test"
    done = deferred = 0
    for g in gts:
        p = out / g
        if p.exists():
            d = json.loads(p.read_text())["decision"]
            done += d not in ("DEFERRED", "ERROR")
            deferred += d == "DEFERRED"
    return len(gts), done, deferred


def run_test(s):
    from eval import metrics, run
    r = run.main(["--split", "test", "--jobs", "2", "--skip-done"])
    metrics.main(["--split", "test"])
    n, done, deferred = _test_counts()
    m = json.loads((config.RESULTS / "metrics.json").read_text())["test"]["table1"]
    _note([f"(a) frozen test: {done}/{n} cases evaluated this far (+{r['total'] - r['deferred']} in this batch), {deferred} deferred for quota.",
           f"Partial numbers (not final): decisions {m['decision_accuracy']['value']:.1%}, fields {m['field_accuracy']['value']:.1%}, "
           f"false approvals {m['false_approvals']['value']}/{m['false_approvals']['n_negatives']}.",
           "Next: " + ("reader benchmark." if done == n else "resume test after the quota resets.")])
    return done == n


def run_bench(s):
    from eval import bench
    meta = bench.main([])
    _note([f"(b) reader benchmark: {meta['cases']} dev scans, {meta['deferred_calls']} reader calls deferred for quota.",
           "Next: " + ("FATURA." if meta["complete"] else "resume benchmark after the quota resets.")])
    return meta["complete"]


def run_fatura(s):
    from eval import fatura_eval, metrics
    meta = fatura_eval.run()
    metrics.main(["--split", "test"])          # re-render report.md with Tables 5c / 6 appended
    _note([f"(c) FATURA: {meta['deferred']} invoices deferred for quota.",
           "Next: " + ("campaign complete; final report in results/report.md." if meta["complete"] else "resume FATURA after the quota resets.")])
    return meta["complete"]


def main():
    config.RESULTS.mkdir(exist_ok=True)
    (config.RESULTS / "campaign.pid").write_text(str(os.getpid()))
    s = _state()
    fns = dict(test=run_test, bench=run_bench, fatura=run_fatura)
    while s["stage"] in fns:
        t0 = datetime.now().isoformat(timespec="seconds")
        try:
            complete = fns[s["stage"]](s)
        except Exception as e:  # noqa: BLE001 - keep the campaign alive; the note records the failure
            _note([f"{s['stage']}: batch failed with {type(e).__name__}: {str(e)[:200]}; retrying in 30 min."])
            time.sleep(1800)
            continue
        s["batches"].append(dict(stage=s["stage"], started=t0, ended=datetime.now().isoformat(timespec="seconds"), complete=complete))
        if complete:
            s["stage"] = STAGES[STAGES.index(s["stage"]) + 1] if s["stage"] != STAGES[-1] else "done"
            _save(s)
            continue
        _save(s)
        chain = [config.TEXT_LLM] if s["stage"] == "bench" else pipeline.TEXT_FALLBACKS + pipeline.VISION_FALLBACKS
        _wait_reset(chain)
    _note(["Campaign complete."])


if __name__ == "__main__":
    main()
