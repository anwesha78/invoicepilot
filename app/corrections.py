"""Safe auto-correction and fills from TRUSTED data only. Every change is labelled with its source.

Auto-correct only when exactly one candidate exists AND vendor + lines + amount match exactly; otherwise -> review.
"""
from __future__ import annotations

import re
from datetime import date, timedelta

from rapidfuzz.distance import Levenshtein

from .match import Ctx, find_po_by_ref, match_line, po_rows, runtime_billed
from .normalize import name_sim, norm_id, parse_date, valid_gstin

LOOK = {"O": "0", "o": "0", "D": "0", "l": "1", "I": "1", "i": "1", "|": "1", "S": "5", "s": "5", "B": "8", "Z": "2"}


def fix_lookalikes(s: str | None) -> str | None:
    """In tokens that contain digits, map OCR look-alike letters (O/l/I/S/B/Z) to digits."""
    if not s:
        return s

    def fix(tok: str) -> str:
        if not any(ch.isdigit() for ch in tok):
            return tok
        letters = [ch for ch in tok if ch.isalpha() or ch == "|"]
        digits = sum(ch.isdigit() for ch in tok)
        if re.fullmatch(r"[A-Za-z]\d{3,}", tok):   # single leading letter + digits is a prefix (S1234), not a look-alike
            return tok
        if letters and all(ch in LOOK for ch in letters) and len(letters) <= digits:
            # keep a leading alpha prefix such as 'INV' or 'PO' (handled by token split), map the rest
            return "".join(LOOK.get(ch, ch) for ch in tok)
        return tok
    return "".join(fix(t) for t in re.split(r"([^A-Za-z0-9|]+)", s))


def po_lines_match(lines: list[dict], pl: list[dict], db, po_id) -> bool:
    if not lines or not pl:
        return False
    billed = runtime_billed(db, po_id)
    for ln in lines:
        p, how, _ = match_line(ln, pl)
        if not p or abs(float(p["unit_price"]) - float(ln.get("unit_price") or 0)) > 0.011:
            return False
        rem = float(p["qty"]) - float(p["qty_billed_to_date"]) - billed.get(int(p["line_no"]), 0)
        if float(ln.get("quantity") or 0) - rem > 1e-6 and float(ln.get("quantity") or 0) > float(p["qty"]):
            return False
    return True


def po_fit(lines: list[dict], pl: list[dict], db, po_id) -> str | None:
    """'full'  = every invoice line matches a distinct PO line (item + price) with qty == remaining qty, and no PO line is left open;
    'lines' = every invoice line matches (item + price) within remaining qty; None otherwise."""
    if not po_lines_match(lines, pl, db, po_id):
        return None
    billed = runtime_billed(db, po_id)
    used = set()
    for ln in lines:
        p, _, _ = match_line(ln, pl)
        rem = float(p["qty"]) - float(p["qty_billed_to_date"]) - billed.get(int(p["line_no"]), 0)
        if abs(rem - float(ln.get("quantity") or 0)) > 1e-6 or p["line_no"] in used:
            return "lines"
        used.add(p["line_no"])
    open_left = [p for p in pl if p["line_no"] not in used and
                 float(p["qty"]) - float(p["qty_billed_to_date"]) - billed.get(int(p["line_no"]), 0) > 1e-6]
    return "lines" if open_left else "full"


def unique_by_fit(fits: dict) -> str | None:
    """Tiered uniqueness: exactly one 'full' fit wins; else exactly one candidate that fits at all."""
    full = [k for k, v in fits.items() if v == "full"]
    if len(full) == 1:
        return full[0]
    anyfit = [k for k, v in fits.items() if v]
    return anyfit[0] if len(anyfit) == 1 else None


