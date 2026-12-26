"""Hosted robustness suite (post-evaluation, 2026-12-26): replays the recorded model answers offline, in cloud mode, the hosted config.

Files: tests/fixtures/hosted_suite/ (T00-T09 from hosted use, H01-H33 made by scripts/make_hosted_suite.py); expectations written
before any run: expected.json. Recorded answers: tests/fixtures/hosted_suite/llm/ and scan/ (LLM_RECORD_DIR of the final run); final decisions:
results/hosted_suite/final/. No live call is possible here: the model clients are stubbed to fail, so a missing recording shows up as a
changed decision, not as a silent network call. Skipped when the recordings are absent.

Asserts, per file: no crash, no wrong REJECT of a real invoice, no false APPROVE; and the decision equals the final recorded run.
Never used for any reported evaluation number.
"""
from __future__ import annotations

import json
import shutil
import tempfile
from pathlib import Path

import pytest

from app import config, llm
from app.db import init_db

ROOT = Path(__file__).resolve().parents[1]
HS = ROOT / "tests" / "fixtures" / "hosted_suite"
REC = HS / "llm"
FINAL = ROOT / "results" / "hosted_suite" / "final"
EXP = json.loads((HS / "expected.json").read_text()) if (HS / "expected.json").exists() else []

pytestmark = pytest.mark.skipif(not (REC.exists() and FINAL.exists()), reason="hosted-suite recordings not present")


@pytest.fixture(scope="module")
def env():
    from scripts import run_hosted_suite as R
    mp = pytest.MonkeyPatch()
    tmp = Path(tempfile.mkdtemp(prefix="hs-replay-"))
    (tmp / "cache").mkdir()
    shutil.copytree(REC, tmp / "cache" / "llm")
    if (HS / "scan").exists():                    # recorded scan reads: images replay exactly, whatever OpenCV build runs the test
        shutil.copytree(HS / "scan", tmp / "cache" / "scan")
    mp.setattr(config, "CACHE_DIR", tmp / "cache")
    mp.setattr(config, "UPLOADS", tmp / "up")
    (tmp / "up").mkdir()
    mp.setattr(config, "READER_MODE", "cloud")
    mp.setattr(config, "LLM_RECORD_DIR", "")

    def no_live(provider):
        raise RuntimeError(f"live {provider} call attempted in an offline replay (recording missing)")
    mp.setattr(llm, "_client", no_live)
    mp.setattr(llm, "_throttle", lambda provider: None)
    mp.setattr(llm, "exhausted_until", lambda spec: 0.0)
    clean = tmp / "clean.db"
    init_db(clean)
    yield R, clean, tmp
    mp.undo()
    shutil.rmtree(tmp, ignore_errors=True)


@pytest.mark.parametrize("e", EXP, ids=[e["file"] for e in EXP])
def test_hosted_suite_file(env, e):
    R, clean, tmp = env
    r = R.run_file(HS / e["file"], clean, tmp)
    got = r["decision"]
    assert got != "CRASH", r.get("trace") or r.get("reason")
    assert not (got == "REJECTED" and e["real_invoice"] and e["expected"] != "REJECTED"), f"wrong REJECT: {r.get('reason')}"
    assert not (got == "APPROVED" and e["expected"] != "APPROVED"), f"false APPROVE: {r.get('reason')}"
    final = json.loads((FINAL / (Path(e["file"]).stem + ".json")).read_text())
    assert got == final["decision"], f"decision changed from the recorded final run ({final['decision']}): {r.get('reason')}"
