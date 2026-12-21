"""Matching: vendor (tax ID / RapidFuzz name), PO (explicit or inferred), GRN, payment history."""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date

from rapidfuzz import fuzz

from . import config
from .db import DB
from .normalize import name_sim, norm_account, norm_id, norm_name, parse_date


@dataclass
class Ctx:
    db: DB
    vendors: list[dict]
    vendor: dict | None = None
    vendor_match: dict = field(default_factory=dict)
    po_id: str | None = None
    po_lines: list[dict] = field(default_factory=list)
    po_source: str = "none"          # invoice | inferred | none | human
    po_finder: dict = field(default_factory=dict)
    po_vendor_mismatch: bool = False
    grn: dict = field(default_factory=dict)           # line_no -> received qty
    billed_runtime: dict = field(default_factory=dict)  # line_no -> qty billed by earlier runs
    amendments: list[dict] = field(default_factory=list)
    today: date = field(default_factory=date.today)

    def contacts(self, role: str) -> list[dict]:
        return self.db.q("SELECT * FROM contacts WHERE role=?", (role,))

    def contact(self, cid: str) -> dict | None:
        return self.db.q1("SELECT * FROM contacts WHERE contact_id=?", (cid,))


def match_vendor(ext: dict, vendors: list[dict]) -> tuple[dict | None, dict]:
    tid = norm_id(ext.get("vendor_tax_id"))
    by_tax = next((v for v in vendors if tid and norm_id(v["tax_id"]) == tid), None)
    scored = sorted(((name_sim(ext.get("vendor_name"), v["legal_name"]), v) for v in vendors), key=lambda x: -x[0])
    best_score, best = scored[0] if scored else (0, None)
    ev = dict(tax_id=ext.get("vendor_tax_id"), tax_match=by_tax["vendor_id"] if by_tax else None,
              name=ext.get("vendor_name"), name_match=best["vendor_id"] if best else None, name_score=round(best_score, 1),
              runner_up=round(scored[1][0], 1) if len(scored) > 1 else None)
    if by_tax and best and best_score >= config.VENDOR_MATCH_MIN and best["vendor_id"] != by_tax["vendor_id"]:
        if (best.get("entity_id") or best["vendor_id"]) == (by_tax.get("entity_id") or by_tax["vendor_id"]):
            ev["method"] = "tax_id+name"          # duplicate vendor records of one entity: take the record named on the invoice
            return best, ev
        ev["conflict"] = True        # tax ID of one vendor, name of another
        return None, ev
    if by_tax:
        ev["method"] = "tax_id"
        return by_tax, ev
    if best and best_score >= config.VENDOR_MATCH_MIN:
        ev["method"] = "name_fuzzy"
        return best, ev
    ev["method"] = "none"
    return None, ev


def po_rows(db: DB, po_id: str) -> list[dict]:
    return db.q("SELECT * FROM pos WHERE po_id=? ORDER BY line_no", (po_id,))


def find_po_by_ref(db: DB, ref: str | None) -> str | None:
    if not ref:
        return None
    t = norm_id(ref)
    for r in db.q("SELECT DISTINCT po_id FROM pos"):
        if norm_id(r["po_id"]) == t:
            return r["po_id"]
    return None


def runtime_billed(db: DB, po_id: str) -> dict:
    out = {}
    for r in db.q("SELECT line_no, SUM(qty) q FROM po_billing WHERE po_id=? GROUP BY line_no", (po_id,)):
        out[int(r["line_no"])] = float(r["q"] or 0)
    return out


def grn_received(db: DB, po_id: str) -> dict:
    out = {}
    for r in db.q("SELECT line_no, SUM(qty_received) q FROM grn WHERE po_id=? GROUP BY line_no", (po_id,)):
        out[int(r["line_no"])] = float(r["q"] or 0)
    return out


def match_line(ln: dict, po_lines: list[dict]) -> tuple[dict | None, str, float]:
    code = norm_id(ln.get("item_code"))
    if code:
        for p in po_lines:
            if norm_id(p["item_code"]) == code:
                return p, "item_code", 100.0
    best, score = None, 0.0
    for p in po_lines:
        s = fuzz.token_set_ratio(norm_name(ln.get("description")), norm_name(p["description"]))
        if s > score:
            best, score = p, s
    if best and score >= 80:
        return best, "description_fuzzy", score
    return None, "unmatched", score


