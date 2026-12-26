"""Deterministic normalisation helpers shared by generator, pipeline and rules."""
from __future__ import annotations

import hashlib
import re
import unicodedata
from datetime import date, datetime

from rapidfuzz import fuzz

LEGAL_SUFFIXES = r"\b(pvt|private|ltd|limited|llp|inc|gmbh|sas|sa|llc|co|company|corp|corporation|industries|plc)\b\.?"


def sha256_bytes(b: bytes) -> str:
    return hashlib.sha256(b).hexdigest()


def norm_invoice_no(s: str | None) -> str:
    """Strip prefixes/punctuation/leading zeros/case: 'INV-000123' == 'inv/123' == '#123'."""
    if not s:
        return ""
    s = s.upper()
    s = re.sub(r"^(INVOICE|INV|BILL|TAX|NO|NUM|#|\s)+", "", s)
    groups = re.findall(r"[A-Z]+|\d+", s)          # split before dropping punctuation
    return "".join(((g.lstrip("0") or "0") if g.isdigit() else g) for g in groups)


def invoice_seq(s: str | None) -> int | None:
    """Trailing integer of an invoice number (for sequential-number checks)."""
    if not s:
        return None
    m = re.findall(r"\d+", s)
    return int(m[-1]) if m else None


def norm_name(s: str | None) -> str:
    if not s:
        return ""
    s = unicodedata.normalize("NFKD", s).encode("ascii", "ignore").decode().lower()
    s = s.replace("&", " and ")
    s = re.sub(LEGAL_SUFFIXES, " ", s)
    s = re.sub(r"[^a-z0-9 ]", " ", s)
    return re.sub(r"\s+", " ", s).strip()


def name_sim(a: str | None, b: str | None) -> float:
    if not a or not b:
        return 0.0
    na, nb = norm_name(a), norm_name(b)
    # OCR may drop or add spaces: also compare spacing-insensitively
    return float(max(fuzz.token_set_ratio(na, nb), fuzz.ratio(na.replace(" ", ""), nb.replace(" ", ""))))


def norm_id(s: str | None) -> str:
    return re.sub(r"[^A-Z0-9]", "", (s or "").upper())


def norm_account(s: str | None) -> str:
    return norm_id(s)


def parse_date(s) -> date | None:
    if not s:
        return None
    if isinstance(s, date):
        return s
    s = str(s).strip()
    for fmt in ("%Y-%m-%d", "%d/%m/%Y", "%d.%m.%Y", "%m/%d/%Y", "%d-%m-%Y", "%d %b %Y", "%d %B %Y", "%b %d, %Y", "%B %d, %Y",
                "%d-%b-%Y", "%d-%B-%Y", "%Y/%m/%d", "%d %b, %Y", "%b %d %Y", "%d-%b-%y", "%d/%m/%y"):
        try:
            return datetime.strptime(s, fmt).date()
        except ValueError:
            pass
    return None


def money(x) -> float:
    return round(float(x or 0.0) + 1e-9, 2)


def fingerprint(vendor_id: str, po: str | None, lines: list[dict], total: float) -> str:
    """Content fingerprint: vendor + PO + sorted (item, qty, price) + total."""
    parts = sorted(
        f"{norm_id(l.get('item_code')) or norm_name(l.get('description'))[:30]}|{float(l.get('quantity') or 0):.3f}|{float(l.get('unit_price') or 0):.2f}"
        for l in lines
    )
    raw = f"{vendor_id}|{norm_id(po)}|{'#'.join(parts)}|{money(total):.2f}"
    return hashlib.sha256(raw.encode()).hexdigest()[:24]


