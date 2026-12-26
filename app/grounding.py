"""Grounding: every extracted value must be found in the page text (text layer or OCR) -> page + bbox."""
from __future__ import annotations

import re
from datetime import date

from rapidfuzz import fuzz

from .normalize import norm_id, number_tokens, parse_date


class PageIndex:
    def __init__(self, pages: list[dict]):
        self.pages = pages
        self.lines = []  # (page, [words])
        for p in pages:
            ws = sorted(p["words"], key=lambda w: ((w["y0"] + w["y1"]) / 2, w["x0"]))
            cur: list[dict] = []
            for w in ws:
                if cur and abs((w["y0"] + w["y1"]) / 2 - (cur[-1]["y0"] + cur[-1]["y1"]) / 2) > max(w["y1"] - w["y0"], 0.004) * 0.55:
                    self.lines.append((p["page"], sorted(cur, key=lambda x: x["x0"])))
                    cur = []
                cur.append(w)
            if cur:
                self.lines.append((p["page"], sorted(cur, key=lambda x: x["x0"])))
        self.full_text = "\n".join(" ".join(w["text"] for w in ws) for _, ws in self.lines)
        self._nums = [(pg, w, number_tokens(w["text"].replace("%", ""))) for pg, ws in self.lines for w in ws]

    @staticmethod
    def _box(ws):
        return [min(w["x0"] for w in ws), min(w["y0"] for w in ws), max(w["x1"] for w in ws), max(w["y1"] for w in ws)]

    def find_id(self, value: str):
        t = norm_id(value)
        if not t:
            return None
        for pg, ws in self.lines:
            for i in range(len(ws)):
                acc = ""
                for j in range(i, min(i + 9, len(ws))):      # an IBAN printed in groups of 4 is up to 9 words (34 characters)
                    acc += norm_id(ws[j]["text"])
                    if acc == t or (len(t) >= 6 and t in acc and j == i):
                        return pg, self._box(ws[i:j + 1])
                    if len(acc) > len(t) + 8:
                        break
        return None

    def find_number(self, value: float, near_page: int | None = None):
        if value is None:
            return None
        v = round(float(value), 2)
        hits = [(pg, w) for pg, w, nums in self._nums if any(abs(n - v) < 0.006 for n in nums)]
        if not hits:
            # numbers split across words, e.g. "1 234,56" or "INR 1,650.00"
            for pg, ws in self.lines:
                for i in range(len(ws) - 1):
                    if any(abs(n - v) < 0.006 for n in number_tokens(ws[i]["text"] + ws[i + 1]["text"])):
                        return pg, self._box(ws[i:i + 2])
            return None
        pg, w = hits[0]
        return pg, self._box([w])

    def find_date(self, iso: str):
        d = parse_date(iso)
        if not d:
            return None
        for pg, ws in self.lines:
            for i in range(len(ws)):
                for k in (1, 2, 3):
                    chunk = " ".join(x["text"] for x in ws[i:i + k]).strip(",.:; ")
                    if _date_eq(chunk, d):
                        return pg, self._box(ws[i:i + k])
        return None

    def find_text(self, value: str, min_score: int = 88):
        if not value:
            return None
        best, arg = 0, None
        for pg, ws in self.lines:
            line = " ".join(w["text"] for w in ws)
            s = fuzz.partial_ratio(value.lower(), line.lower())
            if s > best:
                best, arg = s, (pg, ws)
        if best < min_score:
            return None
        pg, ws = arg
        toks = set(re.findall(r"\w+", value.lower()))
        sel = [w for w in ws if set(re.findall(r"\w+", w["text"].lower())) & toks] or ws
        return pg, self._box(sel)

    def find_currency(self, code: str):
        sym = {"INR": ["INR", "₹", "Rs"], "EUR": ["EUR", "€"], "USD": ["USD", "$"], "GBP": ["GBP", "£"]}.get(code, [code])
        for pg, ws in self.lines:
            for w in ws:
                if any(s in w["text"] for s in sym):
                    return pg, self._box([w])
        return None


def _date_eq(s: str, d: date) -> bool:
    for cand in (s, s.replace(" ", "")):
        p = parse_date(cand)
        if p == d:
            return True
    # ambiguous dd/mm vs mm/dd: accept either reading
    m = re.fullmatch(r"(\d{1,2})[/.-](\d{1,2})[/.-](\d{4})", s)
    if m:
        a, b, y = map(int, m.groups())
        return (y, b, a) == (d.year, d.month, d.day) or (y, a, b) == (d.year, d.month, d.day)
    return False


KINDS = {
    "vendor_name": "text", "vendor_tax_id": "id", "invoice_number": "id", "invoice_date": "date", "due_date": "date",
    "po_number": "id", "currency": "currency", "subtotal": "number", "tax_rate": "rate", "tax_amount": "number", "total": "number",
    "payment_terms": "text", "billing_period": "text",
    "bank.account_holder": "text", "bank.account_number": "id", "bank.ifsc": "id", "bank.swift": "id", "bank.bank_name": "text",
}


def ground_value(idx: PageIndex, kind: str, value):
    if value in (None, "", []):
        return None
    if kind == "id":
        return idx.find_id(str(value))
    if kind == "number":
        return idx.find_number(value)
    if kind == "rate":
        hit = idx.find_number(value)
        if hit:
            return hit
        return idx.find_number(round(float(value) / 2, 2))  # CGST + SGST split
    if kind == "date":
        return idx.find_date(value)
    if kind == "currency":
        return idx.find_currency(value)
    return idx.find_text(str(value))


def ground_all(ext: dict, idx: PageIndex) -> dict:
    """Return provenance map: path -> {grounded, page, bbox}."""
    prov = {}
    for path, kind in KINDS.items():
        v = _get(ext, path)
        if v in (None, ""):
            continue
        hit = ground_value(idx, kind, v)
        prov[path] = dict(grounded=bool(hit), page=hit[0] if hit else None, bbox=hit[1] if hit else None)
    for i, ln in enumerate(ext.get("line_items", [])):
        for f, kind in (("item_code", "id"), ("quantity", "number"), ("unit_price", "number"), ("amount", "number"), ("description", "text")):
            v = ln.get(f)
            if v in (None, ""):
                continue
            hit = ground_value(idx, kind, v)
            prov[f"line_items.{i}.{f}"] = dict(grounded=bool(hit), page=hit[0] if hit else None, bbox=hit[1] if hit else None)
    for i, ch in enumerate(ext.get("extra_charges", [])):
        hit = ground_value(idx, "number", ch.get("amount"))
        prov[f"extra_charges.{i}.amount"] = dict(grounded=bool(hit), page=hit[0] if hit else None, bbox=hit[1] if hit else None)
    return prov


def _get(d: dict, path: str):
    cur = d
    for p in path.split("."):
        if isinstance(cur, list):
            cur = cur[int(p)] if int(p) < len(cur) else None
        elif isinstance(cur, dict):
            cur = cur.get(p)
        else:
            return None
        if cur is None:
            return None
    return cur
