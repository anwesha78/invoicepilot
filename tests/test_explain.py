from app.explain import explain, field_label
from app.fmt import amount, money, regroup


def test_indian_grouping_and_other_currencies():
    assert amount(808858.4, "INR") == "8,08,858.40"
    assert amount(12345678.9, "INR") == "1,23,45,678.90"
    assert amount(999, "INR") == "999.00"
    assert money(808858.4, "INR") == "₹8,08,858.40"
    assert money(808858.4, "USD") == "$808,858.40"
    assert money(1234.5, "EUR") == "€1,234.50"
    assert money(-50, "GBP") == "-£50.00"
    assert regroup("hold 808,858.40 and 2,905.28", "INR") == "hold 8,08,858.40 and 2,905.28"


def _rule(rid, sev, msg, ev=None, passed=False):
    return dict(rule_id=rid, severity=sev, message=msg, evidence=ev or {}, passed=passed)


def test_frozen_reason_is_plain_english():
    rules = [_rule("D2.1", "freeze", "Invoice account xxxxxxxxx8586 differs from verified master account xxxxxxxxxx4126. Payment frozen.",
                   dict(invoice="xxxxxxxxx8586", master="xxxxxxxxxx4126")),
             _rule("D2.2", "freeze", "IFSC IDFB0429299 != master UTIB0329069; bank 'IDFC First Bank' != master 'Axis Bank'.",
                   dict(issues=["IFSC IDFB0429299 != master UTIB0329069", "bank 'IDFC First Bank' != master 'Axis Bank'"]))]
    e = explain(dict(decision="HOLD", freeze=1, currency="INR"), rules)
    assert e["headline"].startswith("Payment frozen")
    texts = [p["text"] for p in e["points"]]
    assert texts[0] == "Bank account on the invoice (…8586) doesn't match the verified account (…4126)."
    assert all("!=" not in t and ";" not in t for t in texts)
    assert [p["rule_id"] for p in e["points"]] == ["D2.1", "D2.2"]


def test_partial_headline_uses_indian_grouping():
    e = explain(dict(decision="PARTIAL", currency="INR", payable=808858.40, held=2905.28),
                [_rule("D3.2", "partial", "x", dict(issues=[dict(line=1, item="KLI-BKR5", billed=10, received_unbilled=8)]))])
    assert "₹8,08,858.40" in e["headline"] and "₹2,905.28" in e["headline"]
    assert e["points"][0]["text"] == "Line 1 (KLI-BKR5) bills 10, but only 8 received are still unbilled."


def test_duplicate_points_do_not_repeat_the_original():
    rules = [_rule("D1.3", "reject", "Invoice no. 'INV-01158' normalises to '1158', same as INV-01158 from this vendor.", dict(original="INV-01158")),
             _rule("D1.4", "reject", "Same vendor, PO, line items and total as INV-01158 (renumbered duplicate).", dict(original="INV-01158"))]
    e = explain(dict(decision="REJECTED", currency="INR"), rules, dict(d1=dict(original=dict(invoice_no="INV-01158", paid_date="2026-12-12"))))
    assert e["headline"] == "Rejected as a duplicate of invoice INV-01158, already paid on 12 Dec 2026."
    assert not any("as INV-01158" in p["text"] for p in e["points"])


def test_field_labels():
    assert field_label("invoice_number") == "invoice number"
    assert field_label("line_items.0.amount") == "line 1 amount"
