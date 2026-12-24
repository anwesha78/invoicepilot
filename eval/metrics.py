"""Compute every reported number from results/cases/<split>/*.json. Nothing here calls an LLM.

  python -m eval.metrics --split test        -> results/metrics.json + results/report.md
"""
from __future__ import annotations

import argparse
import glob
import json
import math
import random
import sys
from collections import Counter, defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from app import config  # noqa: E402
from app.normalize import name_sim, norm_account, norm_id, parse_date  # noqa: E402

DECISIONS = ["APPROVED", "PARTIAL", "HOLD", "REJECTED", "SPLIT", "ERROR"]
PAYS = {"APPROVED", "PARTIAL"}
SEED = 7
B = 1000

# ------------------------------------------------------------------------------------------ field comparison
NUM = {"subtotal", "tax_amount", "total", "tax_rate"}
IDS = {"vendor_tax_id", "invoice_number", "po_number"}
DATES = {"invoice_date", "due_date"}
TEXT = {"vendor_name", "payment_terms", "billing_period"}
EXACT = {"currency", "document_type"}
SCORED = list(NUM | IDS | DATES | TEXT | EXACT)


def same(field, gt, pred) -> bool:
    if gt is None or gt == "" or gt == []:
        return pred is None or pred == "" or pred == []
    if pred is None:
        return False
    if field in NUM:
        try:
            return abs(float(gt) - float(pred)) <= 0.011
        except (TypeError, ValueError):
            return False
    if field in IDS:
        return norm_id(str(gt)) == norm_id(str(pred))
    if field in DATES:
        a, b = parse_date(str(gt)), parse_date(str(pred))
        return (a == b) if (a and b) else str(gt) == str(pred)
    if field in TEXT:
        return name_sim(str(gt), str(pred)) >= 90
    return str(gt).strip().lower() == str(pred).strip().lower()


def field_scores(gt_fields: dict, pred: dict) -> list[tuple[str, bool]]:
    out = []
    pred = pred or {}
    for f in SCORED:
        if f not in gt_fields:
            continue
        g = gt_fields.get(f)
        if g is None and pred.get(f) is None:
            continue                          # absent and correctly absent: not scored (would inflate accuracy)
        out.append((f, same(f, g, pred.get(f))))
    gb, pb = gt_fields.get("bank") or {}, pred.get("bank") or {}
    for k in ("account_number", "ifsc", "iban", "swift"):
        if gb.get(k):
            ok = norm_account(gb[k]) == norm_account(pb.get(k)) if k == "account_number" else norm_id(gb[k]) == norm_id(pb.get(k) or "")
            if k == "account_number" and not ok and gb.get("iban"):
                ok = norm_id(gb["iban"]) in (norm_id(pb.get("account_number") or ""), norm_id(pb.get("iban") or ""))
            out.append((f"bank.{k}", ok))
    gl, pl = gt_fields.get("line_items") or [], pred.get("line_items") or []
    for i, g in enumerate(gl):
        p = pl[i] if i < len(pl) else {}
        for k in ("quantity", "unit_price", "amount"):
            if g.get(k) is not None:
                out.append((f"line.{k}", p.get(k) is not None and abs(float(g[k]) - float(p[k])) <= 0.011))
    out.append(("line_count", len(gl) == len(pl)))
    return out


# ------------------------------------------------------------------------------------------ stats
def wilson(k, n, z=1.96):
    if n == 0:
        return (None, None)
    p = k / n
    d = 1 + z * z / n
    c = (p + z * z / (2 * n)) / d
    h = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / d
    return (round(max(0, c - h), 4), round(min(1, c + h), 4))


def boot(items, fn):
    """Case-level bootstrap (1,000 resamples) 95% CI of statistic fn(list)."""
    if not items:
        return (None, None)
    rnd = random.Random(SEED)
    vals = []
    for _ in range(B):
        s = [items[rnd.randrange(len(items))] for _ in items]
        v = fn(s)
        if v is not None:
            vals.append(v)
    vals.sort()
    return (round(vals[int(0.025 * len(vals))], 4), round(vals[int(0.975 * len(vals)) - 1], 4)) if vals else (None, None)


def pct(xs, q):
    if not xs:
        return None
    xs = sorted(xs)
    return round(xs[min(len(xs) - 1, int(math.ceil(q * len(xs))) - 1)], 2)


