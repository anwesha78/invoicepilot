"""Frozen test sets: any change to a test file, ground truth, its master_extra rows or the shared master CSVs fails these tests.

test v1 = data/eval/test_frozen (evaluated 2026-12-22, final); test v2 = data/eval/test_v2 (generated 2026-12-23 after the v1 error
analysis, before any fix was run on it)."""
import hashlib

import pytest

from app.config import EVAL_DIR, MASTER_DIR

SETS = {"test_frozen": 254, "test_v2": 126}


@pytest.mark.parametrize("name", SETS)
def test_frozen_test_set_unchanged(name):
    folder = EVAL_DIR / name
    manifest = (folder / "MANIFEST.sha256").read_text().strip().splitlines()
    assert len(manifest) >= 60 * 2
    for line in manifest:
        digest, rel = line.split("  ", 1)
        path = MASTER_DIR / rel.split("/", 1)[1] if rel.startswith("master/") else folder / rel
        assert hashlib.sha256(path.read_bytes()).hexdigest() == digest, f"frozen file changed: {name}/{rel}"


@pytest.mark.parametrize("name,n", SETS.items())
def test_frozen_set_size(name, n):
    assert len(list((EVAL_DIR / name / "ground_truth").glob("*.json"))) == n


def test_v2_shares_no_vendor_or_amount_with_dev_or_v1():
    import csv
    import json
    v2 = {r["legal_name"] for r in csv.DictReader(open(EVAL_DIR / "test_v2" / "master_extra" / "vendors.csv"))}
    old = {r["legal_name"] for r in csv.DictReader(open(MASTER_DIR / "vendors.csv"))}
    dev_extra = EVAL_DIR / "dev" / "master_extra" / "vendors.csv"
    if dev_extra.exists():
        old |= {r["legal_name"] for r in csv.DictReader(open(dev_extra))}
    assert not v2 & old

    def totals(folder):
        return {json.loads(p.read_text())["fields"].get("total") for p in (EVAL_DIR / folder / "ground_truth").glob("*.json")} - {None}
    assert not totals("test_v2") & (totals("dev") | totals("test_frozen"))