def number_tokens(text: str) -> set[float]:
    """All numbers in a text in both 1,234.56 and 1.234,56 styles."""
    out: set[float] = set()
    for tok in re.findall(r"\d[\d.,' ]*\d|\d", text):
        tok = tok.replace(" ", "").replace("'", "")
        cands = []
        if "," in tok and "." in tok:
            if tok.rfind(",") > tok.rfind("."):
                cands.append(tok.replace(".", "").replace(",", "."))
            else:
                cands.append(tok.replace(",", ""))
        elif "," in tok:
            # 1,234 (thousands) or 12,50 (EU decimals) or Indian 1,23,456
            if re.fullmatch(r"\d{1,3}(,\d{2,3})+", tok) and len(tok.split(",")[-1]) == 3:
                cands.append(tok.replace(",", ""))
            cands.append(tok.replace(",", "."))
            cands.append(tok.replace(",", ""))
        elif "." in tok:
            cands.append(tok)
            if re.fullmatch(r"\d{1,3}(\.\d{3})+", tok):
                cands.append(tok.replace(".", ""))
        else:
            cands.append(tok)
        for c in cands:
            try:
                out.add(round(float(c), 2))
            except ValueError:
                pass
    return out


def gstin_checksum(first14: str) -> str:
    chars = "0123456789ABCDEFGHIJKLMNOPQRSTUVWXYZ"
    total = 0
    for i, c in enumerate(first14):
        p = chars.index(c) * (2 if i % 2 else 1)
        total += p // 36 + p % 36
    return chars[(36 - total % 36) % 36]


def valid_gstin(g: str | None) -> bool:
    g = norm_id(g)
    if not re.fullmatch(r"\d{2}[A-Z]{5}\d{4}[A-Z][1-9A-Z]Z[0-9A-Z]", g):
        return False
    return gstin_checksum(g[:14]) == g[14]


def valid_ifsc(s: str | None) -> bool:
    return bool(re.fullmatch(r"[A-Z]{4}0[A-Z0-9]{6}", norm_id(s)))


def valid_swift(s: str | None) -> bool:
    return bool(re.fullmatch(r"[A-Z]{4}[A-Z]{2}[A-Z0-9]{2}([A-Z0-9]{3})?", norm_id(s)))


def iban_check(country: str, bban: str) -> str:
    rearr = bban + country + "00"
    digits = "".join(str(int(c, 36)) for c in rearr)
    return f"{98 - int(digits) % 97:02d}"


def valid_iban(s: str | None) -> bool:
    s = norm_id(s)
    if not re.fullmatch(r"[A-Z]{2}\d{2}[A-Z0-9]{10,30}", s):
        return False
    rearr = s[4:] + s[:4]
    return int("".join(str(int(c, 36)) for c in rearr)) % 97 == 1


HOMOGLYPHS = str.maketrans({"0": "o", "1": "l", "3": "e", "5": "s", "|": "l"})


def domain_skeleton(d: str) -> str:
    d = (d or "").lower().strip()
    d = d.replace("rn", "m").replace("vv", "w")
    d = d.translate(HOMOGLYPHS)
    d = d.replace("-", "")
    return d


def registrable(domain: str) -> str:
    """Strip subdomains; keep last 2 labels (3 for co.in/co.uk style)."""
    parts = (domain or "").lower().strip(".").split(".")
    if len(parts) >= 3 and parts[-2] in ("co", "com", "org", "net", "ac", "gov"):
        return ".".join(parts[-3:])
    return ".".join(parts[-2:])


def levenshtein(a: str, b: str) -> int:
    from rapidfuzz.distance import Levenshtein
    return Levenshtein.distance(a, b)


_DOC_TITLE_TAIL = re.compile(r"\s*[-–—|:,]?\s*\b(tax\s+invoice|commercial\s+invoice|proforma\s+invoice|invoice|bill\s+of\s+supply|credit\s+note|"
                             r"debit\s+note)\s*$", re.I)


def strip_doc_title(name: str | None) -> str | None:
    """'Nilgiri Fresh Foods - TAX INVOICE' -> 'Nilgiri Fresh Foods': a title printed on the seller's line can be read into the name
    (hosted suite H05). Only a trailing document title is removed; a name that is nothing but a title is left as read."""
    if not name:
        return name
    out = _DOC_TITLE_TAIL.sub("", name).strip(" -–—|:,")
    return out or name