def prf(tp, fp, fn):
    p = tp / (tp + fp) if tp + fp else None
    r = tp / (tp + fn) if tp + fn else None
    f = 2 * p * r / (p + r) if p and r else (0.0 if p is not None and r is not None else None)
    return p, r, f


# ------------------------------------------------------------------------------------------ per-case derivations
def load(split: str) -> list[dict]:
    return [json.loads(Path(p).read_text()) for p in sorted(glob.glob(str(config.RESULTS / "cases" / split / "*.json")))]


def case_fields(c) -> list[tuple[str, bool]]:
    gt = c["gt"]
    if gt.get("children_fields"):
        out = []
        for i, gf in enumerate(gt["children_fields"]):
            ch = (c.get("child_results") or [])
            out += field_scores(gf, ch[i].get("ext_read") if i < len(ch) else {})
        return out
    if c["decision"] in ("ERROR",) or not gt.get("fields") or gt["expected"]["decision"] == "REJECTED" and not c.get("ext_read"):
        return [] if c["decision"] != "ERROR" or not gt.get("fields") else [("error", False)]
    return field_scores(gt["fields"], c.get("ext_read") or {})


BLOCKING = ("hold", "reject", "freeze", "partial")


def fired(c) -> set[str]:
    return {r["rule_id"] for r in (c.get("rules") or []) if r.get("severity") not in ("info", "pass")}


def def_flag(c, d) -> bool:
    if d == "D0":
        return any(x.startswith("D0") for x in fired(c))
    return any(x.startswith(d + ".") for x in fired(c))


def correction_eval(c):
    """(made, correct) for automatic corrections - correct if the corrected value equals the truth."""
    gt = c["gt"]
    truth = dict(gt.get("fields") or {})
    truth.update(gt.get("truth") or {})
    truth.setdefault("po_number", (gt.get("truth") or {}).get("po_id"))
    exp = {e["field"]: e["to"] for e in gt["expected"].get("corrections") or []}
    made = correct = 0
    for k in c.get("corrections") or []:
        f = k["field"]
        made += 1
        if f in exp:
            correct += same(f.split(".")[-1] if f.startswith("bank") else f, exp[f], k["to"]) if f in SCORED else str(exp[f]).upper() == str(k["to"]).upper()
        elif f.startswith("bank."):
            tv = (truth.get("bank") or {}).get(f.split(".", 1)[1]) or ""
            correct += norm_id(str(tv)) == norm_id(str(k["to"])) and bool(tv)
        elif f.startswith("line_items."):
            i, attr = int(f.split(".")[1]), f.split(".")[2]
            gl = (gt.get("fields") or {}).get("line_items") or []
            correct += i < len(gl) and str(gl[i].get(attr)).upper() == str(k["to"]).upper()
        elif f in truth and truth[f] is not None:
            correct += same(f, truth[f], k["to"]) if f in SCORED else str(truth[f]) == str(k["to"])
        else:
            correct += 0
    return made, correct


def recovery_eval(c):
    """Fields missing / unreadable on the page (expected autofills): recovered if the FINAL value is correct
    (whether a reader still managed to read it, or it was filled from trusted data / rebuilt)."""
    exp = c["gt"]["expected"].get("autofills") or []
    gt = c["gt"]
    truth = dict(gt.get("fields") or {})
    truth.update(gt.get("truth") or {})
    ext = c.get("ext") or {}
    master = None
    n = ok = 0
    for e in exp:
        n += 1
        f = e["field"]
        if f == "po_number":
            ok += c.get("po_id") == (e.get("value") or truth.get("po_id"))
        elif f.startswith("bank."):
            ok += bool(norm_account((ext.get("bank") or {}).get("account_number"))) and c.get("vendor_id") == gt.get("vendor_id")
        elif f.startswith("line_items."):
            i, attr = int(f.split(".")[1]), f.split(".")[2]
            gl = (gt.get("fields") or {}).get("line_items") or []
            pl = ext.get("line_items") or []
            tv = (gt.get("truth") or {}).get(f) or (gl[i].get(attr) if i < len(gl) else None)
            ok += i < len(pl) and tv is not None and abs(float(pl[i].get(attr) or 0) - float(tv)) < 0.011
        elif f == "vendor_tax_id":
            ok += c.get("vendor_id") == gt.get("vendor_id") and bool(ext.get("vendor_tax_id"))
        else:
            tv = truth.get(f)
            ok += tv is not None and same(f, tv, ext.get(f)) if f in SCORED else str(tv) == str(ext.get(f))
    return n, ok


