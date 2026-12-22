## Dataset changelog

### v2 — 2026-12-22: test set re-frozen (before any test evaluation)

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

### v1 — frozen in commit 8e82942 (superseded, never evaluated)
