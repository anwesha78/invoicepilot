"""DEFENCE 4 - messy scans / missing data (7 layers). Reads what the pipeline already did (quality, readers, grounding,
agreement, rebuilds, fills/corrections, PO finder) and turns it into pass / hold with evidence."""
from __future__ import annotations

from ..match import Ctx
from .base import F, P, RuleResult

D = "D4"
CRITICAL = ["vendor_name", "invoice_number", "invoice_date", "total", "po_number", "bank.account_number"]


def llm_quota(e: str) -> bool:
    from ..llm import is_quota_error
    return is_quota_error(e) or e.startswith(("QuotaSkip", "Skipped"))


def check(ctx: Ctx, inv: dict) -> list[RuleResult]:
    ext, q = inv["ext"], inv.get("quality") or {}
    res: list[RuleResult] = []
    # 1 image quality
    if q.get("kind") != "scan":
        res.append(P("D4.1", D, "Image quality", "Born-digital PDF: text layer used, no image processing needed.", na=True))
    elif not q.get("usable", True):
        res.append(F("D4.1", D, "Image quality", "hold", f"Image too degraded to read reliably (sharpness {q.get('blur', 0):.0f}).", q))
    elif q.get("pages_not_read"):       # cloud reader mode only: scanned pages beyond the hosted page limit are not read
        res.append(F("D4.1", D, "Image quality", "hold", f"Only the first {q.get('pages')} scanned pages were read; {q['pages_not_read']} more "
                     f"were not (hosted demo page limit). A person checks the rest.", q))
    else:
        acts = []
        if q.get("rotation"):
            acts.append(f"rotated {q['rotation']} deg")
        if abs(q.get("skew", 0)) >= 0.3:
            acts.append(f"deskewed {q['skew']:+.1f} deg")
        if q.get("perspective"):
            acts.append("perspective corrected")
        r = P("D4.1", D, "Image quality", ("Corrected: " + ", ".join(acts) + ". " if acts else "") + f"Sharpness {q.get('blur', 0):.0f}, usable.", dict(q, acted=bool(acts)))
        res.append(r)
    # 2 dual readers
    rd = inv.get("readers") or {}
    if q.get("kind") != "scan" and (rd.get("text") or {}).get("ok") is False:
        # no model could answer (free-tier quota, timeouts, provider errors): say so plainly instead of 'total unreadable'
        errs = [str(t.get("error") or "") for t in (rd["text"].get("tried") or [])]
        why = ("out of free-tier quota" if errs and all(llm_quota(e) for e in errs) else
               "slow or failing (timeouts / provider errors)" if errs else "unavailable")
        res.append(F("D4.2", D, "Dual readers", "hold", f"The reading model is {why} right now, so nothing on this PDF could be read; "
                     f"it is held for a person (never decided by guesswork). Try again in a few minutes.", rd))
    elif q.get("kind") != "scan":
        res.append(P("D4.2", D, "Dual readers", "Text layer + LLM extraction (single reader is exact for born-digital).", rd, na=True))
    else:
        ok = [k for k, v in rd.items() if v.get("ok") and k in ("ocr", "vision", "vision2")]
        cloud = q.get("reader_mode") == "cloud"
        tr_ok = (rd.get("transcribe") or {}).get("ok", True)
        if cloud and (len(ok) < 2 or not tr_ok):     # hosted demo: both vision readers AND the grounding transcription are required
            miss = [n for n, k in (("second vision reader (qwen)", "vision2"), ("primary vision reader (Gemini)", "vision")) if k not in ok]
            if not tr_ok:
                miss.append("page transcription")
            if "vision2" not in ok and "request too large" in str((rd.get("vision2") or {}).get("error") or "").lower():
                miss[0] += " - this scan is too large for its free-tier limit (Groq allows ~7,000 input / 1,000 output tokens a minute)"
            res.append(F("D4.2", D, "Dual readers", "hold", f"Unavailable: {', '.join(miss)}. The values cannot be cross-checked, so a person "
                         f"checks (the hosted demo never decides a scan on one reader).", rd))
        elif len(ok) >= 2 and cloud:
            res.append(P("D4.2", D, "Dual readers", f"Two vision readers ({rd['vision2'].get('model')} and {rd['vision'].get('model')}) both read "
                         f"the page; grounding text transcribed by {rd['transcribe'].get('model')}.", rd))
        elif len(ok) >= 2:
            res.append(P("D4.2", D, "Dual readers", f"OCR ({rd.get('ocr', {}).get('engine')}) and vision ({rd.get('vision', {}).get('model')}) both read the page.", rd))
        elif ok:
            res.append(F("D4.2", D, "Dual readers", "signal", f"Only one reader succeeded ({ok[0]}); values must be grounded.", rd))
        else:
            res.append(F("D4.2", D, "Dual readers", "hold", "No reader could read the document.", rd))
    # 3 grounding
    prov = inv.get("prov") or {}
    ung = [p for p in CRITICAL + [k for k in prov if k.startswith("line_items.") and k.endswith((".quantity", ".unit_price", ".amount"))]
           if p in prov and prov[p].get("source", "invoice") == "invoice" and not prov[p].get("grounded") and not prov[p].get("corroborated")]
    # critical amounts (line amounts, subtotal, tax, total; read or computed) that are neither on the page nor proven by arithmetic from
    # values on the page (test-v2 error analysis: reader agreement alone is not grounding)
    ung += [p for p in inv.get("unproven_amounts") or [] if p not in ung]
    if ung:
        res.append(F("D4.3", D, "Grounding", "hold", f"{len(ung)} value(s) not found on the page: {', '.join(ung[:6])}.", dict(ungrounded=ung)))
    else:
        n = sum(1 for p in prov.values() if p.get("grounded") or p.get("corroborated"))
        res.append(P("D4.3", D, "Grounding", f"All {n} extracted values located on the page (click a field to see it).", dict(grounded=n)))
    # 4 agreement
    ag = inv.get("agreement") or {}
    if q.get("kind") != "scan":
        res.append(P("D4.4", D, "Reader agreement", "Not needed for born-digital PDFs.", na=True))
    else:
        dis = [k for k, v in ag.items() if v == "disagree" and (k in CRITICAL or k == "line_items")]
        res_ = [k for k, v in ag.items() if str(v).startswith("resolved")]
        agree = [k for k, v in ag.items() if v == "agree"]
        if dis:
            res.append(F("D4.4", D, "Reader agreement", "hold", f"Readers disagree on {', '.join(dis)}; cannot pick a value safely.",
                         dict(disagree=dis, alternatives={k: ag.get(k + '.__alt') for k in dis})))
        else:
            res.append(P("D4.4", D, "Reader agreement", f"{len(agree)} fields agree" + (f", {len(res_)} resolved by grounding/arithmetic" if res_ else "") + ".",
                         dict(agree=len(agree), resolved=res_)))
    # 5 arithmetic rebuild
    rebuilt = [f for f in inv.get("fills", []) if f["source"] == "computed" and f["field"] in ("total", "subtotal", "tax_amount")]
    if ext.get("total") is None:
        res.append(F("D4.5", D, "Arithmetic rebuild", "hold", "Total unreadable and cannot be rebuilt from lines + tax.", {}))
    elif rebuilt:
        res.append(P("D4.5", D, "Arithmetic rebuild", "Rebuilt: " + ", ".join(f"{f['field']} = {f['value']:,.2f} ({f['how']})" for f in rebuilt) + ".",
                     dict(rebuilt=rebuilt, acted=True)))
    else:
        res.append(P("D4.5", D, "Arithmetic rebuild", "Totals printed and readable; no rebuild needed.", na=True))
    # 6 fill from trusted data / corrections
    fills = [f for f in inv.get("fills", []) if f["source"] in ("vendor_master", "po", "terms", "computed") and f["field"] not in ("total", "subtotal", "tax_amount")]
    corr = inv.get("corrections", [])
    missing = inv.get("missing_unfillable", [])
    if not ctx.vendor:
        res.append(F("D4.6", D, "Fill / correct", "hold", "Vendor not found in vendor master" + (f" ('{ext.get('vendor_name')}')" if ext.get("vendor_name") else "") +
                     "; cannot verify bank or tax ID.", dict(vendor_match=ctx.vendor_match)))
    elif missing:
        res.append(F("D4.6", D, "Fill / correct", "hold", "Cannot fill from trusted data: " + ", ".join(m["field"] + (f" ({m['why']})" if m.get("why") else "") for m in missing) +
                     ". Vendor request sent" + (f"; internal ref {inv['internal_ref']}" if inv.get("internal_ref") else "") + ".",
                     dict(missing=missing, fills=fills, corrections=corr)))
    elif fills or corr:
        parts = [f"{f['field']} <- {f['source'].replace('_', ' ')}" for f in fills] + [f"{c['field']} corrected from '{c['from']}' to '{c['to']}'" for c in corr]
        res.append(P("D4.6", D, "Fill / correct", "; ".join(parts) + ".", dict(fills=fills, corrections=corr, acted=True)))
    else:
        res.append(P("D4.6", D, "Fill / correct", "Nothing missing; nothing corrected.", na=True))
    # 8 unexplained amounts on the page
    un = inv.get("page_amounts") or []
    if un:
        res.append(F("D4.8", D, "Amounts on the page", "hold",
                     f"{len(un)} amount(s) on the page not accounted for by the reading: " + ", ".join(u["text"] for u in un[:4]) +
                     ". It may be a handwritten correction or a charge the reader missed; a person checks.", dict(amounts=un[:8])))
    else:
        res.append(P("D4.8", D, "Amounts on the page", "Every amount on the page is accounted for by the extracted values."))
    # 9 marks over fields that nothing independent can confirm
    mk = {k: v for k, v in (inv.get("field_marks") or {}).items() if v.get("marked")}
    if mk:
        res.append(F("D4.9", D, "Marks over fields", "hold",
                     "A stain or ink mark covers the " + " and ".join(k.replace("_", " ") for k in mk) +
                     "; nothing independent can confirm it, so the vendor is asked to confirm.", dict(fields=mk)))
    else:
        res.append(P("D4.9", D, "Marks over fields", "No stain or ink over the invoice number or date.", dict(scored=list((inv.get("field_marks") or {}).keys()))))
    # 7 PO finder
    if ext.get("document_type") == "credit_note":
        res.append(P("D4.7", D, "PO", "Credit note; PO not required.", na=True))
    elif ctx.po_source == "invoice":
        if ctx.po_vendor_mismatch:
            res.append(F("D4.7", D, "PO", "hold", f"PO {ctx.po_id} belongs to a different vendor.", dict(po=ctx.po_id)))
        else:
            res.append(P("D4.7", D, "PO", f"PO {ctx.po_id} printed on invoice and found.", dict(po=ctx.po_id)))
    elif ctx.po_source == "corrected":
        res.append(P("D4.7", D, "PO", f"PO corrected to {ctx.po_id} (unique candidate; vendor, lines and amount match exactly).", dict(po=ctx.po_id, acted=True)))
    elif ctx.po_source == "inferred":
        res.append(P("D4.7", D, "PO", f"No PO printed; inferred {ctx.po_id} (unique exact match, score {ctx.po_finder['candidates'][0]['score']:.2f}).",
                     dict(ctx.po_finder, acted=True)))
    else:
        cands = (ctx.po_finder or {}).get("candidates", [])
        msg = "No PO printed and no unique match" + (f": candidates {', '.join(c['po_id'] + ' (' + format(c['score'], '.2f') + ')' for c in cands[:3])}" if cands else "") + "."
        if ext.get("po_number") and not ctx.po_id:
            msg = f"PO '{ext.get('po_number')}' not found and no unique correction" + (f" (candidates {', '.join(c['po_id'] for c in cands[:3])})" if cands else "") + "."
        res.append(F("D4.7", D, "PO", "hold", msg, dict(ctx.po_finder or {})))
    return res