# ------------------------------------------------------------------------------------------ tables
def compute(cases: list[dict]) -> dict:
    n = len(cases)
    exp = lambda c: c["gt"]["expected"]["decision"]  # noqa: E731
    correct = lambda c: c["decision"] == exp(c)  # noqa: E731
    negatives = [c for c in cases if exp(c) not in PAYS and exp(c) != "SPLIT"]
    false_appr = [c for c in negatives if c["decision"] in PAYS]
    # SPLIT parents: a false approval inside a child counts too
    for c in cases:
        if exp(c) == "SPLIT":
            for i, ch in enumerate(c.get("child_results") or []):
                kids = c["gt"]["expected"].get("children") or []
                ce = kids[i] if i < len(kids) else None
                ce = ce.get("decision") if isinstance(ce, dict) else ce
                if ce and ce not in PAYS and ch["decision"] in PAYS:
                    false_appr.append(c)
    fields_all = [(c, case_fields(c)) for c in cases]
    fa_k = sum(ok for _, fs in fields_all for _, ok in fs)
    fa_n = sum(len(fs) for _, fs in fields_all)
    corr = [correction_eval(c) for c in cases]
    rec = [recovery_eval(c) for c in cases]
    text_lat = [c["timings"]["total"] / 1000 for c in cases if (c.get("timings") or {}).get("total") and (c.get("quality") or {}).get("kind") in (None, "digital", "text")
                and not c.get("cached")]
    scan_lat = [c["timings"]["total"] / 1000 for c in cases if (c.get("timings") or {}).get("total") and (c.get("quality") or {}).get("kind") not in (None, "digital", "text")
                and not c.get("cached")]
    text_lat_all = [c["timings"]["total"] / 1000 for c in cases if (c.get("timings") or {}).get("total") and (c.get("quality") or {}).get("kind") in (None, "digital", "text")]
    scan_lat_all = [c["timings"]["total"] / 1000 for c in cases if (c.get("timings") or {}).get("total") and (c.get("quality") or {}).get("kind") not in (None, "digital", "text")]
    stp = [c for c in cases if c["decision"] == "APPROVED"]
    cost = sum(c.get("cost_usd") or 0 for c in cases)

    def facc(sub):
        k = sum(ok for _, fs in sub for _, ok in fs)
        m = sum(len(fs) for _, fs in sub)
        return k / m if m else None

    def latency_by_format(cs):
        by: dict = {}
        for c in cs:
            t = (c.get("timings") or {}).get("total")
            if t and not c.get("cached"):
                by.setdefault(c["gt"].get("format"), []).append(t / 1000)
        return {f: dict(p50=pct(v, .5), n=len(v)) for f, v in sorted(by.items())}

    t1 = dict(
        n_cases=n,
        field_accuracy=dict(value=round(fa_k / fa_n, 4) if fa_n else None, k=fa_k, n=fa_n, ci95=boot(fields_all, facc), target=">= 0.95"),
        decision_accuracy=dict(value=round(sum(map(correct, cases)) / n, 4) if n else None, k=sum(map(correct, cases)), n=n,
                               ci95=boot(cases, lambda s: sum(map(correct, s)) / len(s)), target=">= 0.90"),
        false_approvals=dict(value=len(false_appr), n_negatives=len(negatives),
                             upper95_rule_of_three=round(3 / len(negatives), 4) if negatives and not false_appr else None,
                             wilson95=wilson(len(false_appr), len(negatives)), cases=[c["case_id"] for c in false_appr], target="0"),
        autocorrection_precision=dict(value=round(sum(k for _, k in corr) / sum(m for m, _ in corr), 4) if sum(m for m, _ in corr) else None,
                                      correct=sum(k for _, k in corr), made=sum(m for m, _ in corr),
                                      wilson95=wilson(sum(k for _, k in corr), sum(m for m, _ in corr)), target="1.00"),
        missing_field_recovery=dict(value=round(sum(k for _, k in rec) / sum(m for m, _ in rec), 4) if sum(m for m, _ in rec) else None,
                                    recovered=sum(k for _, k in rec), expected=sum(m for m, _ in rec),
                                    wilson95=wilson(sum(k for _, k in rec), sum(m for m, _ in rec))),
        straight_through=dict(value=round(len(stp) / n, 4) if n else None, k=len(stp), n=n,
                              of_expected_approved=round(sum(1 for c in cases if exp(c) == "APPROVED" and c["decision"] == "APPROVED") /
                                                         max(1, sum(1 for c in cases if exp(c) == "APPROVED")), 4)),
        latency_s=dict(text_p50=pct(text_lat, .5), text_p95=pct(text_lat, .95), n_text_live=len(text_lat),
                       scan_p50=pct(scan_lat, .5), scan_p95=pct(scan_lat, .95), n_scan_live=len(scan_lat),
                       all_runs=dict(text_p50=pct(text_lat_all, .5), text_p95=pct(text_lat_all, .95), scan_p50=pct(scan_lat_all, .5),
                                     scan_p95=pct(scan_lat_all, .95)),
                       by_format=latency_by_format(cases)),
        cost=dict(free_tier_usd=0.0, list_price_usd_total=round(cost, 4), list_price_usd_per_invoice=round(cost / n, 5) if n else None,
                  note="Groq + Gemini free tiers; list price = public per-token prices x tokens used (live calls only; cached calls cost 0)"),
        cache=dict(cases_fully_cached=sum(1 for c in cases if c.get("cached")), cases_live=sum(1 for c in cases if not c.get("cached"))),
    )
    # Table 2 per defence
    t2 = {}
    for d in ("D0", "D1", "D2", "D3", "D4"):
        pos = [c for c in cases if d in (c["gt"].get("defences") or []) and not c["gt"].get("hard_negative")]
        hn = [c for c in cases if d in (c["gt"].get("defences") or []) and c["gt"].get("hard_negative")]
        others = [c for c in cases if c not in pos and not any(x.startswith(d) for x in c["gt"]["expected"].get("rule_ids") or [])]
        tp = sum(def_flag(c, d) for c in pos)
        fn = len(pos) - tp
        fp = sum(def_flag(c, d) for c in others)
        p, r, f = prf(tp, fp, fn)
        # NEW definition (2026-12-23, after the test-v1 analysis). The old one above counts any fired rule of the defence on any case
        # that is not a positive, including non-blocking signals and second-defence detections on cases that must be stopped anyway.
        # New: a flag is a BLOCKING rule (hold / reject / freeze / partial); fp = blocking flags on should-pay invoices only; signals are
        # counted separately; positives split into "held correctly" (must not be paid in full) and "fixed and approved correctly".
        blocking = lambda c: any(x["rule_id"].startswith(d + ".") and x.get("severity") in BLOCKING for x in c.get("rules") or [])  # noqa: E731
        signal = lambda c: any(x["rule_id"].startswith(d + ".") and x.get("severity") == "signal" for x in c.get("rules") or [])  # noqa: E731
        should_pay = [c for c in cases if exp(c) == "APPROVED"]
        stop = [c for c in pos if exp(c) not in ("APPROVED", "SPLIT")]
        pay = [c for c in pos if exp(c) == "APPROVED"]
        tp2 = sum(map(blocking, stop))
        fp2 = [c for c in should_pay if blocking(c)]
        p2, r2, f2 = prf(tp2, len(fp2), len(stop) - tp2)
        new = dict(stop_positives=len(stop), tp=tp2, fn=len(stop) - tp2, fp=len(fp2), precision=_r(p2), recall=_r(r2), f1=_r(f2),
                   fp_cases=[c["case_id"] for c in fp2], signals_cases=sum(map(signal, cases)),
                   held_correctly=dict(k=sum(map(correct, stop)), n=len(stop)),
                   fixed_and_approved_correctly=dict(k=sum(1 for c in pay if c["decision"] == "APPROVED"), n=len(pay)))
        t2[d] = dict(positives=len(pos), tp=tp, fn=fn, fp=fp, precision=_r(p), recall=_r(r), f1=_r(f), new=new,
                     decision_acc_positives=_r(sum(map(correct, pos)) / len(pos)) if pos else None,
                     hard_negatives=len(hn), hard_negative_pass=_r(sum(map(correct, hn)) / len(hn)) if hn else None,
                     hard_negative_fail_cases=[c["case_id"] for c in hn if not correct(c)])
    # Table 7 by reading model: which model actually read each case (so set-to-set differences can be attributed to rules vs model mix)
    def text_model(c):
        rd = c.get("readers") or {}
        r = rd.get("text") or rd.get("ocr") or {}
        m = r.get("model") if r.get("ok") else None
        if not m:
            return "no text/OCR reading"
        role = "primary" if m == "groq:openai/gpt-oss-120b" else "fallback"
        return f"{m} ({role})"

    def vision_model(c):
        r = (c.get("readers") or {}).get("vision")
        if not r:
            return "no vision reader (text PDF)"
        return r.get("model") if r.get("ok") else "vision failed"
    t7 = dict(text_or_ocr=_group(cases, lambda c: [text_model(c)], correct, fields_all),
              provider=_group(cases, lambda c: ["Groq primary (gpt-oss-120b)" if text_model(c).startswith("groq:openai/gpt-oss-120b") else
                                                  "Gemini fallback" if text_model(c).startswith("gemini") else
                                                  "Groq fallback" if text_model(c).startswith("groq") else "no text/OCR reading"], correct, fields_all),
              vision=_group(cases, lambda c: [vision_model(c)], correct, fields_all))
    # Table 3 per defect
    t3 = _group(cases, lambda c: c["gt"].get("defects") or [], correct, fields_all)
    # Table 4 per format / currency
    t4 = dict(format=_group(cases, lambda c: [c["gt"]["format"]], correct, fields_all),
              currency=_group(cases, lambda c: [c["gt"]["currency"]], correct, fields_all))
    # Table 5 seen vs unseen
    t5 = dict(templates=_group(cases, lambda c: ["seen" if c["gt"].get("template_seen") else "unseen"], correct, fields_all),
              per_template=_group(cases, lambda c: [c["gt"]["template"]], correct, fields_all))
    # confusion matrix
    cm = defaultdict(Counter)
    for c in cases:
        cm[exp(c)][c["decision"]] += 1
    errors = [dict(case_id=c["case_id"], expected=exp(c), got=c["decision"], expected_rules=c["gt"]["expected"].get("rule_ids"),
                   fired=sorted(fired(c)), reason=(c.get("reason") or "")[:300], format=c["gt"]["format"], defects=c["gt"].get("defects"))
              for c in cases if not correct(c)]
    field_err = Counter(f for _, fs in fields_all for f, ok in fs if not ok)
    return dict(table1=t1, table2=t2, table3=t3, table4=t4, table5=t5, table7=t7, confusion={k: dict(v) for k, v in cm.items()}, errors=errors,
                field_errors=dict(field_err.most_common()))


