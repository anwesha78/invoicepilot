"""Verification: arithmetic, reader agreement (merge of OCR-based and vision extractions)."""
from __future__ import annotations

from rapidfuzz import fuzz

from .grounding import KINDS, PageIndex, ground_value
import re

from .normalize import money, norm_id, valid_gstin, valid_iban, valid_ifsc, valid_swift


def _tol(x: float) -> float:
    return 0.02 + abs(x) * 0.00005


def arithmetic(ext: dict) -> list[dict]:
    """Return list of checks {check, ok, expected, got, fields}."""
    out = []
    lines = ext.get("line_items") or []
    for i, ln in enumerate(lines):
        exp = money(ln["quantity"] * ln["unit_price"])
        ok = abs(exp - ln["amount"]) <= _tol(exp) + 0.01
        out.append(dict(check=f"line {i + 1}: qty x price = amount", ok=ok, expected=exp, got=ln["amount"],
                        fields=[f"line_items.{i}.quantity", f"line_items.{i}.unit_price", f"line_items.{i}.amount"]))
    charges = sum(c["amount"] for c in ext.get("extra_charges") or [])
    disc = abs(ext.get("discount") or 0.0)
    lines_sum = money(sum(l["amount"] for l in lines) + charges)
    if ext.get("subtotal") is not None:
        # a discount row may sit before or after the subtotal: accept either layout
        cands = [lines_sum] + ([money(lines_sum - disc)] if disc else [])
        best = min(cands, key=lambda c: abs(c - ext["subtotal"]))
        out.append(dict(check="sum(lines) + charges - discount = subtotal", ok=abs(best - ext["subtotal"]) <= _tol(best) + 0.01,
                        expected=best, got=ext["subtotal"], fields=["subtotal", "line_items"]))
    sub = ext.get("subtotal") if ext.get("subtotal") is not None else money(lines_sum - disc)
    if disc and ext.get("subtotal") is not None and abs(ext["subtotal"] - lines_sum) <= 0.01:
        sub = money(lines_sum - disc)          # discount applied after the subtotal row
    if ext.get("prices_include_tax"):
        gross = sub
        rate = ext.get("tax_rate")
        if rate is not None and ext.get("tax_amount") is not None:
            exp = money(gross * rate / (100 + rate))
            out.append(dict(check="gross x rate/(100+rate) = tax (prices incl. tax)", ok=abs(exp - ext["tax_amount"]) <= 1.0 + abs(exp) * 0.0005,
                            expected=exp, got=ext["tax_amount"], fields=["tax_rate", "tax_amount"]))
        if ext.get("total") is not None:
            out.append(dict(check="sum of gross lines = total (prices incl. tax)", ok=abs(gross - ext["total"]) <= _tol(gross) + 0.01,
                            expected=gross, got=ext["total"], fields=["total", "line_items"]))
        return out
    if ext.get("tax_rate") is not None and ext.get("tax_amount") is not None:
        exp = money(sub * ext["tax_rate"] / 100)
        out.append(dict(check="subtotal x tax rate = tax", ok=abs(exp - ext["tax_amount"]) <= 1.0 + abs(exp) * 0.0005,
                        expected=exp, got=ext["tax_amount"], fields=["tax_rate", "tax_amount"]))
    # every printed tax row must be its base x its own stated rate (CGST @ 2.5% must be 2.5% of the taxable value), and the rows must add
    # up to the tax total. Without this, two 2.5% rows charging 6% each pass the rate check (2.5 + 2.5 = 5%, matches the PO): test-v1 error analysis.
    brk = [b for b in ext.get("tax_breakdown") or [] if b.get("rate") is not None and b.get("tax") is not None]
    no_base = [b for b in brk if b.get("taxable") is None]
    if brk and (not no_base or len(brk) <= 2):
        for j, b in enumerate(brk):
            base = b["taxable"] if b.get("taxable") is not None else sub
            exp = money(float(base) * float(b["rate"]) / 100)
            out.append(dict(check=f"tax row {j + 1}: base x {float(b['rate']):g}% = tax", ok=abs(exp - b["tax"]) <= 1.0 + abs(exp) * 0.0005,
                            expected=exp, got=b["tax"], fields=["tax_breakdown", "tax_amount"]))
        if ext.get("tax_amount") is not None:
            srow = money(sum(float(b["tax"]) for b in brk))
            out.append(dict(check="sum of tax rows = tax total", ok=abs(srow - ext["tax_amount"]) <= _tol(srow) + 0.01,
                            expected=srow, got=ext["tax_amount"], fields=["tax_breakdown", "tax_amount"]))
    if ext.get("total") is not None and ext.get("tax_amount") is not None:
        exp = money(sub + ext["tax_amount"])
        out.append(dict(check="subtotal + tax = total", ok=abs(exp - ext["total"]) <= _tol(exp) + 0.01,
                        expected=exp, got=ext["total"], fields=["total", "subtotal", "tax_amount"]))
    return out