def po_finder(db: DB, vendor_id: str, ext: dict, inv_date: date | None) -> dict:
    """Score open POs of the vendor: items (0.45), amount vs remaining (0.30), date (0.10), balance sufficient (0.15)."""
    lines = ext.get("line_items") or []
    sub = sum(l["amount"] for l in lines)
    cands = []
    for r in db.q("SELECT DISTINCT po_id FROM pos WHERE vendor_id=? AND status='open'", (vendor_id,)):
        pl = po_rows(db, r["po_id"])
        billed_rt = runtime_billed(db, r["po_id"])
        matched = [match_line(l, pl)[0] for l in lines]
        exact_items = sum(1 for l, p in zip(lines, matched) if p and abs(float(p["unit_price"]) - l["unit_price"]) < 0.006)
        item_score = (sum(1 for p in matched if p) / max(len(lines), 1)) * 0.6 + (exact_items / max(len(lines), 1)) * 0.4
        remaining = sum((float(p["qty"]) - float(p["qty_billed_to_date"]) - billed_rt.get(int(p["line_no"]), 0)) * float(p["unit_price"]) for p in pl)
        amt_score = max(0.0, 1 - abs(remaining - sub) / max(sub, 1)) if remaining > 0 else 0.0
        bal_ok = all(p and (float(p["qty"]) - float(p["qty_billed_to_date"]) - billed_rt.get(int(p["line_no"]), 0)) >= l["quantity"] - 1e-6
                     for l, p in zip(lines, matched)) if lines else False
        pdate = parse_date(pl[0]["po_date"])
        date_score = 1.0 if (inv_date and pdate and 0 <= (inv_date - pdate).days <= 180) else 0.3
        score = 0.45 * item_score + 0.30 * amt_score + 0.10 * date_score + 0.15 * (1.0 if bal_ok else 0.0)
        cands.append(dict(po_id=r["po_id"], score=round(score, 3), items=round(item_score, 2), amount=round(amt_score, 2),
                          date=date_score, balance_ok=bal_ok, remaining=round(remaining, 2),
                          exact=bool(lines) and exact_items == len(lines) and bal_ok))
    from .corrections import po_fit, unique_by_fit
    for c in cands:
        c["fit"] = po_fit(lines, po_rows(db, c["po_id"]), db, c["po_id"])
    cands.sort(key=lambda c: (-(c["fit"] == "full"), -(c["fit"] is not None), -c["score"]))
    top = cands[0] if cands else None
    gap = (top["score"] - cands[1]["score"]) if len(cands) > 1 else 1.0
    # unique = exactly one PO fits the invoice exactly (tiered: full fit, else the only fit); the score only ranks for the reviewer
    chosen = unique_by_fit({c["po_id"]: c["fit"] for c in cands})
    unique = bool(chosen and next(c for c in cands if c["po_id"] == chosen)["score"] >= config.PO_FINDER_MIN_SCORE - 0.15)
    return dict(candidates=cands[:5], chosen=chosen if unique else None, unique=unique, gap=round(gap, 3))


def build_ctx(db: DB, ext: dict, today: date) -> Ctx:
    vendors = db.q("SELECT * FROM vendors")
    ctx = Ctx(db=db, vendors=vendors, today=today)
    ctx.vendor, ctx.vendor_match = match_vendor(ext, vendors)
    po = find_po_by_ref(db, ext.get("po_number"))
    if po:
        ctx.po_id, ctx.po_source = po, "invoice"
    elif ctx.vendor and not ext.get("po_number"):
        f = po_finder(db, ctx.vendor["vendor_id"], ext, parse_date(ext.get("invoice_date")))
        ctx.po_finder = f
        if f["unique"]:
            ctx.po_id, ctx.po_source = f["chosen"], "inferred"
    if ctx.po_id:
        ctx.po_lines = po_rows(db, ctx.po_id)
        if ctx.vendor and ctx.po_lines and ctx.po_lines[0]["vendor_id"] != ctx.vendor["vendor_id"]:
            ctx.po_vendor_mismatch = True
        ctx.grn = grn_received(db, ctx.po_id)
        ctx.billed_runtime = runtime_billed(db, ctx.po_id)
        ctx.amendments = db.q("SELECT * FROM po_amendments WHERE po_id=?", (ctx.po_id,))
    return ctx


def same_account(a: str | None, b: str | None) -> bool:
    return bool(a) and bool(b) and norm_account(a) == norm_account(b)