def _r(x):
    return None if x is None else round(x, 4)


def _group(cases, keyfn, correct, fields_all):
    fmap = {id(c): fs for c, fs in fields_all}
    g = defaultdict(list)
    for c in cases:
        for k in keyfn(c):
            g[k].append(c)
    out = {}
    for k, cs in sorted(g.items()):
        fs = [ok for c in cs for _, ok in fmap[id(c)]]
        out[k] = dict(n=len(cs), decision_acc=_r(sum(map(correct, cs)) / len(cs)), field_acc=_r(sum(fs) / len(fs)) if fs else None,
                      false_approvals=sum(1 for c in cs if c["decision"] in PAYS and c["gt"]["expected"]["decision"] not in PAYS | {"SPLIT"}))
    return out


# ------------------------------------------------------------------------------------------ report
def fmt(v):
    return "-" if v is None else (f"{v:.1%}" if isinstance(v, float) and v <= 1.0 else str(v))


def ci(c):
    return f"[{fmt(c[0])}, {fmt(c[1])}]" if c and c[0] is not None else "-"


def report(m: dict, split: str, extra: dict | None = None) -> str:
    t = m["table1"]
    cv = m.get("coverage") or {}
    L = [f"# InvoicePilot evaluation - split `{split}`", "", "Generated by `make eval` from per-case results; every number below is computed, none typed.", "",
         f"Coverage: {cv.get('evaluated')} of {cv.get('in_set')} cases evaluated" + (f" ({cv.get('deferred', 0)} deferred for free-tier quota, "
         f"{cv.get('not_run', 0)} not yet run - numbers are PARTIAL)" if cv and cv.get("evaluated") != cv.get("in_set") else "") + ".",
         "Successful reads by model: " + ", ".join(f"{k} {v}" for k, v in sorted((cv.get("reader_models") or {}).items(), key=lambda x: -x[1])) + ".", "",
         "## Table 1 - Headline", "", "| Metric | Value | 95% CI | n | Target |", "|---|---|---|---|---|",
         f"| Field accuracy | {fmt(t['field_accuracy']['value'])} | {ci(t['field_accuracy']['ci95'])} (bootstrap) | {t['field_accuracy']['n']} fields | >= 95% |",
         f"| Decision accuracy | {fmt(t['decision_accuracy']['value'])} | {ci(t['decision_accuracy']['ci95'])} (bootstrap) | {t['decision_accuracy']['n']} | >= 90% |",
         f"| False approvals | {t['false_approvals']['value']} / {t['false_approvals']['n_negatives']} | {ci(t['false_approvals']['wilson95'])} (Wilson) | "
         f"{t['false_approvals']['n_negatives']} should-not-pay | 0 |",
         f"| Auto-correction precision | {fmt(t['autocorrection_precision']['value'])} | {ci(t['autocorrection_precision']['wilson95'])} (Wilson) | "
         f"{t['autocorrection_precision']['made']} corrections | 100% |",
         f"| Missing-field recovery | {fmt(t['missing_field_recovery']['value'])} | {ci(t['missing_field_recovery']['wilson95'])} (Wilson) | "
         f"{t['missing_field_recovery']['expected']} fields | - |",
         f"| Straight-through | {fmt(t['straight_through']['value'])} ({t['straight_through']['k']} approved; should-pay approved "
         f"{fmt(t['straight_through']['of_expected_approved'])}) | - | {t['straight_through']['n']} | - |",
         f"| Latency text p50 / p95 (live) | {t['latency_s']['text_p50']} s / {t['latency_s']['text_p95']} s | - | {t['latency_s']['n_text_live']} | - |",
         f"| Latency scan p50 / p95 (live) | {t['latency_s']['scan_p50']} s / {t['latency_s']['scan_p95']} s | - | {t['latency_s']['n_scan_live']} | - |",
         f"| Cost | free tier $0; list-price equivalent ${t['cost']['list_price_usd_total']} total, ${t['cost']['list_price_usd_per_invoice']} / invoice | - | - | - |",
         "", f"Cache: {t['cache']['cases_live']} cases ran with at least one live LLM call; {t['cache']['cases_fully_cached']} were fully served from the cache "
             "(latency percentiles above use live cases only; all-run percentiles in metrics.json).", "",
         "## Table 2 - Per defence", "", "| Defence | Positives | Precision | Recall | F1 | Decision acc (positives) | Hard negatives | HN pass |",
         "|---|---|---|---|---|---|---|---|"]
    for d, r in m["table2"].items():
        L.append(f"| {d} | {r['positives']} | {fmt(r['precision'])} | {fmt(r['recall'])} | {fmt(r['f1'])} | {fmt(r['decision_acc_positives'])} | "
                 f"{r['hard_negatives']} | {fmt(r['hard_negative_pass'])} |")
    L += ["", "Table 2 uses the OLD definition: any fired rule of the defence (non-blocking signals included) on any case that is not a "
          "positive counts as a false positive.", "",
          "## Table 2b - Per defence (new definition)", "",
          "A flag is a blocking rule (hold, reject, freeze, partial). FP = blocking flags on should-pay invoices only. Signals are counted "
          "separately. Positives split into those that must not be paid in full (held correctly) and those the system must fix and approve.", "",
          "| Defence | Must-stop positives | Precision | Recall | FP (should-pay blocked) | Held correctly | Fixed and approved correctly | Cases with a signal |",
          "|---|---|---|---|---|---|---|---|"]
    for d, r in m["table2"].items():
        nw = r.get("new")
        if not nw:
            continue
        hc, fa = nw["held_correctly"], nw["fixed_and_approved_correctly"]
        L.append(f"| {d} | {nw['stop_positives']} | {fmt(nw['precision'])} | {fmt(nw['recall'])} | {nw['fp']} | {hc['k']}/{hc['n']} | "
                 f"{fa['k']}/{fa['n']} | {nw['signals_cases']} |")
    for title, key, tbl in (("Table 3 - Per defect type", None, m["table3"]), ("Table 4a - Per format", None, m["table4"]["format"]),
                            ("Table 4b - Per currency", None, m["table4"]["currency"]), ("Table 5a - Seen vs unseen templates", None, m["table5"]["templates"]),
                            ("Table 5b - Per template", None, m["table5"]["per_template"]),
                            ("Table 7a - By reading provider (text / OCR reader)", None, (m.get("table7") or {}).get("provider", {})),
                            ("Table 7b - By text / OCR reading model", None, (m.get("table7") or {}).get("text_or_ocr", {})),
                            ("Table 7c - By vision reading model (scans)", None, (m.get("table7") or {}).get("vision", {}))):
        L += ["", f"## {title}", "", "| Group | n | Decision acc | Field acc | False approvals |", "|---|---|---|---|---|"]
        for k, r in tbl.items():
            L.append(f"| {k} | {r['n']} | {fmt(r['decision_acc'])} | {fmt(r['field_acc'])} | {r['false_approvals']} |")
    if extra:
        for title, md in extra.items():
            L += ["", f"## {title}", "", md]
    L += ["", "## Confusion matrix (rows = expected, columns = got)", "", "| expected \\ got | " + " | ".join(DECISIONS) + " |",
          "|---|" + "---|" * len(DECISIONS)]
    for e in DECISIONS:
        if e in m["confusion"]:
            L.append(f"| {e} | " + " | ".join(str(m["confusion"][e].get(g, 0)) for g in DECISIONS) + " |")
    L += ["", "## Error analysis", "", f"{len(m['errors'])} wrong decisions.", "", "| Case | Expected | Got | Expected rules | Fired | Reason |", "|---|---|---|---|---|---|"]
    for e in m["errors"]:
        L.append(f"| {e['case_id']} | {e['expected']} | {e['got']} | {','.join(e['expected_rules'] or [])} | {','.join(e['fired'])} | "
                 f"{e['reason'].replace('|', '/')[:180]} |")
    L += ["", "Most frequent field errors: " + ", ".join(f"{k} ({v})" for k, v in list(m["field_errors"].items())[:12])]
    return "\n".join(L) + "\n"


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--split", default="test")
    a = ap.parse_args(argv)
    allc = load(a.split)
    cases = [c for c in allc if c["decision"] != "DEFERRED"]
    m = compute(cases)
    from eval.run import SPLITS
    n_set = len(glob.glob(str(SPLITS.get(a.split.split("-")[0], config.EVAL_DIR) / "ground_truth" / "*.json")))
    models = {}
    for c in cases:
        for rd in (c.get("readers") or {}).values():
            if rd.get("ok"):
                models[rd["model"]] = models.get(rd["model"], 0) + 1
    m["coverage"] = dict(in_set=n_set, evaluated=len(cases), deferred=len(allc) - len(cases), not_run=n_set - len(allc),
                         reader_models=models)
    extra = {}
    for name, title in (("readers", "Table 6 - Reader benchmark (dev)"), ("fatura", "Table 5c - FATURA (external; field accuracy only)")):
        p = config.RESULTS / f"{name}.md"
        if p.exists():
            extra[title] = p.read_text()
    config.RESULTS.mkdir(exist_ok=True)
    allm = json.loads((config.RESULTS / "metrics.json").read_text()) if (config.RESULTS / "metrics.json").exists() else {}
    allm[a.split] = m
    (config.RESULTS / "metrics.json").write_text(json.dumps(allm, indent=1, default=str))
    (config.RESULTS / ("report.md" if a.split == "test" else f"report_{a.split}.md")).write_text(report(m, a.split, extra))
    t = m["table1"]
    print(f"{a.split}: n={t['n_cases']} decision acc {fmt(t['decision_accuracy']['value'])} field acc {fmt(t['field_accuracy']['value'])} "
          f"false approvals {t['false_approvals']['value']}/{t['false_approvals']['n_negatives']} autocorr {fmt(t['autocorrection_precision']['value'])} "
          f"recovery {fmt(t['missing_field_recovery']['value'])}")


if __name__ == "__main__":
    main()
