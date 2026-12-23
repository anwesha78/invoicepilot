"""Frozen test sets: any change to a test file, ground truth, its master_extra rows or the shared master CSVs fails these tests.

test v1 = data/eval/test_frozen (evaluated 2026-12-22, final); test v2 = data/eval/test_v2 (generated 2026-12-23 after the v1 error
analysis, before any fix was run on it); test v3 = data/eval/test_v3 (generated 2026-12-24 after the v2 error analysis, before any v2 fix;
pre-registered as the final evaluation)."""
import hashlib

import pytest

from app.config import EVAL_DIR, MASTER_DIR

SETS = {"test_frozen": 254, "test_v2": 126, "test_v3": 134}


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


def test_v3_shares_no_vendor_or_amount_with_dev_v1_or_v2():
    import csv
    import json
    v3 = {r["legal_name"] for r in csv.DictReader(open(EVAL_DIR / "test_v3" / "master_extra" / "vendors.csv"))}
    old = {r["legal_name"] for r in csv.DictReader(open(MASTER_DIR / "vendors.csv"))}
    for extra in ("dev", "test_v2"):
        old |= {r["legal_name"] for r in csv.DictReader(open(EVAL_DIR / extra / "master_extra" / "vendors.csv"))}
    assert not v3 & old

    def totals(folder):
        return {json.loads(p.read_text())["fields"].get("total") for p in (EVAL_DIR / folder / "ground_truth").glob("*.json")} - {None}
    assert not totals("test_v3") & (totals("dev") | totals("test_frozen") | totals("test_v2"))


@pytest.mark.parametrize("split", ["dev", "test_v3"])
def test_no_two_vendor_records_share_a_legal_name(split):
    """Generator fix after the v2 error analysis (t2-121: WX3 and WX6 were both 'Cedar Ridge Analytics Inc.'). Test v2 is frozen with
    that clash and is therefore not checked here."""
    import csv
    from collections import Counter
    rows = list(csv.DictReader(open(MASTER_DIR / "vendors.csv"))) + list(csv.DictReader(open(EVAL_DIR / split / "master_extra" / "vendors.csv")))
    dup = [n for n, k in Counter(" ".join(r["legal_name"].lower().split()) for r in rows).items() if k > 1]
    assert not dup
