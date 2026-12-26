"""Plain-English explanation of a decision, for people.

Built at read time from the stored decision, the rule results and their evidence. It never changes a decision and never
replaces the stored `reason` (the audit text the evaluation scored); it only says the same thing in sentences:
a one-line headline plus one point per rule that drove the outcome, each tagged with its rule id.
"""
from __future__ import annotations

import re

from .fmt import money, regroup

FIELD_LABEL = {
    "vendor_name": "vendor", "vendor_tax_id": "vendor tax ID", "invoice_number": "invoice number", "invoice_date": "invoice date",
    "due_date": "due date", "po_number": "PO number", "currency": "currency", "billing_period": "billing period", "subtotal": "subtotal",
    "tax_rate": "tax rate", "tax_amount": "tax amount", "total": "total", "amount_in_words": "amount in words",
    "bank.account_holder": "account holder", "bank.account_number": "account number", "bank.ifsc": "IFSC", "bank.swift": "SWIFT",
    "bank.bank_name": "bank name", "unit_price": "unit price", "quantity": "quantity", "amount": "amount", "description": "description",
}


def field_label(key: str) -> str:
    m = re.match(r"line_items\.(\d+)\.(\w+)", key or "")
    if m:
        return f"line {int(m.group(1)) + 1} {FIELD_LABEL.get(m.group(2), m.group(2).replace('_', ' '))}"
    return FIELD_LABEL.get(key, (key or "").replace("bank.", "bank ").replace("_", " "))


def _last4(masked) -> str:
    s = re.sub(r"\W", "", str(masked or ""))
    return "…" + s[-4:] if s else "an unknown account"


def _list(items: list[str]) -> str:
    items = [i for i in items if i]
    if len(items) <= 1:
        return "".join(items)
    return ", ".join(items[:-1]) + " and " + items[-1]


def _sentence(s: str) -> str:
    s = re.sub(r"\s+", " ", (s or "").strip()).rstrip(" ;,")
    if not s:
        return s
    s = s[0].upper() + s[1:]
    return s if s[-1] in ".!?" else s + "."


_MONTHS = "Jan Feb Mar Apr May Jun Jul Aug Sep Oct Nov Dec".split()
_SRC_WORDS = {"terms": "filled from the payment terms", "computed": "computed from the line", "vendor_master": "filled from the vendor master",
              "po": "filled from the PO", "invoice_label": "read from the invoice label"}


def nice_date(v) -> str:
    m = re.match(r"(\d{4})-(\d{2})-(\d{2})$", str(v or ""))
    return f"{int(m.group(3))} {_MONTHS[int(m.group(2)) - 1]} {m.group(1)}" if m else str(v or "")


def _clean(msg: str, cur: str) -> str:
    """Generic tidy-up for any rule message: no '!=', no ';' joins, field keys as words, one money format."""
    s = msg or ""
    s = re.sub(r"(\S+(?: \d+ \w+)?) <- (\w+)", lambda m: f"{m.group(1)} {_SRC_WORDS.get(m.group(2), 'from ' + m.group(2).replace('_', ' '))}", s)
    s = re.sub(r"(\d) deg\b", r"\1°", s)
    s = re.sub(r"\b(\d{4}-\d{2}-\d{2})\b", lambda m: nice_date(m.group(1)), s)
    s = re.sub(r"\s*\(signal only\)", "", s)
    s = re.sub(r"\s*Payment frozen\.?", "", s)
    s = re.sub(r"(\S+(?: '[^']+')?|'[^']+') != master ('[^']+'|\S+)", lambda m: f"{m.group(1)} instead of the verified {m.group(2)}", s)
    s = s.replace("'", "")
    parts = [p.strip().rstrip(".") for p in s.split(";") if p.strip()]
    s = _list(parts) if len(parts) > 1 else (parts[0] if parts else "")
    s = re.sub(r"\b(line_items\.\d+\.\w+|bank\.\w+|[a-z]+_[a-z_]+)\b", lambda m: field_label(m.group(1)) if m.group(1) in FIELD_LABEL or m.group(1).startswith(("line_items.", "bank.")) else m.group(1), s)
    return _sentence(regroup(s, cur))


