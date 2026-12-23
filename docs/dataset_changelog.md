## Dataset changelog

### Pre-registration — 2026-12-24 (written before test v3 was generated)

**Test v3 is the final evaluation. No fixes will be made after it; its results are reported as-is.**

### Dev extension — 2026-12-23: 16 dev cases added after the test-v1 error analysis

The test-v1 error analysis found four defect types that dev did not contain at all (dev's damage cases were only blur and fade),
which is why tuning never saw them and why test v2 exists. To verify the fixes on dev, not on test, dev gained 16 cases
(`build.py --extend-dev`, dev seed family 1101+, first clash-free seed 1126; new dev-only vendors `DN01-DN08`, `DNX1-DNX3`; POs from
38000), each failure type twice plus pass-cases that must still be approved:

| case ids | kind | expected |
|---|---|---|
| dev-087, 088 | handwritten correction of the total | HOLD |
| dev-089, 090 | stain over the invoice number | HOLD |
| dev-091, 092 | handwritten remark that is not an amount | APPROVED |
| dev-093 | stain over the total (rebuilt by arithmetic) | APPROVED |
| dev-094 | stain over a line description | APPROVED |
| dev-095, 096 | stated tax rate differs from the applied rate | HOLD |
| dev-097, 098 | rounding difference on the total | APPROVED |
| dev-099, 100 | typo PO; a second PO of the vendor has identical lines | HOLD |
| dev-101, 102 | typo PO; a second PO has the same items with larger quantities | APPROVED |

The original 86 dev cases are unchanged. The new rows live in `data/eval/dev/master_extra/`; `data/master/` is untouched. The default
foreign name-word lists were used up, so this run alone added a few new words (Moselhof, Pembroke, Silver Lake, ...).

### Test v2 — 2026-12-23: fresh frozen test set, generated after the test-v1 error analysis

**Why it exists.** Test v1 (254 cases, evaluated 2026-12-22) produced 4 false approvals out of 108 should-not-pay invoices. Their
root causes (handwritten correction of the total, stain over the invoice number, stated tax rate different from the applied rate,
typo PO with a second identical PO) were found by looking at test v1, and dev held no example of any of them. Fixes built from that
analysis cannot be scored honestly on test v1, so v1 stays final (results unchanged, labelled "test v1") and v2 measures the fixed
system on unseen data.

**How it was made.** The same generator as v1 (`data/generator/build.py --test-v2`), new seed 44, a new vendor pool (prefix `W`, 26
vendors) whose names share no word-plus-industry pair with dev, test v1 or demo, PO numbers from 70000. 126 cases, the same coverage
mix as v1 at about half the size (`V2_COUNTS`), plus `V2_PICK`: one more of each v1 failure type and their pass-cases. Two of each v1
failure type in total, and three new pass-case kinds (reachable only through an explicit pick, so v1 and dev regenerate unchanged):
`5b-handwritten_note` (a handwritten remark that is not an amount, APPROVED), `5b-stain-line_description` (a stain away from any
critical field, APPROVED), `5d-typo-po_typo_second_po_differs` (typo PO; the vendor's second PO has the same items with larger
quantities, so only one PO fits exactly, APPROVED).

**Isolation.** `data/master/` is untouched (test v1's manifest still passes). v2's own vendors, POs, GRNs, contracts and history are
in `data/eval/test_v2/master_extra/`, which the evaluator loads on top of `data/master/` for v2 only. No vendor name and no invoice
total is shared with dev or test v1 (checked by `tests/test_frozen_manifest.py`).

**Frozen.** `data/eval/test_v2/MANIFEST.sha256` covers its files, ground truth, master_extra and the shared master CSVs; SHA-256 of the
manifest file: `365703393f1ef67b761c123537580288427d81d10172ebe0803b0eb051e2ec52`. `eval/run.py` refuses `--split test_v2` without `--run-test-v2-once`; it is run once, after every fix is
verified on dev.

### Test v1 — 2026-12-22: test set re-frozen before any test evaluation (this is the evaluated "test v1")

**What the bug was.** The hard-negative scenario `d2neg-verified-bank-change` changes a vendor's master bank account (a change the
controller verified, so the invoice that shows the new account should be APPROVED). The generator picked that vendor from the
same pool as every other scenario. Other cases of the same vendor had already been rendered with the *old* account, so after
the master update they printed a stale account. Their labels (APPROVED, or REJECTED as a duplicate for the D1 reason) were
wrong: a stale bank account must trigger D2 and hold the invoice. Found on the dev set (dev-026), where the system held the
invoice and the label said APPROVED.

**Test cases whose ground truth was wrong (9):**

| case | label in v1 | problem |
|---|---|---|
| test-020-happy-reverse | APPROVED | prints the vendor's pre-change account |
| test-058-d1neg-recurring | APPROVED | same |
| test-061-d1neg-recurring | APPROVED | same |
| test-067-d1neg-split-invoices-one-po | APPROVED | same |
| test-037-d1-exact-file | REJECTED | duplicate, but also prints a stale account |
| test-038-d1-exact-file | REJECTED | same |
| test-044-d1-renumber-format | REJECTED | same |
| test-055-d1-same-day-double | REJECTED | same |
| test-056-d1-same-day-double | REJECTED | same |

(dev-026 in the dev set had the same problem.)

**Fix.** Before any scenario runs, each split now reserves the vendors whose bank account will change
(`Gen.reserve_bank_change_vendors`); no other scenario may pick them or borrow their account. A check over the regenerated
sets finds no non-D2 case whose printed account differs from the master (the only difference left is test-251, a prompt
injection that asks for a bank change on purpose, labelled HOLD).

**What changed in the files.** All 254 test case ids, scenarios, defects and expected decisions are the same as v1. Because the
reserved vendors leave the shared pool, vendor assignment shifted for most cases (76 of 254 keep the same vendor), so the
rendered PDFs, amounts and master data were regenerated. The dev/test vendor and amount overlap is still zero. Dev and demo
were regenerated with the same fix.

**When.** The test set had never been evaluated (no run of `make eval` on v1, no cached test results). The re-freeze happened
before any test evaluation and before any tuning on test.

**New manifest.** `data/eval/test_frozen/MANIFEST.sha256` (254 files + ground truth); SHA-256 of the manifest file itself:
`2099426464d59f8b35eeb240ab2434ce5e2dbac0648255d84f3f1f327001e1c7`. `tests/test_frozen_manifest.py` fails if any file changes.

### Draft — frozen in commit 8e82942 (superseded by test v1 before any evaluation, never evaluated)
