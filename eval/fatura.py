"""FATURA (Limam et al. 2023, arXiv:2311.11856) - external check of FIELD accuracy only.
Licence: CC BY 4.0 (Zenodo record 10371464). Attribution in README. Files stay in data/external/ (git-ignored).

  python -m eval.fatura download     # FATURA2.zip (~691 MB) + md5 check
  python -m eval.fatura subset       # stratified ~200 invoices across 50 templates, clean + degraded copies
  python -m eval.fatura run          # extract + score field accuracy -> results/fatura.json / fatura.md

Decisions are NOT evaluated on FATURA (it has no POs, GRNs, vendor master or payment history); only field reading.
"""
from __future__ import annotations

import hashlib
import json
import random
import sys
import urllib.request
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

EXT = ROOT / "data" / "external" / "fatura"
URL = "https://zenodo.org/records/10371464/files/FATURA2.zip?download=1"
MD5 = "4c9404462f22c5241eb1a290a02eb2a2"
SEED = 7


def download():
    EXT.mkdir(parents=True, exist_ok=True)
    z = EXT / "FATURA2.zip"
    if not z.exists():
        print(f"downloading {URL} -> {z}")
        urllib.request.urlretrieve(URL, z)
    h = hashlib.md5()
    with open(z, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    assert h.hexdigest() == MD5, f"md5 mismatch: {h.hexdigest()}"
    print("md5 ok")
    out = EXT / "raw"
    if not out.exists():
        with zipfile.ZipFile(z) as zf:
            zf.extractall(out)
    print("extracted to", out)


if __name__ == "__main__":
    cmd = sys.argv[1] if len(sys.argv) > 1 else "download"
    if cmd == "download":
        download()
    else:
        from eval import fatura_eval
        getattr(fatura_eval, cmd)()