def _lines(issues, one, many):
    issues = issues or []
    if len(issues) == 1:
        return one(issues[0])
    return many(len(issues), _list([str(i.get("line")) for i in issues[:6]]) + (" and more" if len(issues) > 6 else ""))


def rule_text(r: dict, cur: str, dup_of: str | None = None) -> str:
    """One plain sentence for one failed rule. `dup_of` set -> the headline already names the original invoice."""
    rid, ev, msg = r.get("rule_id", ""), r.get("evidence") or {}, r.get("message") or ""
    M = lambda v: money(v, cur)  # noqa: E731
    try:
        if rid == "D0.2" and r.get("severity") == "hold" and ev.get("conflict") == "proforma":
            return "The page is titled proforma invoice, which is a quote or advance request rather than a payable invoice, so a person checks it."
        if rid == "D0.2" and r.get("severity") == "hold" and ev.get("conflict") == "debit_note":
            return "The page is a debit note, an adjustment to an earlier invoice, so a person checks it against that invoice."
        if rid == "D0.2" and r.get("severity") == "hold" and ev.get("conflict"):
            return _sentence(f"It isn't clear what this document is: the reader classed it as a {str(ev.get('llm')).replace('_', ' ')}, but the page "
                             + ("is titled as an invoice" if "invoice" in (ev.get("titles") or []) else "carries an invoice number"
                                if ev.get("invoice_label") else f"is titled {str(ev['conflict']).replace('_', ' ')}" if ev.get("titles")
                                else "has no title that confirms it")
                             + ", so a person checks it before anything is paid (it is never rejected on a conflict)")
        if rid == "D0.2" and r.get("severity") == "hold":
            return "The page couldn't be read reliably, so whether it is an invoice at all needs a person to check."
        if rid == "D0.2":
            m = re.search(r"\(([^)]+)\)", msg)
            return _sentence(f"The document is a {m.group(1)}, not an invoice, so there is nothing to pay") if m else _clean(msg, cur)
        if rid == "D0.6" and "words" in ev:
            return _sentence(f"The amount in words ({M(ev['words'])}) doesn't match the total in figures ({M(ev['digits'])})")
        if rid == "D1.1":
            return "This exact file was received before." if dup_of else _clean(msg, cur)
        if rid == "D1.2":
            return _sentence(f"The page is a re-scan of {'the same invoice' if dup_of else ev.get('original', 'an earlier invoice')} with the same amount "
                             f"(image distance {ev.get('distance', '?')} of 64)")
        if rid == "D1.3":
            printed = re.search(r"'([^']+)'", msg)
            return _sentence(f"Invoice number {printed.group(1) if printed else ''} is the same number once prefixes and punctuation are ignored"
                             if dup_of else f"Invoice number {printed.group(1) if printed else ''} matches {ev.get('original')} once prefixes and punctuation are ignored")
        if rid == "D1.4":
            return _sentence(f"Same vendor, PO, line items and total{'' if dup_of else ' as ' + str(ev.get('original'))}: a renumbered copy")
        if rid == "D1.5" and "original" in ev:
            return _sentence(f"Very similar to {ev['original']}, dated {nice_date(ev.get('their_date'))}: same PO and an amount within 1% "
                             f"({M(ev.get('our_amount'))} here, {M(ev.get('their_amount'))} there)")
        if rid == "D2.1" and "master" in ev:
            a, b = _last4(ev.get("invoice")), _last4(ev.get("master"))
            if a == b:      # same last 4: show where they differ (masked, with only the differing digits revealed)
                a, b = str(ev.get("invoice")), str(ev.get("master"))
                return _sentence(f"Bank account on the invoice ({a}) doesn't match the verified account ({b}): same last four digits, "
                                 f"different digits earlier")
            return _sentence(f"Bank account on the invoice ({a}) doesn't match the verified account ({b})")
        if rid == "D2.2" and ev.get("issues"):
            bits = []
            for i in ev["issues"]:
                m = re.match(r"(IFSC|SWIFT) (\S+) != master (\S+)", i)
                b = re.match(r"bank '([^']+)' != master '([^']+)'", i)
                if m:
                    bits.append(f"{m.group(1)} {m.group(2)} instead of {m.group(3)}")
                elif b:
                    bits.append(f"{b.group(1)} instead of {b.group(2)}")
                else:
                    bits.append(_clean(i, cur).rstrip("."))
            return _sentence("The routing details differ too: " + _list(bits))
        if rid == "D2.4" and ev.get("registered") and r.get("severity") == "hold":
            how = "one character swapped for a look-alike" if ev.get("homoglyph") else f"{ev.get('distance')} character(s) different"
            return _sentence(f"The sender domain {ev.get('sender')} imitates the registered {ev.get('registered')} ({how})")
        if rid == "D2.5" and ev.get("phrases"):
            return _sentence("Pressure wording on the invoice: " + _list([f"“{p}”" for p in ev["phrases"][:4]]))
        if rid == "D2.6" and ev.get("signals"):
            out = []
            for s in ev["signals"]:
                z = re.match(r"amount z-score ([\d.]+)", s)
                out.append(f"the amount is far above this vendor's usual invoices (z-score {z.group(1)})" if z else s)
            return _sentence(_list(out))
        if rid == "D2.7" and ev.get("owner"):
            owner = re.sub(r"^vendor ", "another vendor, ", re.sub(r"^employee ", "an employee, ", ev["owner"]))
            return _sentence(f"That account is already registered to {owner}")
        if rid == "D3.2":
            return _sentence(_lines(ev.get("issues"),
                lambda i: f"Line {i['line']} ({i['item']}) bills {i['billed']:g}, but only {i['received_unbilled']:g} received are still unbilled",
                lambda n, ls: f"{n} lines bill more than was received and not yet billed (lines {ls})"))
        if rid == "D3.3":
            return _sentence(_lines(ev.get("issues"),
                lambda i: f"Line {i['line']} ({i['item']}) is priced at {M(i['invoice_price'])} against the PO price of {M(i['po_price'])}. "
                          f"The extra {M(i['delta'])} is over the {M(i['allowed'])} tolerance, so the PO price is paid",
                lambda n, ls: f"{n} lines are priced above the PO beyond tolerance (lines {ls}), so the PO price is paid"))
        if rid == "D3.4":
            return _sentence(_lines(ev.get("issues"),
                lambda i: f"Line {i['line']} ({i['item']}): all {i['po_qty']:g} ordered were already billed, so {i['billed']:g} more exceeds the PO",
                lambda n, ls: f"{n} lines were already billed in full against the PO (lines {ls})"))
        if rid == "D3.5" and ev.get("charges"):
            return _sentence("Charges not on the PO are held: " + _list([f"{c['description']} {M(c['amount'])}" for c in ev["charges"]]))
        if rid == "D4.3" and ev.get("ungrounded"):
            u = ev["ungrounded"]
            return _sentence(f"{len(u)} value{'s' if len(u) > 1 else ''} could not be found on the page: " + _list([field_label(x) for x in u[:5]])
                             + (" and more" if len(u) > 5 else ""))
        if rid == "D4.4" and ev.get("disagree"):
            alt = ev.get("alternatives") or {}
            return _sentence("The two readers disagree on the " + _list([field_label(f) + (f" (one read {alt[f]})" if alt.get(f) else "") for f in ev["disagree"]])
                             + ", so no value can be picked safely")
        if rid == "D4.6" and ev.get("missing"):
            ref = re.search(r"internal ref (\S+?)\.?$", msg)
            miss = _list([field_label(m["field"]) for m in ev["missing"]])
            why = "isn't printed and " if all(m.get("why") == "not printed" for m in ev["missing"]) else ""
            return _sentence(f"The {miss} {why}can't be filled from trusted data, so the vendor has been asked for it"
                             + (f" (internal ref {ref.group(1)})" if ref else ""))
        if rid == "D4.7" and ev.get("candidates") and r.get("severity") == "hold":
            c = [x["po_id"] for x in ev["candidates"][:3]]
            printed = re.search(r"PO '([^']+)' not found", msg)
            if printed and ev.get("ambiguous_content"):
                return _sentence(f"The printed PO {printed.group(1)} isn't on file, and {len(c)} of the vendor's open POs fit the invoice equally "
                                 f"well ({_list(c)}), so a person picks the right one")
            if printed:
                return _sentence(f"The printed PO {printed.group(1)} isn't on file and no single PO of this vendor can replace it ({_list(c)})")
            return _sentence(f"No PO is printed and {len(c)} open POs fit equally well ({_list(c)})")
        if rid == "D4.8" and ev.get("amounts"):
            a = [x["text"] for x in ev["amounts"][:3]]
            return _sentence(f"The page shows {'an amount' if len(a) == 1 else 'amounts'} the reading doesn't account for ({_list(a)}), such as a "
                             f"handwritten correction, so a person checks before paying")
        if rid == "D4.9" and ev.get("fields"):
            return _sentence("A stain or ink mark covers the " + _list([field_label(k) for k in ev["fields"]]) +
                             "; nothing on file can confirm it, so the vendor is asked to confirm")
        if rid == "D3.8" and "payable" in ev:
            return _sentence(f"The amount worked out to pay ({M(ev['payable'])}) differs from the invoice total ({M(ev['total'])}), "
                             f"so it isn't approved automatically")
    except (KeyError, TypeError, ValueError):
        pass
    return _clean(msg, cur)