def failing_fields(checks: list[dict]) -> list[str]:
    f = []
    for c in checks:
        if not c["ok"]:
            f += [x for x in c["fields"] if x not in f]
    return f


def rebuild_missing(ext: dict) -> list[dict]:
    """Rebuild unreadable/missing totals from lines + tax. Returns list of fills."""
    fills = []
    lines = ext.get("line_items") or []
    if not lines:
        return fills
    charges = sum(c["amount"] for c in ext.get("extra_charges") or [])
    if ext.get("subtotal") is None:
        ext["subtotal"] = money(sum(l["amount"] for l in lines) + charges)
        fills.append(dict(field="subtotal", value=ext["subtotal"], source="computed", how="sum of line amounts + charges"))
    if ext.get("prices_include_tax"):
        if ext.get("total") is None:
            ext["total"] = ext["subtotal"]
            fills.append(dict(field="total", value=ext["total"], source="computed", how="sum of gross lines (prices incl. tax)"))
        if ext.get("tax_amount") is None and ext.get("tax_rate") is not None:
            ext["tax_amount"] = money(ext["total"] * ext["tax_rate"] / (100 + ext["tax_rate"]))
            fills.append(dict(field="tax_amount", value=ext["tax_amount"], source="computed", how="gross x rate/(100+rate)"))
        return fills
    if ext.get("tax_amount") is None and ext.get("tax_rate") is not None:
        ext["tax_amount"] = money(ext["subtotal"] * ext["tax_rate"] / 100)
        fills.append(dict(field="tax_amount", value=ext["tax_amount"], source="computed", how="subtotal x tax rate"))
    if ext.get("total") is None and ext.get("tax_amount") is not None:
        ext["total"] = money(ext["subtotal"] + ext["tax_amount"])
        fills.append(dict(field="total", value=ext["total"], source="computed", how="subtotal + tax (arithmetic rebuild)"))
    return fills


# ---------------- reader agreement ----------------
def _same(kind: str, a, b) -> bool:
    if a is None or b is None:
        return a is None and b is None
    if kind in ("number", "rate"):
        return abs(float(a) - float(b)) < 0.006
    if kind == "id":
        return norm_id(a) == norm_id(b)
    if kind in ("date", "currency"):
        return str(a) == str(b)
    return fuzz.token_set_ratio(str(a).lower(), str(b).lower()) >= 90


def _getp(d, path):
    cur = d
    for p in path.split("."):
        cur = cur.get(p) if isinstance(cur, dict) else None
    return cur


def _setp(d, path, v):
    parts = path.split(".")
    cur = d
    for p in parts[:-1]:
        cur = cur.setdefault(p, {})
    cur[parts[-1]] = v


def _valid(path: str, v) -> bool | None:
    """Structural validity of an identifier (None = no validator for this field)."""
    if v in (None, ""):
        return None
    s = re.sub(r"\s", "", str(v)).upper()
    if path == "bank.ifsc":
        return valid_ifsc(s)
    if path == "bank.swift":
        return valid_swift(s)
    if path == "bank.account_number":
        return bool(re.fullmatch(r"\d{6,20}", s)) or valid_iban(s)
    if path == "vendor_tax_id" and len(s) == 15 and s[:2].isdigit():
        return valid_gstin(s)
    return None