def correct_po(ctx: Ctx, ext: dict) -> dict | None:
    """Printed PO not found -> look-alike fix -> edit-distance / truncation candidates of THIS vendor whose lines match exactly."""
    printed = ext.get("po_number")
    if not printed or not ctx.vendor:
        return None
    fixed = fix_lookalikes(printed)
    if fixed != printed:
        hit = find_po_by_ref(ctx.db, fixed)
        if hit:
            return dict(po_id=hit, kind="lookalike", candidates=[hit])
    t = norm_id(fixed)
    cands = []
    for r in ctx.db.q("SELECT DISTINCT po_id FROM pos WHERE vendor_id=?", (ctx.vendor["vendor_id"],)):
        c = norm_id(r["po_id"])
        if Levenshtein.distance(c, t) <= 2 or (len(t) >= 5 and c.startswith(t)):
            cands.append(r["po_id"])
    lines = ext.get("line_items") or []
    fits = {c: po_fit(lines, po_rows(ctx.db, c), ctx.db, c) for c in cands}
    pick = unique_by_fit(fits)
    # Uniqueness is judged on content over ALL the vendor's open POs, not only over the spelling look-alikes: if another open PO fits
    # the invoice just as well, the spelling alone would decide, which is a guess -> no correction, a person picks (test-v1 error analysis).
    every = {r["po_id"]: po_fit(lines, po_rows(ctx.db, r["po_id"]), ctx.db, r["po_id"])
             for r in ctx.db.q("SELECT DISTINCT po_id FROM pos WHERE vendor_id=? AND status='open'", (ctx.vendor["vendor_id"],))}
    rivals = [c for c, f in every.items() if f and c != pick and (f == fits.get(pick) or fits.get(pick) != "full")]
    if pick and rivals:
        return dict(po_id=None, kind="typo", candidates=[pick] + rivals, exact=[pick] + rivals, fits=fits, ambiguous_content=True)
    return dict(po_id=pick, kind="typo", candidates=cands, exact=[c for c, f in fits.items() if f], fits=fits)


def correct_date(ctx: Ctx, iso: str | None) -> tuple[str | None, dict | None, str | None]:
    """Return (value, correction, problem). Impossible date -> problem. Far-future year typo -> unique fix if within PO window."""
    if not iso:
        return None, None, "missing"
    d = parse_date(iso)
    if d is None:
        return None, None, f"impossible date '{iso}'"
    if d > ctx.today + timedelta(days=45):
        cands = []
        for y in {ctx.today.year, ctx.today.year - 1}:
            try:
                c = d.replace(year=y)
            except ValueError:
                continue
            lo = parse_date(ctx.po_lines[0]["po_date"]) if ctx.po_lines else ctx.today - timedelta(days=365)
            if lo and lo <= c <= ctx.today:
                cands.append(c)
        if len(cands) == 1:
            return cands[0].isoformat(), dict(field="invoice_date", **{"from": iso, "to": cands[0].isoformat()}, why="year typo; unique date in PO window"), None
        return None, None, f"implausible date '{iso}'"
    return iso, None, None


TO_LETTER = {"0": "O", "1": "I", "5": "S", "8": "B", "2": "Z"}
LETTER_ALT = {"O": "QD", "Q": "O", "D": "O", "U": "V", "V": "U"}
# OCR confusion sets used ONLY for master-confirmed GSTIN repair (checksum + vendor-master match make wider sets safe)
ALTS = {"S": "58", "5": "S", "8": "BS", "B": "8", "O": "0QD", "0": "OD", "Q": "O0", "D": "0O", "I": "1L", "1": "IL", "L": "1I",
        "Z": "2", "2": "Z", "G": "6", "6": "G", "U": "V", "V": "U"}


def fix_tax_id(tid: str | None, known: set | None = None) -> str | None:
    """GSTIN look-alike repair. Candidates = single/double look-alike swaps (digit<->letter) at any position.
    Accepted only if exactly ONE candidate has a valid check character AND (when `known` is given) it is a GSTIN in the vendor master.
    A deliberately invalid GSTIN (wrong check char) therefore stays invalid and is held (D0.5)."""
    if not tid or valid_gstin(tid):
        return tid
    alt = norm_id(tid)
    if len(alt) != 15:
        return tid
    pos = [i for i, c in enumerate(alt) if c in ALTS]
    cands = set()
    def swaps(c):
        return [x for x in ALTS.get(c, "") if x != c]
    for i in pos:
        for x in swaps(alt[i]):
            c1 = alt[:i] + x + alt[i + 1:]
            if valid_gstin(c1):
                cands.add(c1)
            for j in pos:
                if j > i:
                    for y in swaps(alt[j]):
                        c2 = c1[:j] + y + c1[j + 1:]
                        if valid_gstin(c2):
                            cands.add(c2)
    if known is not None:
        cands &= {norm_id(k) for k in known if k}
    return cands.pop() if len(cands) == 1 else tid


