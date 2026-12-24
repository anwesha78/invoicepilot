# Demo script

The demo uses its own database (`data/runtime/demo.db`), separate from evaluation. The 16 demo PDFs in `data/demo/files/` are generated
by the same generator as the eval sets, but they are separate cases: none of them is in dev or test.

**Before every demo:** click **Reset demo** (or run `make reset-demo`). This restores a clean snapshot of the master data and clears all runs,
payments, watches, the outbox and the simulated clock, so the results below are deterministic. Each demo button also supersedes any earlier
run of the same demo file, which means pressing "Happy path" twice never turns the second run into a duplicate. Uploading the same file by
hand twice *is* a duplicate, as it should be.

Emails go only to plus-addresses of the test inbox (`<inbox>+controller@…`, `<inbox>+vendor.t01@…`). Every other address is refused by
the allow-list guard. All emails also appear on the **Tasks / Outbox** page.

| # | Button / file | Input | Expected decision | What to point at |
|---|---|---|---|---|
| 1 | Happy path: `demo-001-happy-plain` | born-digital PDF, INR | **APPROVED** (straight-through) | No rule blocks it (38 rules: 7 intake checks + 31 across D1–D4). Payment-ready record: master account, pay date from terms, early-payment discount if any. GL entry, PO balance, export CSV/JSON. The AP digest picks it up. |
| 2 | Happy path, scan: `demo-002-happy-multipage50` | 300 dpi scan, 3 pages, 50+ lines | **APPROVED** | Two readers (OCR + vision) agree. Click any field to jump to its box on the page. |
| 3 | Duplicate re-scan: `demo-003-d1-rescan` | scan of an already-paid e-invoice | **REJECTED** (D1.2, D1.3) | Duplicate score with the original's paid date and UTR. Vendor gets an "already paid" reply; AP gets a side-by-side. |
| 4 | Duplicate renumbered: `demo-004-d1-renumber-new` | same goods/PO/total, new number | **REJECTED** (D1.4) | The content fingerprint catches it even though the invoice number differs. |
| 5 | Near duplicate: `demo-005-d1-near-date-shift` | USD scan, amount within 1%, date shifted | **HOLD** (D1.5) | Medium score, so it goes to human review with a side-by-side diff, not an automatic reject. |
| 6 | Monthly repeat: `demo-006-d1neg-recurring` | next month's invoice on a contract | **APPROVED** | A legitimate recurring invoice is not flagged: contract on file, new billing period, next number in sequence. |
| 7 | Look-alike domain: `demo-007-d2-lookalike-domain` | sender domain one character off | **HOLD** (D2.4) | Domain skeleton / edit-distance evidence. |
| 8 | Bank change + pressure: `demo-008-d2-pressure-plus-change` | new account, "pay TODAY" | **HOLD - FROZEN** (D2.1, D2.5) | Urgent alert to the controller (with an ack link), a verification request to the vendor contact **on file** (never the invoice email), a notice to the PO owner, and a call task with the registered phone number and a script. Then: **Confirm & release** updates the master in one click and releases the payment. Advance the clock by 24 h without acking and the alert escalates to the finance head. |
| 9 | Account reused: `demo-009-d2-account-reused` | account of another vendor / employee | **HOLD - FROZEN** (D2.7) | Cross-record account match. |
| 10 | Over-billed qty: `demo-010-d3-qty-over-received` | phone JPG, billed > received | **PARTIAL** (D3.2) | Pays the received quantity and holds the rest with a GRN watch. The warehouse gets a check request. Post a GRN on the Tasks page and the held amount auto-releases. |
| 11 | Price raised: `demo-011-d3-unit-price-raised` | unit price above PO beyond tolerance | **PARTIAL** (D3.3) | Pays at the PO price (tolerance is the lower of 2% or ₹500 per line). Credit-note request to the vendor, "PO x% consumed" note to the PO owner. |
| 12 | Unagreed fee: `demo-012-d3-unagreed-fee` | extra charge not on the PO | **PARTIAL** (D3.5) | Fee held behind a credit-note watch. |
| 13 | Rotated scan: `demo-013-d4-rotated` | e-invoice rotated 90° | **APPROVED** (D4.1 acted) | Quality fix (rotation) logged. The e-invoice QR signature is verified. |
| 14 | No PO printed: `demo-014-d4-no-po-unique` | phone photo, no PO number | **APPROVED** ("PO inferred") | The PO finder found exactly one PO that fits every line; the source is labelled. |
| 15 | No PO, ambiguous: `demo-015-d4-no-po-two-candidates` | two POs fit | **HOLD** (D4.7) | Review screen lists the candidates with Approve / Edit / Reject; reviewer time is recorded. |
| 16 | Total unreadable: `demo-016-d4-unreadable-total-rebuilt` | stain over the total | **APPROVED** (D4.5 acted) | Total rebuilt from lines + tax, labelled "computed". |

## Follow-ups (simulated clock)

On the Tasks page, **Advance clock +24 h** and **+3 days** run the follow-up job:
- An unacknowledged fraud alert is escalated to the finance head after 24 h.
- An unanswered vendor request (missing data, credit note) gets a reminder after 3 days.
- The AP daily digest lists everything that became payment-ready.
