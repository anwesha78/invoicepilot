"""DEFENCE 3 - over-billing / 3-way match, LINE BY LINE (never on totals).

Per invoice line: match to PO line (item code, else fuzzy description) -> payable qty = min(billed, received-not-yet-billed,
PO-qty-not-yet-billed) -> price accepted if within tolerance (lower of pct / abs per currency) else PO price.
Everything not payable is HELD with a watch: GRN watch (qty awaiting receipt) or credit-note watch (price, charges, over-PO).
"""
from __future__ import annotations

from rapidfuzz import fuzz

from .. import config
from ..match import Ctx, match_line
from ..normalize import money, norm_name
from .base import F, P, RuleResult

D = "D3"
NAMES = ["Line matching", "Qty billed <= received", "Unit price vs PO", "Cumulative <= PO", "Charges not on PO", "Tax rate", "Arithmetic + currency", "Pay = invoice total"]


def _na(msg):
    return [P(f"D3.{i}", D, n, msg, na=True) for i, n in enumerate(NAMES, 1)]


def tolerance(cur: str) -> dict:
    return config.TOLERANCE.get(cur or "", config.DEFAULT_TOLERANCE)


def check(ctx: Ctx, inv: dict) -> tuple[list[RuleResult], dict]:
    ext = inv["ext"]
    empty = dict(lines=[], payable_net=0.0, payable_tax=0.0, held_net=0.0, held_tax=0.0, watches=[], partial=False, applicable=False)
    if ext.get("document_type") == "credit_note":
        return _na("Credit note: no payment; recorded as vendor credit."), empty
    if not ctx.po_lines:
        res = _na("No PO matched yet; 3-way match not possible (see D4.7).")
        arith = inv.get("arith_unresolved") or []
        if arith:   # the invoice's own arithmetic needs no PO: reported even when vendor / PO are unknown (hosted-suite T05)
            scan = (inv.get("quality") or {}).get("kind") == "scan"
            res[6] = F("D3.7", D, NAMES[6], "hold", "Arithmetic does not add up (confirmed on re-read): " + "; ".join(
                f"{a['check']}: read {a['got']:,.2f}, should be {a['expected']:,.2f}" for a in arith[:3]) +
                (". On a scan this may be a misreading; a person checks the printed figures." if scan else ". Corrected invoice requested."),
                dict(checks=arith, no_po=True))
        return res, empty
    cur = ext.get("currency") or ctx.po_lines[0]["currency"]
    tol = tolerance(ctx.po_lines[0]["currency"])
    amend_price = {int(a["line_no"]): float(a["new_value"]) for a in ctx.amendments if a["field"] == "unit_price"}
    amend_qty = {int(a["line_no"]): float(a["new_value"]) for a in ctx.amendments if a["field"] == "qty"}
    incl = bool(ext.get("prices_include_tax"))
    res: list[RuleResult] = []
    out_lines, watches = [], []
    used: dict[int, float] = {}
    unmatched, qty_issues, price_issues, po_issues = [], [], [], []
    for i, ln in enumerate(ext.get("line_items") or []):
        p, how, score = match_line(ln, ctx.po_lines)
        qty = float(ln.get("quantity") or 0)
        if not p:
            net = money(ln.get("amount") or qty * float(ln.get("unit_price") or 0))
            unmatched.append(dict(line=i + 1, description=ln.get("description"), amount=net))
            out_lines.append(dict(inv_line=i + 1, po_line=None, status="not on PO", qty_billed=qty, payable_qty=0, payable_net=0.0, held_net=net,
                                  tax_rate=None, reason="item not on PO"))
            watches.append(dict(kind="credit_note", po_line=None, item_code=ln.get("item_code"), qty_needed=0, held_net=net, reason="line not on PO"))
            continue
        lno = int(p["line_no"])
        rate = float(p["tax_rate"] or 0)
        inv_price = float(ln.get("unit_price") or 0)
        if incl and rate:
            inv_price = inv_price / (1 + rate / 100)
        po_price = amend_price.get(lno, float(p["unit_price"]))
        po_qty = amend_qty.get(lno, float(p["qty"]))
        before = float(p["qty_billed_to_date"] or 0) + ctx.billed_runtime.get(lno, 0.0) + used.get(lno, 0.0)
        received = ctx.grn.get(lno, 0.0)
        avail_rec = max(0.0, received - before)
        avail_po = max(0.0, po_qty - before)
        pay_qty = max(0.0, min(qty, avail_rec, avail_po))
        used[lno] = used.get(lno, 0.0) + pay_qty
        line_net = money(qty * inv_price)
        diff = (inv_price - po_price) * qty
        allowed = min(tol["pct"] * po_price * qty, tol["abs"])
        price_ok = diff <= allowed + 0.01
        accepted = inv_price if price_ok else po_price
        pay_net = money(pay_qty * accepted)
        held = money(line_net - pay_net)
        reasons = []
        short_grn = qty - min(qty, avail_rec)
        over_po = qty - min(qty, avail_po)
        if short_grn > 1e-6:
            qty_issues.append(dict(line=i + 1, item=p["item_code"], billed=qty, received_unbilled=avail_rec, received=received, billed_before=before))
            reasons.append(f"billed {qty:g}, received-not-billed {avail_rec:g}")
            watches.append(dict(kind="grn", po_line=lno, item_code=p["item_code"], qty_needed=round(short_grn, 3),
                                held_net=money(min(short_grn, max(0.0, avail_po - avail_rec) if avail_po > avail_rec else short_grn) * accepted),
                                reason=f"awaiting GRN for {short_grn:g} more"))
        if over_po > 1e-6 and over_po > short_grn - 1e-6:
            po_issues.append(dict(line=i + 1, item=p["item_code"], billed=qty, po_qty=po_qty, billed_before=before))
            reasons.append(f"exceeds PO remaining {avail_po:g}")
            if short_grn <= 1e-6:
                watches.append(dict(kind="credit_note", po_line=lno, item_code=p["item_code"], qty_needed=round(over_po, 3), held_net=money(over_po * accepted),
                                    reason="billed beyond PO quantity"))
        if not price_ok:
            price_issues.append(dict(line=i + 1, item=p["item_code"], invoice_price=round(inv_price, 2), po_price=po_price, delta=round(diff, 2),
                                     allowed=round(allowed, 2)))
            reasons.append(f"price {inv_price:,.2f} vs PO {po_price:,.2f}")
            watches.append(dict(kind="credit_note", po_line=lno, item_code=p["item_code"], qty_needed=0, held_net=money((inv_price - po_price) * pay_qty),
                                reason=f"price over PO by {inv_price - po_price:,.2f}/unit"))
        out_lines.append(dict(inv_line=i + 1, po_line=lno, item_code=p["item_code"], match=how, match_score=round(score, 1), status="ok" if not reasons else "held",
                              qty_billed=qty, qty_received=received, billed_before=before, payable_qty=pay_qty, invoice_price=round(inv_price, 2),
                              po_price=po_price, accepted_price=round(accepted, 2), payable_net=pay_net, held_net=held, tax_rate=rate,
                              amended=lno in amend_price or lno in amend_qty, reason="; ".join(reasons)))

    # 1 line matching
    n = len(ext.get("line_items") or [])
    if unmatched:
        res.append(F("D3.1", D, NAMES[0], "partial", f"{len(unmatched)} of {n} line(s) not on PO {ctx.po_id}: " +
                     ", ".join(f"'{u['description'][:30]}'" for u in unmatched), dict(unmatched=unmatched)))
    else:
        how = sorted({l.get("match") for l in out_lines})
        res.append(P("D3.1", D, NAMES[0], f"All {n} lines matched to PO {ctx.po_id} ({', '.join(how)}).", dict(lines=n)))
    # 2 qty vs GRN
    if qty_issues:
        q = qty_issues[0]
        res.append(F("D3.2", D, NAMES[1], "partial", f"Line {q['line']} ({q['item']}): billed {q['billed']:g} but only {q['received_unbilled']:g} received and not yet billed "
                     f"(GRN {q['received']:g}, billed before {q['billed_before']:g}).", dict(issues=qty_issues)))
    else:
        res.append(P("D3.2", D, NAMES[1], "Every billed quantity is covered by goods received (GRN).", dict(grn=ctx.grn)))
    # 3 price
    if price_issues:
        q = price_issues[0]
        res.append(F("D3.3", D, NAMES[2], "partial", f"Line {q['line']} ({q['item']}): unit price {q['invoice_price']:,.2f} vs PO {q['po_price']:,.2f} "
                     f"(+{q['delta']:,.2f} > tolerance {q['allowed']:,.2f}). Paying PO price.", dict(issues=price_issues, tolerance=tol)))
    else:
        am = [l for l in out_lines if l.get("amended")]
        res.append(P("D3.3", D, NAMES[2], "All unit prices within tolerance of PO price" + (" (approved amendment applied)" if am else "") + ".",
                     dict(tolerance=tol, amended_lines=[l["po_line"] for l in am])))
    # 4 cumulative
    if po_issues:
        q = po_issues[0]
        res.append(F("D3.4", D, NAMES[3], "partial", f"Line {q['line']} ({q['item']}): {q['billed_before']:g} already billed of PO qty {q['po_qty']:g}; "
                     f"billing {q['billed']:g} more exceeds the PO.", dict(issues=po_issues)))
    else:
        tot_po = sum(float(p["qty"]) * float(p["unit_price"]) for p in ctx.po_lines)
        res.append(P("D3.4", D, NAMES[3], f"Cumulative billing stays within PO value {tot_po:,.2f}.", dict(po_total=tot_po)))
    # 5 extra charges not on PO
    held_charges, ok_charges = [], []
    for ch in ext.get("extra_charges") or []:
        hit = next((p for p in ctx.po_lines if fuzz.token_set_ratio(norm_name(ch["description"]), norm_name(p["description"])) >= 80
                    and abs(float(p["amount"]) - ch["amount"]) <= max(1.0, 0.02 * ch["amount"])), None)
        (ok_charges if hit else held_charges).append(dict(description=ch["description"], amount=ch["amount"], po_line=hit["line_no"] if hit else None))
    if held_charges:
        res.append(F("D3.5", D, NAMES[4], "partial", "Charges not on PO held: " + ", ".join(f"{c['description']} {c['amount']:,.2f}" for c in held_charges) + ".",
                     dict(charges=held_charges)))
        for c in held_charges:
            watches.append(dict(kind="credit_note", po_line=None, item_code=None, qty_needed=0, held_net=money(c["amount"]), reason=f"charge '{c['description']}' not on PO"))
    else:
        res.append(P("D3.5", D, NAMES[4], "No charges outside the PO." if not ok_charges else "Charges agreed on the PO.", dict(charges=ok_charges)))
    # 6 tax rate vs expected
    exp_rates = sorted({float(p["tax_rate"] or 0) for p in ctx.po_lines})
    got = ext.get("tax_rate")
    brk = [float(b["rate"]) for b in ext.get("tax_breakdown") or [] if b.get("rate") is not None]
    # CGST + SGST: two equal half-rates on the same taxable value make one GST rate
    if brk and len(brk) % 2 == 0 and all(abs(brk.count(r) % 2) == 0 for r in set(brk)) and \
            all(any(abs(2 * r - e) <= 0.01 for e in exp_rates) for r in brk):
        brk = sorted({2 * r for r in brk})
    bad = False
    if brk:
        bad = any(all(abs(r - e) > 0.01 for e in exp_rates) for r in brk)
    elif got is not None:
        bad = all(abs(float(got) - e) > 0.01 for e in exp_rates) and not (len(exp_rates) == 1 and exp_rates[0] == 0 and float(got) == 0)
    elif (ext.get("tax_amount") or 0) > 0 and exp_rates == [0.0]:
        bad = True
    if bad:
        res.append(F("D3.6", D, NAMES[5], "hold", f"Tax rate {brk or got}% differs from the rate expected on the PO ({', '.join(f'{r:g}%' for r in exp_rates)}).",
                     dict(invoice=brk or got, expected=exp_rates)))
    else:
        res.append(P("D3.6", D, NAMES[5], f"Tax rate matches PO ({', '.join(f'{r:g}%' for r in exp_rates)}).", dict(expected=exp_rates)))
    # 7 arithmetic + currency
    po_cur = ctx.po_lines[0]["currency"]
    arith = inv.get("arith_unresolved") or []
    rounding = inv.get("rounding_fix")
    if cur != po_cur:
        res.append(F("D3.7", D, NAMES[6], "hold", f"Invoice currency {cur} differs from PO currency {po_cur}.", dict(invoice=cur, po=po_cur)))
    elif arith:
        res.append(F("D3.7", D, NAMES[6], "hold", "Vendor arithmetic error (confirmed on re-read): " + "; ".join(
            f"{a['check']}: printed {a['got']:,.2f}, should be {a['expected']:,.2f}" for a in arith[:3]) + ". Corrected invoice requested.",
                     dict(checks=arith)))
    elif rounding:
        res.append(F("D3.7", D, NAMES[6], "info", f"Total off by {rounding['delta']:+.2f} (rounding); paying the correct amount {rounding['to']:,.2f}.",
                     dict(rounding=rounding)))
        res[-1].passed = True
    else:
        res.append(P("D3.7", D, NAMES[6], f"Arithmetic consistent; currency {cur} = PO.", dict(currency=cur)))

    pay_net = money(sum(l["payable_net"] for l in out_lines) + sum(c["amount"] for c in ok_charges) - float(ext.get("discount") or 0))
    pay_tax = money(sum(l["payable_net"] * (l["tax_rate"] or 0) / 100 for l in out_lines if l.get("po_line")) +
                    sum(c["amount"] * (exp_rates[-1] if exp_rates else 0) / 100 for c in ok_charges) -
                    float(ext.get("discount") or 0) * (exp_rates[-1] if exp_rates else 0) / 100)
    held_net = money(sum(l["held_net"] for l in out_lines) + sum(c["amount"] for c in held_charges))
    rate_hold = exp_rates[-1] if exp_rates else 0
    for w in watches:
        w["held_tax"] = money(w["held_net"] * rate_hold / 100)
        w["currency"] = po_cur
    summary = dict(lines=out_lines, payable_net=max(pay_net, 0.0), payable_tax=max(pay_tax, 0.0), held_net=held_net,
                   held_tax=money(held_net * rate_hold / 100), watches=[w for w in watches if w["held_net"] > 0.005],
                   partial=held_net > 0.01 and pay_net > 0.01, applicable=True, po_id=ctx.po_id, tolerance=tol)
    # Safety: a clean approval pays exactly what the invoice says. If the computed amount (PO prices, PO tax rate) differs from the printed
    # total and nothing explains it (a partial hold, or the rounding fix already applied to ext["total"]), a person decides (test-v1: the
    # system paid 31,122 at the PO rate against a printed 33,196.80 and still called it APPROVED).
    tot = ext.get("total")
    pay_total = money(summary["payable_net"] + summary["payable_tax"])
    if tot is not None and held_net <= 0.01 and ext.get("document_type", "invoice") == "invoice":
        gap = round(pay_total - float(tot), 2)
        if abs(gap) > 1.0 + abs(float(tot)) * 0.0005:
            res.append(F("D3.8", D, "Pay = invoice total", "hold",
                         f"Computed amount to pay {pay_total:,.2f} differs from the invoice total {float(tot):,.2f} by {gap:+,.2f}; "
                         f"an approval must pay what the invoice states.", dict(payable=pay_total, total=float(tot), gap=gap)))
        else:
            res.append(P("D3.8", D, "Pay = invoice total", f"Amount to pay {pay_total:,.2f} equals the invoice total.", dict(payable=pay_total, total=float(tot))))
    if held_net > 0.01 and pay_net <= 0.01:
        for r in res:
            if not r.passed and r.severity == "partial":
                r.severity = "hold"
    return res, summary