def done_text(r: dict, cur: str) -> str:
    """Work a passed rule did on its own (fills, corrections), grouped so nothing is said twice."""
    ev = r.get("evidence") or {}
    if r.get("rule_id") == "D4.6" and (ev.get("fills") or ev.get("corrections")):
        groups: dict[str, list[str]] = {}
        for f in ev.get("fills") or []:
            how = ("computed from amount ÷ unit price" if str(f.get("how", "")).startswith("amount / unit price")
                   else _SRC_WORDS.get(f.get("source"), "filled from " + str(f.get("source", "")).replace("_", " ")))
            groups.setdefault(how, []).append(f.get("field", ""))
        bits = []
        for how, fields in groups.items():
            lines: dict[str, list[str]] = {}
            plain = []
            for k in fields:
                m = re.match(r"line_items\.(\d+)\.(\w+)", k)
                if m:
                    lines.setdefault(FIELD_LABEL.get(m.group(2), m.group(2)), []).append(str(int(m.group(1)) + 1))
                else:
                    plain.append(field_label(k))
            labels = plain + [f"{attr} on line{'s' if len(ns) > 1 else ''} {_list(ns)}" for attr, ns in lines.items()]
            bits.append(f"{_list(labels)} {how}")
        for c in ev.get("corrections") or []:
            bits.append(f"{field_label(c.get('field', ''))} corrected from {c.get('from')} to {c.get('to')}")
        if bits:
            return _sentence(_list(bits))
    return _clean(r.get("message"), cur)


