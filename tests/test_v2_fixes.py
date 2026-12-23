"""One test per fix from the test-v2 error analysis (2026-12-24). Offline: hand-built extractions, no LLM, no test-set data.

Root causes of the 2 false approvals in test v2:
  t2-100 invalid GSTIN, wrong check character '0' read as 'O' and "repaired" O -> D to the master GSTIN
         -> a tax ID that fails its check as read is never corrected to a valid value unless the check character is untouched
            or every reader read the corrected value
  t2-084 crop removed every printed amount; both readers computed qty x price and their agreement counted as grounding
         -> reader agreement alone is not grounding for an amount: located on the page, or proven by arithmetic from located values,
            and a total is never derived from derived amounts alone
"""
from __future__ import annotations

from test_rules import GSTIN, db, ext_ok, run  # noqa: F401  (db is a pytest fixture)

from app.corrections import fix_tax_id, tax_id_correction_allowed
from app.grounding import PageIndex
from app.normalize import gstin_checksum, valid_gstin
from app.verify import arithmetic, merge_readers, prove_amounts

LOOK = {"D": "0", "0": "O", "O": "0", "Z": "2", "2": "Z", "5": "S", "S": "5", "B": "8", "8": "B", "1": "I", "I": "1"}


def _lookalike_gstin():
    """A valid GSTIN whose check character has an OCR look-alike, and the same GSTIN printed with that look-alike (invalid)."""
    for k in range(1000, 9999):
        f14 = f"29ABCCD{k}E1Z"
        good = f14 + gstin_checksum(f14)
        if good[14] in LOOK:
            return good, f14 + LOOK[good[14]]
    raise AssertionError


# ---------------------------------------------------------------- t2-100 (a): never "correct" a failing check character
def test_invalid_gstin_is_not_corrected_to_master_when_repair_touches_check_character():
    good, bad = _lookalike_gstin()
    assert valid_gstin(good) and not valid_gstin(bad)
    fx = fix_tax_id(bad, {good})
    assert fx == good                                                         # the look-alike repair finds the master value ...
    assert not tax_id_correction_allowed(bad, fx, [bad])                      # ... and must not apply it with one reader
    assert not tax_id_correction_allowed(bad, fx, [bad, good])                # readers disagree: only one read the valid value
    assert tax_id_correction_allowed(bad, good, [good, good])                 # every reader read it: allowed
    body = good[:5] + ("X" if good[5] != "X" else "Y") + good[6:]           # a repair that leaves the check character as read
    assert tax_id_correction_allowed(body, good, [body])


def test_both_readers_reading_the_same_lookalike_check_character_stay_invalid():
    good, bad = _lookalike_gstin()
    merged, agree = merge_readers(ext_ok(vendor_tax_id=bad), ext_ok(vendor_tax_id=bad), PageIndex([dict(page=1, words=[])]))
    assert merged["vendor_tax_id"] == bad and agree["vendor_tax_id"] == "agree"
    assert not tax_id_correction_allowed(bad, fix_tax_id(bad, {good}), [bad, bad])    # both read the look-alike: no repair -> D0.5 holds


def test_invalid_gstin_on_invoice_holds_with_vendor_request(db):
    _, bad = _lookalike_gstin()
    rs, dec, _ = run(db, ext_ok(vendor_tax_id=bad))
    assert rs["D0.5"].severity == "hold" and dec["decision"] != "APPROVED"


# ---------------------------------------------------------------- t2-084 (b): reader agreement is not grounding for amounts
def _prov(located: set, e: dict) -> dict:
    paths = ["subtotal", "tax_amount", "total"] + [f"line_items.{i}.{k}" for i in range(len(e["line_items"])) for k in ("quantity", "unit_price", "amount")]
    return {p: dict(grounded=p in located, source="invoice", corroborated=True) for p in paths}   # corroborated = readers agreed


def test_cropped_amounts_are_not_proven_by_reader_agreement_or_qty_times_price():
    e = ext_ok()
    qp = {f"line_items.{i}.{k}" for i in range(2) for k in ("quantity", "unit_price")}
    prov = _prov(qp, e)                              # only quantities and prices printed; amounts, subtotal, tax, total cropped off
    unproven = prove_amounts(e, prov, arithmetic(e))
    assert "total" in unproven and "subtotal" not in unproven            # lines and subtotal follow from qty x price ...
    assert prov["line_items.0.amount"].get("proof")                      # ... but the billed total is never derived from derived amounts


def test_blurred_total_with_printed_subtotal_and_tax_is_proven():
    e = ext_ok()
    located = {p for p in _prov(set(), e)} - {"total"}
    prov = _prov(located, e)
    assert prove_amounts(e, prov, arithmetic(e)) == [] and prov["total"].get("proof")


def test_unproven_amount_holds_under_d4_3(db):
    rs, dec, _ = run(db, ext_ok(), unproven_amounts=["total"])
    assert rs["D4.3"].severity == "hold" and not rs["D4.3"].passed and dec["decision"] == "HOLD"


# ---------------------------------------------------------------- dev-051: subtotal-sum proof for line amounts OCR missed
def _dev051_like():
    e = ext_ok()
    located = {"subtotal", "total", "tax_amount", "line_items.0.amount", "line_items.0.quantity", "line_items.1.quantity"}
    return e, _prov(located, e)                     # line 2 amount and both unit prices not found on a blurred page


def test_missing_line_amounts_summing_to_printed_subtotal_are_proven():
    e, prov = _dev051_like()
    assert prove_amounts(e, prov, arithmetic(e)) == [] and "printed subtotal" in prov["line_items.1.amount"]["proof"]


def test_crop_that_removes_the_subtotal_still_holds():
    e, prov = _dev051_like()
    for k in ("subtotal", "total", "tax_amount", "line_items.0.amount"):
        prov[k]["grounded"] = False                 # amounts column cropped: nothing anchors the lines
    assert "line_items.1.amount" in prove_amounts(e, prov, arithmetic(e))


def test_line_amounts_not_summing_to_printed_subtotal_still_hold():
    e, prov = _dev051_like()
    e["line_items"][1].update(quantity=11, amount=11000.0)          # qty x price holds per line, but the sum misses the printed subtotal
    assert "line_items.1.amount" in prove_amounts(e, prov, arithmetic(e))