def merge_readers(a: dict | None, b: dict | None, idx: PageIndex) -> tuple[dict, dict]:
    """a = OCR-text extraction, b = vision extraction. Returns (merged, agreement map path -> status).

    status: agree | single | resolved_grounding | resolved_arithmetic | disagree
    """
    if a is None and b is None:
        return {}, {}
    if a is None or b is None:
        only = a or b
        return only, {p: "single" for p in KINDS}
    merged = {k: v for k, v in a.items()}
    merged["bank"] = dict(a.get("bank") or {})
    agree = {}
    for path, kind in KINDS.items():
        va, vb = _getp(a, path), _getp(b, path)
        if _same(kind, va, vb):
            agree[path] = "agree"
            continue
        xa, xb = _valid(path, va), _valid(path, vb)
        if xa is not None and xb is not None and xa != xb:      # exactly one reader produced a structurally valid identifier
            if xb:
                _setp(merged, path, vb)
            agree[path] = "resolved_validation"
            agree[path + ".__alt"] = va if xb else vb
            continue
        ga = ground_value(idx, kind, va) if va not in (None, "") else None
        gb = ground_value(idx, kind, vb) if vb not in (None, "") else None
        if va in (None, "") and gb:
            _setp(merged, path, vb)
            agree[path] = "resolved_grounding"
        elif vb in (None, "") and ga:
            agree[path] = "resolved_grounding"
        elif ga and not gb:
            agree[path] = "resolved_grounding"
        elif gb and not ga:
            _setp(merged, path, vb)
            agree[path] = "resolved_grounding"
        else:
            agree[path] = "disagree"
            agree[path + ".__alt"] = vb
    # lines: pick the set that is internally consistent and sums to the agreed subtotal
    la, lb = a.get("line_items") or [], b.get("line_items") or []

    def consistent(lines, ext):
        if not lines:
            return False
        ok_lines = all(abs(money(l["quantity"] * l["unit_price"]) - l["amount"]) <= 0.05 + abs(l["amount"]) * 0.0001 for l in lines)
        s = money(sum(l["amount"] for l in lines) + sum(c["amount"] for c in ext.get("extra_charges") or []))
        sub = merged.get("subtotal")
        return ok_lines and (sub is None or abs(s - sub) <= 0.05 + abs(s) * 0.0001)

    if len(la) == len(lb) and all(_same("number", x["quantity"], y["quantity"]) and _same("number", x["unit_price"], y["unit_price"])
                                  and _same("number", x["amount"], y["amount"]) for x, y in zip(la, lb)):
        agree["line_items"] = "agree"
        # item codes: prefer grounded one
        for x, y in zip(la, lb):
            if not _same("id", x.get("item_code"), y.get("item_code")) and y.get("item_code") and ground_value(idx, "id", y["item_code"]):
                x["item_code"] = y["item_code"]
    else:
        ca, cb = consistent(la, a), consistent(lb, b)
        if ca and not cb:
            agree["line_items"] = "resolved_arithmetic"
        elif cb and not ca:
            merged["line_items"] = lb
            merged["extra_charges"] = b.get("extra_charges") or []
            agree["line_items"] = "resolved_arithmetic"
        elif ca and cb:
            agree["line_items"] = "resolved_arithmetic"   # both consistent; keep OCR-based (grounded) set
        else:
            agree["line_items"] = "disagree"
    return merged, agree


def resolve_amount_disagreements(ext: dict, agree: dict) -> list[dict]:
    """Readers disagree on subtotal / tax / total: keep the reading that makes the arithmetic close; if neither does, drop it so
    rebuild_missing recomputes it from the lines (labelled 'computed'). Returns notes."""
    notes = []
    for path in ("subtotal", "tax_amount", "total"):
        if agree.get(path) != "disagree":
            continue
        alt = agree.get(path + ".__alt")
        cur = ext.get(path)

        def n_bad(v):
            e = dict(ext)
            e[path] = v
            return sum(1 for c in arithmetic(e) if not c["ok"]), len(arithmetic(e))

        options = [(n_bad(v)[0], i, v) for i, v in enumerate((cur, alt)) if v is not None]
        options.sort()
        if options and options[0][0] == 0 and (len(options) == 1 or options[1][0] > 0):
            ext[path] = options[0][2]
            agree[path] = "resolved_arithmetic"
            notes.append(dict(field=path, chose=options[0][2], rejected=[o[2] for o in options[1:]], why="only reading consistent with the other amounts"))
        elif agree.get("line_items") in ("agree", "resolved_arithmetic"):
            ext[path] = None
            agree[path] = "rebuilt"
            notes.append(dict(field=path, chose=None, rejected=[cur, alt], why="readers disagree and neither reading is consistent; rebuilt from lines"))
    return notes


def prove_quantities(ext: dict, prov: dict) -> list[dict]:
    """A line quantity not found on the page (not printed, or OCR missed a small number) that equals amount / unit price exactly, where
    both ARE on the page, is proven by arithmetic: returned as a 'computed' fill instead of failing grounding (test-v1 error analysis)."""
    def seen(p):
        return bool(p and (p.get("grounded") or p.get("corroborated")))
    out = []
    for i, ln in enumerate(ext.get("line_items") or []):
        pq = prov.get(f"line_items.{i}.quantity")
        if pq and not seen(pq) and seen(prov.get(f"line_items.{i}.unit_price")) and seen(prov.get(f"line_items.{i}.amount")) and \
                ln.get("unit_price") and ln.get("quantity") and ln.get("amount") is not None and \
                abs(ln["quantity"] * ln["unit_price"] - ln["amount"]) <= 0.011:
            out.append(dict(field=f"line_items.{i}.quantity", value=ln["quantity"], source="computed",
                            how="not found on the page; equals amount / unit price exactly"))
    return out


# ---------------- amount proof (test-v2 error analysis, t2-084) ----------------
_LINE_AMOUNT = re.compile(r"line_items\.\d+\.amount")