_SEV = {"reject": 5, "freeze": 4, "hold": 3, "partial": 2, "signal": 1, "info": 0}


def explain(run: dict, rules: list[dict], result: dict | None = None) -> dict:
    """{headline, points:[{rule_id, severity, text}], notes:[...], done:[...]} for one run."""
    result = result or {}
    dec, freeze = run.get("decision"), bool(run.get("freeze"))
    cur = run.get("currency") or (result.get("ext") or {}).get("currency") or "INR"
    failed = [r for r in rules if not r.get("passed")]
    ids = {r["rule_id"] for r in failed}
    by = lambda *sev: sorted([r for r in failed if r.get("severity") in sev], key=lambda r: r["rule_id"])  # noqa: E731
    dup_of = None
    if dec is None:
        return dict(headline=None, points=[], notes=[], done=[])
    if dec == "SPLIT":
        n = len(run.get("children") or (result.get("children") or []))
        return dict(headline=f"The file held {n or 'several'} invoices, and each was split out and decided on its own.", points=[], notes=[], done=[])
    if dec == "REJECTED":
        main = by("reject") + by("freeze")
        if "D0.2" in ids:
            head = "Rejected: this document is not an invoice, so there is nothing to pay."
        elif "D0.1" in ids:
            head = "Rejected: the file can't be read. The vendor has been asked to resend a readable copy."
        else:
            o = (result.get("d1") or {}).get("original") or {}
            dup_of = o.get("invoice_no") or next((r["evidence"].get("original") for r in by("reject") if (r.get("evidence") or {}).get("original")), None)
            when = ((f", already paid on {nice_date(o['paid_date'])}" + (f" (ref {o['payment_ref']})" if o.get("payment_ref") else "")) if o.get("paid_date")
                    else ", already in the payment queue" if o.get("pay_status") else "")
            head = f"Rejected as a duplicate of invoice {dup_of}{when}." if dup_of else "Rejected as a duplicate of an earlier invoice."
        if by("freeze"):
            head += " A fraud alert was also raised for the bank details."
    elif dec == "HOLD" and freeze:
        main = by("freeze") + by("hold")
        head = "Payment frozen until the vendor confirms the bank details on a call-back to the number already on file."
    elif dec == "HOLD":
        main = by("hold") or by("partial")
        head = ("Held: nothing on this invoice can be paid yet." if not by("hold") and by("partial")
                else f"Held for a person to decide: {len(main)} check{'s' if len(main) != 1 else ''} need{'' if len(main) != 1 else 's'} review.")
    elif dec == "PARTIAL":
        main = by("partial")
        d3 = result.get("d3") or {}
        pay = run.get("payable") if run.get("payable") is not None else (d3.get("payable_net", 0) + d3.get("payable_tax", 0))
        held = run.get("held") if run.get("held") is not None else (d3.get("held_net", 0) + d3.get("held_tax", 0))
        head = f"Pay {money(pay, cur)} now for the lines received at the PO price, and hold {money(held, cur)} until it is resolved."
    else:   # APPROVED
        main = []
        ext = result.get("ext") or {}
        head = (f"Credit note recorded as a vendor credit of {money(ext.get('total'), cur)}, with nothing to pay." if ext.get("document_type") == "credit_note"
                else "Approved: every check passed.")
    if "D2.7" in ids:   # the same account-reuse finding seen from D1 adds nothing
        main = [r for r in main if not (r["rule_id"] == "D1.6" and (r.get("evidence") or {}).get("field") == "bank account")]
    seen, points = set(), []
    for r in main:
        t = rule_text(r, cur, dup_of)
        if t and t not in seen:
            seen.add(t)
            points.append(dict(rule_id=r["rule_id"], severity=r.get("severity"), text=t))
    shown = {p["rule_id"] for p in points}
    notes = [dict(rule_id=r["rule_id"], severity=r.get("severity"), text=rule_text(r, cur, dup_of))
             for r in sorted(failed, key=lambda r: r["rule_id"]) if r.get("severity") in ("signal", "info") and r["rule_id"] not in shown]
    done = [dict(rule_id=r["rule_id"], severity="info", text=done_text(r, cur))
            for r in sorted(rules, key=lambda r: r["rule_id"]) if r.get("passed") and (r.get("evidence") or {}).get("acted")]
    return dict(headline=head, points=points, notes=notes, done=done)