def tax_id_correction_allowed(read: str | None, fixed: str | None, readings: list) -> bool:
    """A look-alike repair of a tax ID is allowed only if it leaves the check character as read, or every reader (at least two) read
    the repaired value. A GSTIN that fails its check as read is otherwise never 'corrected' to a valid (master) value: it is held under
    D0.5 and the vendor is asked (5e: an invalid GSTIN is never paid). Test-v2 error analysis, t2-100: printed check '0', read 'O',
    repaired O -> D to the master GSTIN, approved."""
    r, f = norm_id(read), norm_id(fixed)
    if len(r) == len(f) == 15 and r[14] == f[14]:
        return True
    rs = [norm_id(x) for x in readings if x]
    return len(rs) >= 2 and all(x == f for x in rs)


def vendor_name_correction(ctx: Ctx, ext: dict) -> dict | None:
    v = ctx.vendor
    if not v or not ext.get("vendor_name"):
        return None
    s = name_sim(ext["vendor_name"], v["legal_name"])
    if s < 99 and ctx.vendor_match.get("method") in ("tax_id", "name_fuzzy", "bank_account"):
        from rapidfuzz import fuzz
        if fuzz.ratio(ext["vendor_name"].lower(), v["legal_name"].lower()) < 97:
            return dict(field="vendor_name", **{"from": ext["vendor_name"], "to": v["legal_name"]}, why=f"matched by {ctx.vendor_match.get('method')}")
    return None


def due_from_terms(inv_date: str | None, terms: str | None) -> str | None:
    d = parse_date(inv_date)
    if not d:
        return None
    m = re.search(r"net\s*(\d+)", (terms or "").lower())
    days = int(m.group(1)) if m else (0 if terms and "receipt" in terms.lower() else 30)
    return (d + timedelta(days=days)).isoformat()


def discount_terms(terms: str | None) -> tuple[float, int] | None:
    m = re.search(r"(\d+(?:\.\d+)?)\s*/\s*(\d+)\s*net", (terms or "").lower())
    return (float(m.group(1)), int(m.group(2))) if m else None


def today() -> date:
    return date.today()


_INVNO_LABEL = re.compile(r"(?i)^\s*(?:tax\s+)?(?:invoice|bill|inv|document|doc|credit\s*note|rechnung(?:s)?|facture)\s*"
                          r"(?:no\.?|number|num\.?|#|nr\.?|n°|nummer)?\s*[:#.]?\s*(.*)$")
_NOT_INVNO = re.compile(r"(?i)\b(date|datum|po|order|irn|ack|period|to|from|total|amount)\b")


def labelled_invoice_no(text: str) -> str | None:
    """Deterministic fallback when the reader returned no invoice number: an explicit invoice/bill-number label with the value on the
    same line or the next line. Returns None unless exactly one candidate exists."""
    lines = [l.strip() for l in text.splitlines()]
    cands = []
    for i, l in enumerate(lines):
        segs = re.split(r"\s{3,}", l)
        for j, seg in enumerate(segs):
            m = _INVNO_LABEL.match(seg)
            if not m or _NOT_INVNO.search(seg.split(":")[0]) or not re.search(r"(?i)(no|number|num|#|nr|n°|nummer)", seg.split(":")[0]):
                continue
            val = m.group(1).strip()
            if not val and j + 1 < len(segs):
                val = segs[j + 1].strip()
            elif not val and i + 1 < len(lines):
                val = re.split(r"\s{3,}", lines[i + 1])[0].strip()
            tok = val.split()[0] if val else ""
            if re.fullmatch(r"[A-Z0-9][A-Za-z0-9/\-_.]{2,30}", tok) and re.search(r"\d", tok):
                cands.append(tok)
    cands = list(dict.fromkeys(cands))
    return cands[0] if len(cands) == 1 else None
