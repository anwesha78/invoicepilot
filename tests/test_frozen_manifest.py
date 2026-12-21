"""The test set is frozen: any change to a test file, ground truth or master CSV fails this test."""
import hashlib

from app.config import EVAL_DIR, MASTER_DIR


def test_frozen_test_set_unchanged():
    folder = EVAL_DIR / "test_frozen"
    manifest = (folder / "MANIFEST.sha256").read_text().strip().splitlines()
    assert len(manifest) >= 60 * 2
    for line in manifest:
        digest, rel = line.split("  ", 1)
        path = MASTER_DIR / rel.split("/", 1)[1] if rel.startswith("master/") else folder / rel
        assert hashlib.sha256(path.read_bytes()).hexdigest() == digest, f"frozen file changed: {rel}"


def test_frozen_set_size():
    n = len(list((EVAL_DIR / "test_frozen" / "ground_truth").glob("*.json")))
    assert n >= 60
