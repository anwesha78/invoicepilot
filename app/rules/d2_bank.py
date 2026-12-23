"""DEFENCE 2 - bank / payment fraud (7 layers).

Hard rules: any account mismatch vs the vendor master (D2.1, D2.2) or an account registered to another vendor/employee (D2.7)
-> FREEZE, no score can override. Holder mismatch (D2.3) and look-alike sender domain (D2.4) -> HOLD.
Signals (D2.5 pressure language, D2.6 behaviour) add to a fraud-risk score; >= 0.5 -> HOLD; never block alone below that.
"""
from __future__ import annotations

import statistics

from .. import config
from ..match import Ctx
from ..normalize import (domain_skeleton, levenshtein, name_sim, norm_account, norm_id, norm_name, parse_date, registrable)
from .base import F, P, RuleResult

D = "D2"
FREE_MAIL = {"gmail.com", "yahoo.com", "outlook.com", "hotmail.com", "rediffmail.com", "proton.me", "icloud.com"}
IFSC_BANK = {"HDFC": "hdfc", "ICIC": "icici", "SBIN": "state bank", "UTIB": "axis", "KKBK": "kotak", "YESB": "yes bank", "PUNB": "punjab national",
             "IDFB": "idfc", "CNRB": "canara", "BARB": "baroda", "INDB": "indusind"}


def mask(a: str | None) -> str:
    a = norm_account(a)
    return ("x" * max(len(a) - 4, 0) + a[-4:]) if a else "-"


def mask_pair(a: str | None, b: str | None) -> tuple[str, str]:
    """Mask two account numbers; when the masks would look identical (same last 4), also reveal the digits that differ."""
    ma, mb = mask(a), mask(b)
    na, nb = norm_account(a), norm_account(b)
    if ma != mb or not na or not nb or na == nb:
        return ma, mb
    if len(na) != len(nb):
        return f"{ma} ({len(na)} digits)", f"{mb} ({len(nb)} digits)"
    keep = {i for i, (x, y) in enumerate(zip(na, nb)) if x != y} | set(range(len(na) - 4, len(na)))
    return "".join(c if i in keep else "x" for i, c in enumerate(na)), "".join(c if i in keep else "x" for i, c in enumerate(nb))


