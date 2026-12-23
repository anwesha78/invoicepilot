"""Deterministic decision. The LLM never decides.

Precedence (asymmetric risk - uncertainty only moves an invoice AWAY from APPROVED):
  REJECTED   unreadable file / NOT_INVOICE / certain duplicate
  HOLD       bank FREEZE (never overridable by a score) > any 'hold' rule
  PARTIAL    some lines payable, the rest held with a watch
  APPROVED   everything verified (credit notes: recorded as vendor credit)
"""
from __future__ import annotations

from .rules.base import SEVERITY_RANK, RuleResult


# Reading failures that make a NOT_INVOICE verdict untrustworthy: image quality failed, no reader succeeded, readers disagree.
UNRELIABLE_READ = ("D4.1", "D4.2", "D4.4")


def decide(results: list[RuleResult], d1: dict, d2: dict, d3: dict, ext: dict) -> dict:
    failed = [r for r in results if not r.passed]
    # NOT_INVOICE rejects only a page that was read reliably. If the image failed the quality check or the readers could not agree, the
    # "not an invoice" verdict may itself be a misreading (dev-050: a heavily blurred invoice classified as "other"): a person checks.
    bad_read = [r.rule_id for r in failed if r.rule_id in UNRELIABLE_READ and r.severity == "hold"]
    for r in failed:
        if r.rule_id == "D0.2" and r.severity == "reject" and bad_read:
            r.severity = "hold"
            r.message = (f"Classified as not an invoice, but the page could not be read reliably ({', '.join(bad_read)}); "
                         f"a person checks whether it is an invoice.")
            r.evidence = dict(r.evidence or {}, unreliable_read=bad_read)

    def ids(sev):
        return [r for r in failed if r.severity == sev]

    by = lambda rs: "; ".join(f"{r.rule_id} {r.message}" for r in rs)  # noqa: E731
    rej = ids("reject")
    if rej:
        doc = next((r for r in rej if r.rule_id == "D0.2"), None)
        kind = "NOT_INVOICE" if doc else ("UNREADABLE" if any(r.rule_id == "D0.1" for r in rej) else "DUPLICATE")
        reason = by(rej[:3])
        if kind == "DUPLICATE" and d1.get("original"):
            o = d1["original"]
            paid = f" paid on {o.get('paid_date')} (ref {o.get('payment_ref')})" if o.get("paid_date") else f" ({o.get('pay_status', 'queued')})"
            reason = f"Duplicate of {o.get('invoice_no')}{paid}; duplicate score {d1['score']:.2f}. " + by(rej[:3])
        extra = [r for r in failed if r.severity == "freeze"]
        if extra:
            reason += " | ALSO: " + by(extra[:2]) + " (fraud alert raised)."
        return dict(decision="REJECTED", kind=kind, freeze=bool(extra), reason=reason, failed=[r.rule_id for r in failed])
    frz = ids("freeze")
    if frz:
        return dict(decision="HOLD", kind="FREEZE", freeze=True, reason="Payment FROZEN: " + by(frz[:3]) +
                    (" | Also: " + by(ids("hold")[:2]) if ids("hold") else ""), failed=[r.rule_id for r in failed])
    hold = ids("hold")
    if hold:
        hold.sort(key=lambda r: r.rule_id)
        return dict(decision="HOLD", kind="HUMAN_REVIEW", freeze=False, reason="Needs human review: " + by(hold[:4]), failed=[r.rule_id for r in failed])
    part = ids("partial")
    if part and d3.get("partial"):
        cur = ext.get("currency") or ""
        pay = d3["payable_net"] + d3["payable_tax"]
        held = d3["held_net"] + d3["held_tax"]
        return dict(decision="PARTIAL", kind="PARTIAL", freeze=False,
                    reason=f"Pay {cur} {pay:,.2f} for received, correctly priced lines; hold {cur} {held:,.2f}: " + by(part[:3]),
                    failed=[r.rule_id for r in failed])
    if part:   # partial issues but nothing payable
        return dict(decision="HOLD", kind="HUMAN_REVIEW", freeze=False, reason="Nothing payable yet: " + by(part[:3]), failed=[r.rule_id for r in failed])
    sig = [r for r in failed if SEVERITY_RANK.get(r.severity, 0) == 1]
    if ext.get("document_type") == "credit_note":
        return dict(decision="APPROVED", kind="CREDIT_NOTE", freeze=False,
                    reason=f"Credit note {ext.get('invoice_number')} against {ext.get('original_invoice_ref') or 'vendor account'} verified; "
                           f"recorded as vendor credit {ext.get('currency')} {ext.get('total') or 0:,.2f} (no payment).", failed=[r.rule_id for r in failed])
    notes = [r.rule_id for r in results if r.passed and r.evidence.get("acted")]
    reason = "All checks passed: duplicates (D1), bank (D2), 3-way match (D3) and data quality (D4)."
    if notes:
        reason += f" Work completed automatically: {', '.join(notes)}."
    if sig:
        reason += " Signals noted (not blocking): " + "; ".join(f"{r.rule_id} {r.message}" for r in sig[:2])
    return dict(decision="APPROVED", kind="STRAIGHT_THROUGH", freeze=False, reason=reason, failed=[r.rule_id for r in failed])