def is_critical_amount(path: str) -> bool:
    return path in ("subtotal", "tax_amount", "total") or bool(_LINE_AMOUNT.fullmatch(path))


def prove_amounts(ext: dict, prov: dict, checks: list[dict]) -> list[str]:
    """Reader agreement alone is not grounding: two readers can infer the same number that is not printed (a crop removed the amounts
    column, both computed quantity x price). A critical amount (line amount, subtotal, tax, total) counts only if it is located on the
    page, or proven by arithmetic from values that ARE located on the page:
      * line amount = quantity x unit price, both located;
      * subtotal = sum of the line amounts (each located or proven), or total - tax with the total located;
      * tax = what the arithmetic checks expect from a located-or-proven subtotal;
      * total = subtotal + tax, and only if the subtotal or every line amount is itself printed and located. Quantity x price proves
        what the lines would cost, not what the vendor billed, so a total is never derived from derived amounts alone.
    Proven amounts are marked in prov (how + corroborated). Returns the critical amounts that are neither located nor proven."""
    def loc(p):
        v = prov.get(p)
        return bool(v and (v.get("grounded") or v.get("source") == "human"))

    def seen(p):
        v = prov.get(p)
        return loc(p) or bool(v and v.get("proof"))

    def mark(p, how):
        prov.setdefault(p, dict(grounded=False, page=None, bbox=None, source="invoice")).update(proof=how, corroborated=True, how=how)

    lines = ext.get("line_items") or []
    amt_paths = [f"line_items.{i}.amount" for i, ln in enumerate(lines) if ln.get("amount") is not None]
    for i, ln in enumerate(lines):
        p = f"line_items.{i}.amount"
        q, u, a = ln.get("quantity"), ln.get("unit_price"), ln.get("amount")
        if a is None or seen(p) or q is None or u is None:
            continue
        if loc(f"line_items.{i}.quantity") and loc(f"line_items.{i}.unit_price") and abs(money(q * u) - a) <= 0.011:
            mark(p, "not found on the page; equals quantity x unit price, both printed on the page")
    arith_ok = bool(checks) and all(c["ok"] for c in checks)
    sub, tax, tot = ext.get("subtotal"), ext.get("tax_amount"), ext.get("total")
    lines_seen = bool(amt_paths) and all(seen(p) for p in amt_paths)
    lines_loc = bool(amt_paths) and all(loc(p) for p in amt_paths)
    if arith_ok:
        for _ in range(2):          # subtotal <-> tax <-> total can unlock each other once
            if sub is not None and not seen("subtotal"):
                if lines_seen:
                    mark("subtotal", "not found on the page; equals the sum of the line amounts")
                elif loc("total") and (tax is None or seen("tax_amount")):
                    mark("subtotal", "not found on the page; equals the printed total minus tax")
            sub_ok = seen("subtotal") if sub is not None else lines_seen
            if tax is not None and not seen("tax_amount") and sub_ok:
                mark("tax_amount", "not found on the page; equals the tax the arithmetic checks expect from the subtotal")
            if tot is not None and not seen("total") and sub_ok and (tax is None or seen("tax_amount")) and (loc("subtotal") or lines_loc):
                mark("total", "not legible on the page; equals subtotal + tax, with the subtotal (or every line amount) printed")
    # subtotal-sum proof (dev-051: OCR missed some line amounts and the unit prices on a mildly blurred page). Line amounts not found on
    # the page count as proven only if (a) each equals its reader's quantity x unit price exactly, (b) together with the located line
    # amounts (and charges) they sum exactly to a subtotal that IS printed and located, and (c) the total is printed and located, or
    # equals the located subtotal + tax. The billed amounts stay anchored to printed figures, so a crop that removes the subtotal holds.
    missing = [i for i, ln in enumerate(lines) if ln.get("amount") is not None and not seen(f"line_items.{i}.amount")]
    if missing and sub is not None and loc("subtotal") and tot is not None and seen("total"):
        each = all(lines[i].get("quantity") is not None and lines[i].get("unit_price") is not None
                   and abs(money(lines[i]["quantity"] * lines[i]["unit_price"]) - lines[i]["amount"]) <= 0.011 for i in missing)
        charges = sum(c.get("amount") or 0 for c in ext.get("extra_charges") or [])
        total_sum = money(sum(ln["amount"] for ln in lines if ln.get("amount") is not None) + charges)
        if each and abs(total_sum - sub) <= 0.011:
            for i in missing:
                mark(f"line_items.{i}.amount", "not found on the page; equals quantity x unit price, and with the other lines sums exactly "
                                               "to the printed subtotal")
    paths = amt_paths + [k for k, v in (("subtotal", sub), ("tax_amount", tax), ("total", tot)) if v is not None]
    return [p for p in paths if not seen(p)]