def check(ctx: Ctx, inv: dict) -> tuple[list[RuleResult], dict]:
    v = ctx.vendor
    ext = inv["ext"]
    b = ext.get("bank") or {}
    printed = inv.get("bank_printed", True)
    res: list[RuleResult] = []
    if not v:
        na = "Vendor not identified; bank checks need a vendor master record."
        for i, n in enumerate(["Account vs master", "Routing / bank / country", "Account holder", "Sender domain", "Pressure language", "Behaviour", "Account reuse"], 1):
            res.append(P(f"D2.{i}", D, n, na, na=True))
        return res, dict(freeze=False, risk=0.0)
    acct, macct = norm_account(b.get("account_number")), norm_account(v["bank_account"])

    # 1 account vs vendor master
    if not printed:
        res.append(P("D2.1", D, "Account vs master", f"No bank details printed; verified master account {mask(macct)} will be used.",
                     dict(master=mask(macct), filled=True)))
    elif acct and acct == macct:
        res.append(P("D2.1", D, "Account vs master", f"Account {mask(acct)} matches vendor master.", dict(invoice=mask(acct), master=mask(macct))))
    else:
        res.append(F("D2.1", D, "Account vs master", "freeze",
                     f"Invoice account {mask_pair(acct, macct)[0]} differs from verified master account {mask_pair(acct, macct)[1]}. Payment frozen.",
                     dict(invoice=mask_pair(acct, macct)[0], master=mask_pair(acct, macct)[1], invoice_full=acct)))

    # 2 routing: IFSC / SWIFT / bank name / country
    issues = []
    if printed:
        if v["currency"] == "INR" or v.get("ifsc"):
            if b.get("ifsc") and norm_id(b["ifsc"]) != norm_id(v["ifsc"]):
                issues.append(f"IFSC {b['ifsc']} != master {v['ifsc']}")
            code = norm_id(b.get("ifsc"))[:4]
            if code in IFSC_BANK and b.get("bank_name") and IFSC_BANK[code].replace(" ", "") not in (b["bank_name"] or "").lower().replace(" ", ""):
                issues.append(f"IFSC bank code {code} inconsistent with bank name '{b['bank_name']}'")
        if b.get("swift") and v.get("swift") and norm_id(b["swift"])[:6] != norm_id(v["swift"])[:6]:
            issues.append(f"SWIFT {b['swift']} != master {v['swift']}")
        if acct[:2].isalpha() and v.get("bank_country") and acct[:2] != v["bank_country"] and v["bank_country"] != "US":
            issues.append(f"IBAN country {acct[:2]} != master bank country {v['bank_country']}")
        if b.get("bank_name") and v.get("bank_name") and name_sim(b["bank_name"], v["bank_name"]) < 70:
            issues.append(f"bank '{b['bank_name']}' != master '{v['bank_name']}'")
    if issues:
        res.append(F("D2.2", D, "Routing / bank / country", "freeze", "; ".join(issues) + ".", dict(issues=issues)))
    else:
        res.append(P("D2.2", D, "Routing / bank / country", "IFSC/SWIFT, bank name and country consistent with master." if printed
                     else "Not printed; master routing used.", dict(ifsc=v.get("ifsc"), swift=v.get("swift"))))

    # 3 account holder vs legal name
    holder = b.get("account_holder")
    if printed and holder:
        s = name_sim(holder, v["legal_name"])
        if s >= config.HOLDER_MATCH_MIN:
            res.append(P("D2.3", D, "Account holder", f"Holder '{holder}' matches legal name ({s:.0f}).", dict(score=s)))
        else:
            res.append(F("D2.3", D, "Account holder", "hold", f"Holder '{holder}' does not match legal name '{v['legal_name']}' (similarity {s:.0f}).",
                         dict(holder=holder, legal=v["legal_name"], score=s), 0.4))
    else:
        res.append(P("D2.3", D, "Account holder", "No account holder printed.", na=True))

    # 4 sender domain vs registered domain (look-alike detection)
    sender = (inv.get("sender_email") or "").lower()
    reg = registrable(v["email_domain"])
    if not sender or "@" not in sender:
        res.append(P("D2.4", D, "Sender domain", "No sender email supplied (uploaded directly).", na=True))
    else:
        dom = registrable(sender.split("@", 1)[1])
        if dom == reg:
            res.append(P("D2.4", D, "Sender domain", f"Sender domain {dom} = registered domain.", dict(sender=dom, registered=reg)))
        else:
            a, bb = dom.split(".")[0], reg.split(".")[0]
            dist = levenshtein(dom, reg)
            skel = domain_skeleton(dom) == domain_skeleton(reg)
            contains = len(bb) >= 5 and (bb in a or a in bb)
            if skel or dist <= config.LOOKALIKE_MAX_DIST or contains:
                res.append(F("D2.4", D, "Sender domain", "hold", f"Look-alike sender domain {dom} vs registered {reg} (edit distance {dist}).",
                             dict(sender=dom, registered=reg, distance=dist, homoglyph=skel), 0.6))
            elif dom in FREE_MAIL:
                res.append(F("D2.4", D, "Sender domain", "signal", f"Sent from free mailbox ({dom}), registered domain is {reg}.",
                             dict(sender=dom, registered=reg), 0.3))
            else:
                res.append(F("D2.4", D, "Sender domain", "signal", f"Unknown sender domain {dom} (registered {reg}).", dict(sender=dom, registered=reg), 0.3))

    # 5 pressure language (signal only)
    text = (inv.get("page_text") or "").lower()
    hits = [p for p in config.PRESSURE_PHRASES if p in text]
    if hits:
        res.append(F("D2.5", D, "Pressure language", "signal", f"Pressure wording found: {', '.join(hits[:4])} (signal only).", dict(phrases=hits), 0.2))
    else:
        res.append(P("D2.5", D, "Pressure language", "No urgency / bank-change wording."))

    # 6 behaviour
    hist = ctx.db.q("SELECT amount, bank_account FROM paid_invoices WHERE vendor_id=?", (v["vendor_id"],))
    sig, w = [], 0.0
    verified = bool(v.get("bank_change_verified_by"))
    pay_acct = acct if printed and acct else macct
    if hist and pay_acct not in {norm_account(h["bank_account"]) for h in hist} and not verified:
        sig.append("first payment to this account")
        w += 0.3
    amts = [float(h["amount"]) for h in hist]
    tot = ext.get("total") or 0
    z = None
    if len(amts) >= 5 and statistics.pstdev(amts) > 0:
        z = (tot - statistics.mean(amts)) / statistics.pstdev(amts)
        if z > config.ZSCORE_MAX:
            sig.append(f"amount z-score {z:.1f} vs vendor history")
            w += 0.15
    chg = parse_date(v.get("last_bank_change_date"))
    if chg and (ctx.today - chg).days <= config.RECENT_BANK_CHANGE_DAYS:
        if verified:
            sig.append(f"master bank changed {(ctx.today - chg).days} days ago (verified by {v['bank_change_verified_by']})")
        else:
            sig.append(f"master bank changed {(ctx.today - chg).days} days ago")
            w += 0.2
    ev = dict(z_score=round(z, 2) if z is not None else None, history=len(amts), signals=sig, verified_change=verified)
    if w > 0:
        res.append(F("D2.6", D, "Behaviour", "signal", "; ".join(sig) + ".", ev, min(w, 0.6)))
    else:
        res.append(P("D2.6", D, "Behaviour", ("; ".join(sig) + ". " if sig else "") + "Amount and account in line with history.", ev))

    # 7 account reused by another vendor / employee
    owner = None
    if printed and acct:
        for o in ctx.vendors:
            if o["vendor_id"] != v["vendor_id"] and o.get("entity_id") != v.get("entity_id") and norm_account(o["bank_account"]) == acct:
                owner = f"vendor {o['legal_name']} ({o['vendor_id']})"
                break
        if not owner:
            for e in ctx.db.q("SELECT * FROM employees"):
                if norm_account(e["bank_account"]) == acct:
                    owner = f"employee {e['name']} ({e['employee_id']})"
                    break
    if owner:
        res.append(F("D2.7", D, "Account reuse", "freeze", f"Account {mask(acct)} is registered to {owner}.", dict(owner=owner)))
    else:
        res.append(P("D2.7", D, "Account reuse", "Account not registered to any other vendor or employee."))

    risk = round(min(1.0, sum(r.weight for r in res if not r.passed)), 2)
    freeze = any(not r.passed and r.severity == "freeze" for r in res)
    if not freeze and risk >= 0.5 and not any(not r.passed and r.severity == "hold" for r in res):
        for r in res:
            if not r.passed and r.severity == "signal":
                r.severity = "hold"
                break
    return res, dict(freeze=freeze, risk=risk)
