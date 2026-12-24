"""Evaluation campaign within free-tier limits, after the frozen test sets (v1, v2, v3 each ran with eval.run).

The reader benchmark (dev scans) and FATURA (50 invoices x clean + degraded) alternate batch by batch until both complete or
the reporting deadline (25 Dec 2026 23:59 IST) passes; then it stops for good and whatever is incomplete is reported as partial
with its exact n. LLM answers are cached on disk; a reading that failed only because of quota is DEFERRED, never scored.
Nothing here changes the pipeline.

  nohup caffeinate -i .venv/bin/python -m eval.campaign > results/campaign.log 2>&1 &
  make pause-eval / make resume-eval      # around a demo recording (stops the process at once, so no quota is used)
  kill $(cat results/campaign.pid)        # stop
"""
from __future__ import annotations

import json
import os
import sys
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from app import config, llm, pipeline  # noqa: E402

STATE = config.RESULTS / "campaign.json"
NOTES = config.RESULTS / "progress.md"


def _state() -> dict:
    return json.loads(STATE.read_text()) if STATE.exists() else dict(stage="test", batches=[])


def _save(s):
    STATE.write_text(json.dumps(s, indent=1))


def _note(lines: list[str]):
    head = f"### {datetime.now():%Y-%m-%d %H:%M}"
    with NOTES.open("a") as f:
        f.write("\n".join([head, *lines, ""]) + "\n")
    print("\n".join([head, *lines]), flush=True)


IST = timezone(timedelta(hours=5, minutes=30))
DEADLINE = datetime.fromisoformat(os.environ.get("CAMPAIGN_DEADLINE", "2026-12-25T23:59:00+05:30")).timestamp()
PAUSE = config.RESULTS / "campaign.pause"     # `make pause-eval` creates it (demo recording); `make resume-eval` removes it


def _paused_wait():
    while PAUSE.exists() and time.time() < DEADLINE:
        time.sleep(30)


def run_bench(s):
    from eval import bench
    meta = bench.main(["--deadline", str(DEADLINE)])
    _note([f"(b) reader benchmark: {meta['cases']} dev scans, {meta['deferred_calls']} reader calls deferred for quota"
           + (f", {meta.get('not_run')} not run (deadline)" if meta.get("not_run") else "") + "."])
    return meta["complete"]


def run_fatura(s):
    from eval import fatura_eval
    meta = fatura_eval.run(per_template=1, deadline=DEADLINE)
    _note([f"(c) FATURA (50 invoices x clean + degraded): {meta['deferred']} readings deferred for quota, {meta['not_run']} not run."])
    return meta["complete"]


def _render():
    from eval import metrics
    for sp in ("test", "test_v2", "test_v3"):     # re-render the reports with Tables 5c / 6 appended (no case is re-run or re-scored)
        metrics.main(["--split", sp])


def main():
    """After the test sets: the reader benchmark and FATURA alternate batch by batch until both complete or the reporting
    deadline (25 Dec 2026 23:59 IST) passes. Nothing runs after the deadline; what is incomplete is reported as partial with its n."""
    config.RESULTS.mkdir(exist_ok=True)
    (config.RESULTS / "campaign.pid").write_text(str(os.getpid()))
    s = _state()
    fns = dict(bench=run_bench, fatura=run_fatura)
    done = set(s.get("complete_stages", []))
    while time.time() < DEADLINE and not {"bench", "fatura"} <= done:
        for st in ("bench", "fatura"):
            _paused_wait()
            if st in done or time.time() >= DEADLINE:
                continue
            t0 = datetime.now().isoformat(timespec="seconds")
            try:
                complete = fns[st](s)
            except Exception as e:  # noqa: BLE001 - keep the campaign alive; the note records the failure
                _note([f"{st}: batch failed with {type(e).__name__}: {str(e)[:200]}."])
                complete = False
            s["batches"].append(dict(stage=st, started=t0, ended=datetime.now().isoformat(timespec="seconds"), complete=complete))
            if complete:
                done.add(st)
            s["complete_stages"] = sorted(done)
            _save(s)
            _render()
        if not {"bench", "fatura"} <= done:
            chain = ([config.TEXT_LLM] if "bench" not in done else []) + (pipeline.TEXT_FALLBACKS if "fatura" not in done else [])
            until = min(DEADLINE, max(time.time() + 1800, min(llm.exhausted_until(c) for c in chain)))
            while time.time() < until:
                time.sleep(min(300, max(1, until - time.time())))
    s["stage"] = "done"
    _save(s)
    _render()
    _note(["Campaign finished: " + ("benchmark and FATURA complete." if {"bench", "fatura"} <= done else
           f"reporting deadline reached; incomplete parts reported as partial (complete: {', '.join(sorted(done)) or 'none'}). No runs after this.")])


if __name__ == "__main__":
    main()
