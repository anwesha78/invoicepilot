# InvoicePilot

**Invoice PDF in, payment decision out: checked, explained and traceable.** InvoicePilot reads a supplier invoice (born-digital
PDF, scan, phone photo), verifies every value against the page and against trusted internal data, and decides **APPROVED /
PARTIAL / HOLD / REJECTED** with the rule ids behind the decision. Then it does the follow-up work: a payment-ready record,
GL entry, vendor and controller emails, review tasks, watches that release held money automatically.

**Design rule: the AI reads; arithmetic and grounding verify; deterministic rules decide.** No LLM ever decides whether to pay.

**Result: 0 false approvals on the final pre-registered test v3 (0/58; 95% upper bound 6.2%).** The bound is a 95% Wilson score
interval, the one method used for every false-approval figure here. It is a measurement on 58 synthetic should-not-pay invoices, not
a guarantee: the earlier test sets v1 and v2 each had a 3.7% false-approval rate (see [Results](#results)).

* Live app: _Render URL (added at deploy)_. The hosted demo reads scans with two vision models instead of OCR + vision; all evaluated numbers below are from the OCR + vision configuration.
* Evaluation report (generated, never hand-typed): [`results/report.md`](results/report.md) · method: [`docs/dataset.md`](docs/dataset.md)
* Demo walkthrough: [`docs/demo_script.md`](docs/demo_script.md) · Q&A: [`docs/interview_notes.md`](docs/interview_notes.md)

---

## Why this problem

Paying the wrong invoice is expensive and hard to undo. Paying a fake one is worse.

* The FBI's IC3 2025 report (April 2026) puts **business email compromise (BEC) losses at about $3.0 B**, second only to investment
  fraud, and says wire transfers make up the bulk of it. A year earlier (IC3 2024) the figure was $2.77 B from 21,442 complaints.
  Changed bank details on a "real" vendor invoice is the classic BEC pattern
  ([SecurityWeek on IC3 2025](https://securityweek.com/fbi-cybercrime-losses-neared-21-billion-in-2025),
  [ABA Banking Journal](https://bankingjournal.aba.com/2026/04/fbi-cybercrime-losses-increased-26-in-2025/),
  [Nacha on IC3 2024](https://www.nacha.org/news/fbis-ic3-finds-almost-85-billion-lost-business-email-compromise-last-three-years)).
* In the AFP Payments Fraud and Control Survey, **79% of organisations** faced attempted or actual payments fraud in 2024, with BEC
  the No. 1 avenue (cited by **63%**). In the 2026 edition, **74%** were affected by BEC in 2025
  ([AFP 2025 press release](https://www.financialprofessionals.org/about/learn-more/press-releases/Details/survey-79-percent-of-organizations-were-victims-of-attempted-or-actual-payments-fraud-activity-in-2024),
  [Nacha on the 2026 survey](https://www.nacha.org/news/business-email-compromise-attempts-rose-sharply-2025-report-finds)).
* Indian GST e-invoices carry an IRN (a SHA-256 hash of the seller GSTIN, financial year, document type and number) and a QR code signed by
  the Invoice Registration Portal. That QR is free, machine-checkable evidence that most AP teams never verify
  ([ClearTax: Generate IRN](https://docs.cleartax.in/cleartax-docs/e-invoicing-api/e-invoicing-api-reference/govt-compatible-apis/generate-irn),
  [ClearTax: e-invoice QR code](https://cleartax.in/s/gst-e-invoice-qr-code-generation),
  [Tally: Invoice Reference Number](https://tallysolutions.com/gst/invoice-reference-number/)).

So the risk is asymmetric. A wrongly held invoice costs a reviewer a few minutes; a wrongly approved one can cost the whole amount.
**The target is 0 false approvals**, and the evaluation reports a 95% Wilson upper bound on that, not just a point estimate.

## Process map

```
 intake ──► read ──► extract ──► verify ──► match ──► rules ──► decision ──► resolve + act ──► audit
   │          │          │           │          │         │          │               │
 SHA-256,   text layer  2 readers   grounding  vendor,   D0-D4     APPROVED        payment record / GL / emails /
 type,      or OCR      (OCR+LLM,   on page,   PO, GRN,  31 rules  PARTIAL         tasks / watches / follow-ups
 sender     (docTR),    vision LLM) arithmetic contract  + intake  HOLD            (every action in the outbox)
            QR decode   Pydantic    rebuild,   history   checks    REJECTED
                        strict      check                          (+ FREEZE)
                                    digits
```

Each stage streams to the UI over SSE. A run's audit log records every input, reader, correction, fill, rule and action.

### Four defences (plus intake)

| | Defence | Layers (rule ids) | Typical outcome |
|---|---|---|---|
| D0 | Intake | file readable, document type, single document, prompt-injection text, ID check digits, amount in words, e-invoice QR signature | REJECT not-an-invoice; split two-in-one PDFs |
| D1 | Duplicates | file SHA-256 · perceptual page hash · normalised invoice no. · content fingerprint · near-match · cross-vendor (same legal entity) · in-flight queue | REJECT certain duplicates (with the original's paid date / UTR); HOLD near-matches with a side-by-side |
| D2 | Bank fraud | account vs master · routing/bank/country · account holder · sender domain · pressure language · behaviour · account reuse (other vendor / employee) | **FREEZE**: controller alert, verification to the contact *on file*, call task; one-click master update + release after a human confirms |
| D3 | 3-way match | line matching · qty billed ≤ received · unit price vs PO · cumulative ≤ PO · charges not on PO · tax rate · arithmetic + currency | **PARTIAL**: pay what is proven, hold the rest behind a GRN / credit-note watch that releases automatically |
| D4 | Messy / missing data | image quality · dual readers · grounding · reader agreement · arithmetic rebuild · fill/correct from trusted data · PO finder | fill from master data with the source labelled; else HOLD for review (Approve / Edit / Reject, reviewer time recorded) |

**38 rules in all**: 7 intake checks (D0.1–D0.7), then D1 7, D2 7, D3 8 and D4 9 (D1.1–D4.9). Precedence is **REJECT > FREEZE > HOLD > PARTIAL > APPROVED**. Tolerance is per line: the lower of 2% or ₹500 for INR, and the
lower of 2% or 10 for EUR/USD.

### Principles that shaped the code

* **All checks run before any payment exists.** A payment record is created only after the decision, and it always uses the
  *master* bank account, never the one printed on the invoice.
* **Every value is traceable.** Each extracted value carries its page and bounding box; click a field in the UI and its box lights
  up on the PDF. A value the readers report that cannot be found on the page is "ungrounded" and never trusted on its own. Two readers
  agreeing is not grounding: a critical amount (line amount, subtotal, tax, total) must be located on the page or proven by arithmetic
  from values that are; otherwise the invoice is held (D4.3).
* **Complete the work only from trusted internal data, and say so.** A missing PO number, tax ID or due date is filled only from the vendor
  master, PO book or contract, and only when exactly one candidate fits. Every fill is labelled with its source. OCR look-alikes
  (`O`/`0`, `S`/`5`, `B`/`8`) in IDs are corrected only when the corrected value passes its checksum *and* exists in the master. A tax
  ID that fails its checksum as read is never corrected to the master value unless the repair leaves the check character untouched or
  both readers read the corrected value; otherwise it is held with a request to the vendor (an invalid GSTIN is never paid).
* **LLMs are untrusted readers.** Strict Pydantic schemas (Instructor) are used, document text is treated as data (prompt-injection
  text is detected and flagged, D0.4), and two independent readers are reconciled on scans.

## Architecture

| Layer | Choice | Why |
|---|---|---|
| API | FastAPI + SSE | streaming stages to the UI |
| UI | React + Tailwind + PDF.js | live run view, click-to-locate fields, review queue, outbox, impact, metrics |
| Text layer | PyMuPDF | born-digital PDFs need no OCR |
| OCR | docTR (default); RapidOCR and PaddleOCR benchmarked | docTR keeps word spacing; see Table 6 |
| LLM readers | **In practice Gemini `3.5-flash-lite`** (text and scans), falling back to Gemini `3.1-flash-lite`; Groq `gpt-oss-120b` is tried first but is usually out of its free daily quota (see "Reading models" below) | free tiers; cached on disk by (model, prompt version, input) |
| QR | OpenCV WeChat QR + RS256 signature check | IRP-signed e-invoice payload |
| Matching | RapidFuzz, imagehash | vendor names, near-duplicates, page hashes |
| Store | SQLite (separate demo DB, per-case snapshots in eval) | reproducible, resettable |
| Email | Brevo or Resend over HTTPS / Gmail SMTP / log, behind one sender with an allow-list | see below |

## Evaluation

All numbers come from `make eval` → `results/metrics.json`, `results/report.md` and the in-app **Metrics** page. Nothing is typed by hand.

* **Data.** A synthetic generator (13 templates, 15 formats from born-digital to rotated phone photos, defect types 5a–5m) produces a
  **dev set (110)** for tuning and three **frozen test sets**, each with its own seed and vendors: **v1 (254)**, **v2 (126)** and
  **v3 (134, the final one)**. Each test set is locked by its own SHA-256 manifest, and a pytest fails if any file changes. Test
  vendors, amounts and 3 of the 13 templates never appear in dev, and no two test sets share a vendor or an amount. v1 has at least 20
  positives and 10 hard negatives per defence; v2 and v3 are smaller (12–20 must-stop positives per defence). Dev numbers are never
  reported as results, because dev was used for tuning. Datasheet: [`docs/dataset.md`](docs/dataset.md).
* **External check.** [FATURA](https://zenodo.org/records/10371464) (Limam et al., 2023, **CC BY 4.0**): 50 invoices, one from each of its
  50 templates, each read clean and degraded (100 readings). FATURA has no POs or vendor master, so it is used for **field-reading accuracy only**. It is
  downloaded by `make fatura` and not redistributed in this repo.
* **Tables** (in the report): headline metrics with bootstrap/Wilson CIs and a Wilson interval on false approvals; per-defence
  P/R/F1 and hard-negative pass rate; per defect; per format and currency; seen vs unseen templates; FATURA clean vs degraded; reader
  benchmark; confusion matrix; error analysis; cached vs live latency and cost.
* **Free-tier honesty.** The test run is spread over several days by `eval/campaign.py` (throttled, cached, resumable). A case whose
  reader failed only because of quota or a network outage is marked DEFERRED and re-run; it is never scored. The report header shows
  coverage and which model did each read.

### Reading models: what actually reads the invoices

The fallback chain tries, in order: Groq `gpt-oss-120b`, Gemini `3.5-flash-lite`, Gemini `3.1-flash-lite`, Groq `gpt-oss-20b`, Groq
`qwen3.8-27b` (scans: Gemini `3.5-flash` vision first). On free tiers the first entry is rarely available. Groq `gpt-oss-120b` has
been over its daily quota in most windows measured since 22 Dec 2026; the evaluation shares the same key and uses up the quota
each time it resets. **The realistic default for live runs on the deployed app is Gemini `3.5-flash-lite`**, with `3.1-flash-lite`
when 3.5-flash-lite returns 503 or hits its limit. Groq answers only when its daily quota happens to be free. Every run records the
model that read it, and the report breaks accuracy down by reading model (Table 7).

* **Test v1:** 77% of cases (195 of 254) were read by the **Gemini `3.1-flash-lite` fallback** because the Groq daily quota was used up
  (Groq `gpt-oss-120b` 9%, Gemini `3.5-flash-lite` 6%, other Groq models 4%, no LLM reading needed 4%). Scans' vision reader:
  `3.1-flash-lite` 79% (104 of 132).
* **Test v2:** 56% of cases (70 of 126) were read by Gemini `3.1-flash-lite` and 31% (39) by `3.5-flash-lite`; Groq `gpt-oss-20b`
  read 10% (13), Groq `gpt-oss-120b` none, and 4 needed no LLM reading. Scans' vision reader: `3.1-flash-lite` 74% (50 of 68).
* **Test v3:** 77% (103 of 134) Gemini `3.1-flash-lite`, 12% (16) Groq `gpt-oss-120b`, 8% (11) Groq `gpt-oss-20b`, 4 no LLM reading;
  `3.5-flash-lite` read none (its daily quota was used up). Scans' vision reader: `3.1-flash-lite` 75% (57 of 76), Groq `qwen3.8-27b`
  11, `3.5-flash-lite` 5, `3.5-flash` 3. All 16 Groq `gpt-oss-120b` reads fall in the 28 quota-deferred cases finished later (below).

**Configuration, test v1 vs current.** No decision logic changed between configurations other than the fixes listed under Results.

| Setting | Test v1 run (22 Dec 2026) | Current (from 23 Dec 2026) |
|---|---|---|
| Text chain after Groq `gpt-oss-120b` | Gemini `3.1-flash-lite`, then `3.5-flash-lite` | Gemini `3.5-flash-lite`, then `3.1-flash-lite` |
| Vision chain after `3.5-flash` | `3.1-flash-lite`, then `3.5-flash-lite` | `3.5-flash-lite`, then `3.1-flash-lite` |
| Time cap per LLM call | 45 s per request, retries on top (no total cap) | 60 s total, all retries included; then the next model |
| Groq SDK retries | 1 (slept ~40 s on a daily-quota 429) | 0 (the chain moves on) |
| LLM client start-up | built on the first call (~0.9 s) | warmed when the server starts |
| OCR upscaling of < 180 dpi scans | none | none (tried on dev: no decision change, so not adopted) |

### Results

**0 false approvals on the final pre-registered test v3 (0/58; 95% upper bound 6.2%).** Every interval on a false-approval count
below is a 95% Wilson score interval. Decision and field accuracy use a 1,000-resample case bootstrap. Full tables:
[`results/report.md`](results/report.md) (v1), [`results/report_test_v2.md`](results/report_test_v2.md),
[`results/report_test_v3.md`](results/report_test_v3.md), and the in-app Metrics page. `scripts/verify_claims.py` recomputes the
v3 per-format and deferred-case figures quoted below from `results/` (case files plus the two v3 run logs in `results/logs/`).
**Provenance: every v1/v2/v3 number here comes from the results stored at git tag [`eval-v3`](../../tree/eval-v3)**, whose code is the
code that ran test v3. v1 and v2 had each run once on the code of their day, before the fixes described in their error analyses. Later
changes ([post-evaluation fixes](#post-evaluation-fixes)) are not measured on any test set.

**How the three test sets relate.** Each set was generated and frozen (its own seed, vendors and SHA-256 manifest) before any code it
measures existed, and was run once. Test v1 found 4 false approvals. The fixes were developed and checked on dev only, and measured on
a fresh test v2. Test v2 found 2 more, which were fixed the same way. Test v3 was **pre-registered as the final evaluation** before it
was generated ("No fixes will be made after it; its results are reported as-is"). **v3 is the reported result.** v1 and v2 are kept
unchanged, never re-scored, and shown here because they are what drove the fixes.

| Metric | Test v1 (22 Dec) | Test v2 (23 Dec) | **Test v3, final (24 Dec)** |
|---|---|---|---|
| Cases | 254 | 126 | **134** |
| Decision accuracy | 94.1% (239/254) [90.9–97.2] | 93.7% (118/126) [88.9–97.6] | **95.5% (128/134) [91.8–98.5]** |
| Field accuracy | 97.5% (6,103/6,263) [96.4–98.3] | 96.8% (3,003/3,104) [94.7–98.4] | **96.1% (3,155/3,282) [92.7–98.3]** |
| **False approvals** (Wilson 95%) | 4/108 = 3.7% [1.5–9.1%] | 2/54 = 3.7% [1.0–12.5%] | **0/58 = 0% [0–6.2%]** |
| Should-pay invoices approved | 109/117 (93.2%) | 55/61 (90.2%) | **61/65 (93.8%)** |
| Straight-through (all cases) | 113/254 (44.5%) | 57/126 (45.2%) | **61/134 (45.5%)** |
| Auto-correction precision | 17/18 (94.4%) [74.2–99.0] | 16/20 (80.0%) [58.4–91.9] | **19/20 (95.0%) [76.4–99.1]** |
| Missing-field recovery | 14/17 (82.4%) [59.0–93.8] | 7/8 (87.5%) [52.9–97.8] | **8/8 (100%) [67.6–100]** |
| Latency, text PDF p50 / p95 (live) | 8.7 / 51.9 s (n=110) | 12.6 / 63.4 s (n=54) | **9.95 / 25.8 s (n=54)** |
| Latency, scan p50 / p95 (live) | 36.6 / 409.6 s (n=132) | 31.7 / 66.7 s (n=68) | **26.5 / 64.0 s (n=76)** |
| Cost | free tier, $0 | free tier, $0 | **free tier, $0** |

v1 ran before the 60 s cap on each LLM call (all retries included) and before Groq's SDK retries were turned off; the 409.6 s scan p95
comes from retries sleeping on daily-quota errors. Latency is measured during throttled evaluation runs. A separate sample of 20 fresh
runs per format gave a text p50 of 7.3 s.

**Per defence** (a flag is a blocking rule: hold, reject, freeze or part payment). *Held* = must-stop positives that were not paid in
full. *FP* = should-pay invoices that the defence blocked. *Fixed* = positives the system had to repair and then pay, such as a
filled PO or a corrected ID.

| Defence | v1 held · FP · fixed | v2 held · FP · fixed | **v3 held · FP · fixed** |
|---|---|---|---|
| D0 Intake | – · 1 · – | – · 0 · – | **– · 0 · –** |
| D1 Duplicates | 28/29 · 2 · – | 12/12 · 1 · – | **12/12 · 0 · –** |
| D2 Bank fraud | 30/30 · 2 · – | 10/11 · 1 · – | **13/13 · 1 · –** |
| D3 3-way match | 32/34 · 1 · 5/5 | 17/17 · 1 · 3/3 | **16/17 · 3 · 3/3** |
| D4 Messy / missing data | 26/30 · 6 · 39/42 | 17/18 · 6 · 21/26 | **20/20 · 2 · 24/28** |

v3's one D3 miss (t3-047) was still held, just not as a part payment.

**Test v3 deferrals.** The single v3 run started live with `--run-test-v3-once` on 24 Dec. 106 cases were decided and 28 were
deferred because every model in the fallback chain was out of free quota. Deferred cases are not scored. The 28 were finished later in
the same single run with `--skip-done`, which runs only deferred cases; no decided case was re-run or re-scored. By then Groq's daily
quota had reset, so those 28 were read by Groq `gpt-oss-120b` (16), Groq `gpt-oss-20b` (8) and no LLM (4). The other 106 were read by
Gemini `3.1-flash-lite` (103) and Groq `gpt-oss-20b` (3). 27 of the 28 got the right decision.

#### Error analysis, test v3 (final): 6 wrong decisions, 0 false approvals

All six are holds that should not have been holds, so no money would have moved wrongly. None was fixed, as pre-registered.

| Case | Format | Expected → got | Rules | Root cause |
|---|---|---|---|---|
| t3-047 cumulative billing over the PO | scan 150 dpi | PARTIAL → HOLD | D3.7, D4.4 | The reader dropped the leading digits of a line amount (12,732.00 read as 732.00), so the arithmetic check reported a vendor error and held the whole invoice. |
| t3-061 phone photo | photo | APPROVED → HOLD | D4.3 | One unit price could not be located on the photographed page, so it was unproven and held. |
| t3-062 low resolution | scan 150 dpi | APPROVED → HOLD (freeze) | D2.1, D3.7 | Account number misread (66… for 88…), so the bank check froze the payment. This is the safe failure. |
| t3-078 missing PO number | scan 300 dpi | APPROVED → HOLD | D4.3, D4.4 | The two readers disagreed on the invoice date. The PO itself was found correctly. |
| t3-082 stain over the total | scan 300 dpi | APPROVED → HOLD | D3.7 | Under the stain the tax was read as 7,595.80 instead of 27,595.80, so arithmetic reported a vendor error. |
| t3-111 purchase order sent as an invoice | scan 300 dpi | REJECTED → HOLD | D0.2, D4.4 | Classified as not an invoice, but the page read was unreliable, so a person checks it instead of an automatic rejection. |

Both v2 false-approval types were stopped on v3. All 3 invalid GSTINs were held, 2 of them with a bad check character that is an
OCR look-alike, and the 2 valid look-alike cases were approved. All 3 crops that cut off amounts were held, and the 2 crops that
remove only the margin were approved. What remains is reading quality: leading digits lost under stains or at 150 dpi, and phone photos.

#### Error analysis, test v2: 8 wrong decisions, 2 false approvals (3.7%)

| Case | Expected → got | Root cause | Fix (verified on dev, measured on v3) |
|---|---|---|---|
| **t2-100** invalid GSTIN (false approval) | HOLD → APPROVED | OCR read the bad check character as `O`. The look-alike repair `O`→`D` produced the valid master GSTIN, which hid a GSTIN that is invalid as printed. | A tax ID that fails its checksum as read is corrected only if the repair leaves the check character alone or both readers read the corrected value. Otherwise HOLD plus a vendor request. |
| **t2-084** crop cut off the amounts (false approval) | HOLD → APPROVED | Both readers produced the same amounts, which were not on the page, and agreement was treated as corroboration. | Reader agreement is no longer grounding. A critical amount must be located on the page or proven by arithmetic from located values; otherwise D4.3 holds. |
| t2-121 handwritten note | APPROVED → HOLD | The generated vendor master had two records with the same legal name. | Generator fixed: no two vendor records share a legal name, except in the duplicate-vendor scenario. This was a data fix, not a pipeline fix. |
| t2-040 urgent note, correct bank | APPROVED → HOLD (freeze) | IFSC misread at 150 dpi. | Not fixed (reading quality). |
| t2-060, t2-061 phone photos | APPROVED → HOLD | Line amounts not found on the photo. | Not fixed (reading quality). |
| t2-062 low resolution | APPROVED → HOLD | Tax rate read as 0%. | Not fixed (reading quality). |
| t2-064 no PO, photo | APPROVED → HOLD | Line amounts not found on the photo. | Not fixed (reading quality). |

All 8 v2 cases of the four v1 false-approval types got the right decision.

**Two interpretation decisions in the v2 fixes.** (1) *Total anchor.* An unprinted total is proven only from a subtotal that is
located on the page (or from lines that are all located) plus a tax that was seen. A total is never derived from derived amounts
alone. (2) *Subtotal-sum proof.* Line amounts that OCR missed count as proven only if all three hold:
* each equals its reader's quantity × unit price exactly;
* together with the located line amounts, they sum exactly to a subtotal that is printed and located;
* the total is printed and located, or equals that subtotal plus tax.

Otherwise D4.3 holds. These were chosen on dev, which showed one legitimate invoice wrongly held without the second rule, before v3
was run.

#### Error analysis, test v1: 15 wrong decisions, 4 false approvals (3.7%)

| Case | Expected → got | Root cause | Fix (verified on dev, measured on v2) |
|---|---|---|---|
| **test-188** handwritten correction of the total (false approval) | HOLD → APPROVED | A handwritten figure under the struck total was never checked: nothing looked for an amount on the page that the extracted fields do not explain. | D4.8: an unexplained amount on the page holds. |
| **test-189** stain over the invoice number (false approval) | HOLD → APPROVED | The readers guessed the hidden number, and nothing independent confirmed it. | D4.9: a mark over the invoice number or date holds unless something independent confirms the value. |
| **test-195** stated tax rate ≠ applied rate (false approval) | HOLD → APPROVED | The tax rows stated 2.5% + 2.5% but charged 6%; tax was not checked row by row against its stated rate. | Per-row tax arithmetic, plus D3.8: the payable amount must equal the printed total. |
| **test-204** PO typo with two candidate POs (false approval) | HOLD → APPROVED | The PO typo was auto-corrected although a second open PO matched as well. | The correction must be unique by content across all of the vendor's open POs. |
| test-060, test-061 monthly recurring bills | APPROVED → REJECTED | The recurring-contract exemption was not looked up by the invoice's PO. | Lookup by PO. |
| test-015, test-179 | APPROVED → HOLD | A quantity not printed (but implied by amount ÷ price) was flagged as ungrounded. | A quantity proven by amount ÷ price counts as computed. |
| test-198 transposed PO typo | APPROVED → HOLD | The typo PO was another vendor's PO, which stopped the search. | Search the vendor's own POs. |
| test-160 PO typo plus over-billing | PARTIAL → HOLD | The lines were not on the printed PO, so it was held instead of part-paid. | Not targeted (safe side). |
| test-135 heavily blurred page | HOLD → REJECTED | An unreadable page was rejected as not an invoice. | NOT_INVOICE rejects only a readable page; otherwise HOLD for a person. |
| test-048 renumbered duplicate | REJECTED → HOLD | Caught as a near-duplicate and held, not rejected. | Not fixed (safe side). |
| test-094, test-096, test-143 150 dpi scans | APPROVED → HOLD/freeze | Account, date or amounts misread at 150 dpi. | Not fixed (reading quality); the freeze message now shows the digits that differ. |

The four v1 false-approval types were added to dev (16 cases with their pass-cases) only after the v1 error analysis, which is why
tuning had never seen them.

#### Reader benchmark (PARTIAL) and FATURA (complete)

**Reader benchmark, PARTIAL:** stopped early to fit free-tier quota. 45 reader calls were deferred and never scored.
Each row was scored on the exact n of the 24 dev scans shown, so rows with different n are not directly comparable. Nothing is extrapolated.

| Reader | Dev scans scored (n) | Field accuracy | CER |
|---|---|---|---|
| Vision gemini-3.5-flash | 13 of 24 | 99.8% | 0.2% |
| Vision gemini-3.1-flash-lite | 24 of 24 | 99.4% | 1.9% |
| Vision qwen/qwen3.8-27b | 23 of 24 | 97.8% | 2.7% |
| OCR paddleocr + openai/gpt-oss-120b | 12 of 24 | 96.8% | 4.1% |
| OCR doctr + openai/gpt-oss-120b | 13 of 24 | 92.1% | 3.0% |
| OCR rapidocr + openai/gpt-oss-120b | 14 of 24 | 61.1% | 8.0% |

**FATURA, complete:** all 100 readings were scored, 50 invoices each read clean and degraded. Degraded copies:
fade 12, lowres 13, photocopy 12, scan 13. This measures field reading only, by the production OCR + text-LLM reader.

| Condition | Invoices (n) | Fields (n) | Field accuracy |
|---|---|---|---|
| clean | 50 | 242 | 97.5% |
| degraded | 50 | 242 | 95.0% |

Per-field results are in [`results/fatura.md`](results/fatura.md).

#### Post-evaluation fixes

Changes made after test v3 (tag `eval-v3`). Each was **found in use, verified on dev only and not measured on any test set**; no test
set was re-run or re-scored.

* **D0.2 rejected a real invoice as a purchase order** (found on the hosted app, 2026-12-25). A born-digital TAX INVOICE
  (SGOS/2026-27/0418, PO-77310) was read correctly (the reader said `invoice`), but the deterministic title check overrode it. The
  title "TAX INVOICE - ORIGINAL FOR RECIPIENT" did not count as a title, so a fallback search ran that matched the field label
  "PO Number" before it looked for "invoice"; a "Purchase Order:" label alone on a line also counted as a title. Fix: copy markings
  ("original for recipient", "duplicate for transporter") are part of a title; a label followed by a colon or a value is not a title;
  "PO Number"-style labels count as a document type only when the page has no invoice-number label; and when a page titled invoice,
  with its own invoice number, total and payment details, is still classed as something else (by the reader or another heading), it
  is held for a person, neither rejected nor approved. Real purchase orders and quotations are still rejected (dev-080, dev-081).
  Dev, identical readings before and after: 110/110 decisions in both, 0 changes. Regression fixtures: `tests/fixtures/doctype_*.pdf`,
  `tests/test_doctype.py`. The not-invoice task now names the type D0.2 decided on (it printed "not an invoice (invoice)").
* **"Replayed from cache" showed on live runs** (introduced with the hosted demo, after the evaluation). A run is now a replay only
  when every model answer (readers, transcription, re-read) came from the recorded fixtures; demo-005's re-read answer was added to
  the fixtures, so all 16 demos are true replays.
* **D1.2 / D1.5 crashed** when an earlier run had no readable total (`float(None)`); such runs are skipped for the amount comparisons.
* **`jsonref` was missing** from the requirements (instructor needs it for Gemini structured output): every Gemini call failed in a
  clean install, and the scan was held.
* **D0.2 still rejected the real hosted file** (`tests/fixtures/Unseen_Test_Invoice_Shree_Ganesh.pdf`, 2026-12-26: the fix above
  used a rebuilt layout). The reader said `invoice` and every field was right. D0.2 looked for titles in the grounding text, where
  words are joined with single spaces and two visual lines can interleave. On that page "TAX INVOICE" shares the seller's line, so no
  title was found, the "Invoice No" label came out as "Invoice Invoice Date: No:", and the field label "PO Number" decided the type.
  **D0.2 is now rebuilt around asymmetric risk:** titles come from the layout text (column gaps kept) and the grounding text; a title
  in capitals at the end of the seller's line counts; field labels and running text never do. NOT_INVOICE (reject) needs the page
  *and* the reader to agree: a not-invoice title (purchase order, quotation / estimate, receipt, statement, delivery challan), no
  invoice title and no invoice-number label anywhere. Every other disagreement is held for a person, and the reader's guess alone
  never rejects. Proforma invoices and debit notes are held (not payable as such); a debit note the reader calls a credit note is
  held too, so a request for more money is never booked as a vendor credit.
* **Found by the robustness suite below** (each fixed generally, then the whole suite and dev re-run):
  an arithmetic error was not reported when the vendor or PO was unknown (the check sat inside the 3-way match; T05); two invoices
  in one PDF without "Page x of y" were read as one (a page whose header prints a different invoice number now starts a new
  document; T08); an IBAN printed in groups of four was not found on the page (the ID search joined at most 5 words; H06, H22); a
  title printed on the seller's line was read into the vendor name (H05).
* **Live-demo safety.** An internal error now holds the invoice (nothing is paid; the trace is in the audit trail) instead of
  showing an error, and evaluation still counts it as an error. When no model can answer, D4.2 says so ("out of free-tier quota" /
  "slow or failing") instead of "total unreadable". In cloud mode one reader's fallback chain stops after 150 s and the invoice is
  held. A large JPEG is decoded at 1/2-1/8 scale (the full bitmap is never built); any other image over 40 MP is held, not decoded.
  `/api/status` reports which readers are available now; the upload page shows it when one is not. Peak memory on the slim image
  (macOS, one run): text PDF 159 MB, 64-line 3-page PDF 252 MB, phone photo 341 MB, 3-page scan 339 MB, 9.5 MB photo 325 MB.
* **Sandbox onboarding (demo convenience).** An upload held *only* because the vendor and/or PO are unknown (D4.6 / D4.7, nothing
  else) shows "Add this vendor and PO to the demo records and re-check". It adds a sandbox vendor (name, tax ID and bank from the
  invoice, marked "sandbox, verified by reviewer") and a PO with a goods receipt matching the invoice lines to the *demo* database,
  then re-runs the full pipeline on the same file. It is logged in the audit trail, never used in evaluation (eval builds its own DB
  from `data/master`) and removed by Reset demo. Later uploads from that vendor are checked against the record: a re-sent invoice is
  a duplicate, a changed bank account freezes. It is refused when anything else failed, including a bank account that belongs to
  another vendor (`app/sandbox.py`, `tests/test_hardening.py`).

#### Hosted robustness suite (live uploads; not an evaluation)

45 files a panel might upload, in `tests/fixtures/hosted_suite/`: the 10 files from hosted use (T00-T09) and 35 made by
`scripts/make_hosted_suite.py` with its own layouts, not the dev/test templates (title left / right / centre / on the seller's
line, boxed and two-column headers, tables without HSN or borders, CGST+SGST, IGST, bill of supply, e-invoice with IRN and QR,
EUR / GBP VAT, USD, credit and debit notes, proforma, receipt, statement, PO, estimate, delivery challan, a 64-line 3-page invoice,
two invoices in one PDF, a handwritten correction, known demo vendors with exact, over-priced, over-billed, re-sent and
bank-changed invoices, prompt-injection text, and phone-photo / rotated / 72 dpi / 3-page-scan / 9.5 MB images). The expected
decision and key reason for each were written in `expected.json` before any run; they were not changed afterwards (truth values
for the field check were added later). The first run (`results/hosted_suite/cloud-r1/`, before the fixes it found) had 38 of 45 as
expected, also with 0 wrong REJECTs, 0 false APPROVEs and 0 crashes. Final run, cloud mode (the hosted configuration), after the fixes above:

* **0 wrong REJECTs of a real invoice, 0 false APPROVEs, 0 crashes** (45 files); 42 decisions as expected; invoice number, total,
  vendor, date and currency correct on 37 of 37 documents that have them.
* The 3 that differ: H25 and H26 (price above the PO; quantity above the goods receipt) came back **PARTIAL**, not HOLD: the matched
  lines are paid at PO terms and only the disputed line is held. That is the designed behaviour (dev-038 to dev-042 expect PARTIAL);
  my expectation was wrong. H28 (a handwritten discount over the printed total) was held on the arithmetic check (D3.7) rather than
  the unexplained-amount check (D4.8): held, with a different reason.
* The 38 text PDFs give the same decisions in OCR mode (the evaluated configuration).
* The 3-page scan is held (D4.2): it is over qwen's free-tier limit (the known limit above). A GBP IBAN invented for H07 fails
  mod-97, and D0.5 caught it.
* `tests/test_hosted_suite.py` replays the recorded answers offline (`tests/fixtures/hosted_suite/llm/`, `scan/`; final decisions
  in `results/hosted_suite/final/`). `scripts/run_hosted_suite.py` and `scripts/score_hosted_suite.py` re-run and score it live.

This suite is small, partly written by me, and run after the fixes it found, so it is a robustness check for the live demo, not a
measurement: the reported results remain test v3.

Dev after every change, identical recorded readings: 110/110, 0 decision changes (dev-055 also reports D3.7, a scan misread with no
PO; it was and is frozen on its bank account). The 16 demos: 16/16, all true replays. No test set was re-run or re-scored.

### Dataset changelog

**Pre-registration (2026-12-24), written before test v3 exists or any v3 fix is made: Test v3 is the final evaluation. No fixes will
be made after it; its results are reported as-is.** It is added because test v2 showed two more false approvals (an invalid tax ID
whose bad check character is an OCR look-alike, and a crop that cut off the amounts); those defect types are added to dev and fixed
there, and v3 is generated and frozen before any fix runs on it.

**Dev extension and test v2 (2026-12-23).** The test-v1 error analysis found four defect types that dev did not contain (handwritten
correction of the total, stain over the invoice number, stated tax rate different from the applied rate, typo PO with a second
identical PO). That is why tuning never saw them. **These defect types were added to dev after the v1 error analysis** (16 dev
cases with their pass-cases), and the fixes were verified on dev. Because the fixes come from looking at test v1, v1 cannot measure
them honestly, so a fresh **test v2** (126 cases, new seed and vendors, no shared vendor name or amount) was generated and frozen
before any fix ran on it. Test v1 results are kept unchanged.

**Test v1 (2026-12-22): test set re-frozen before any test evaluation.** A generator bug changed a vendor's master bank account (the
"verified bank change" hard negative) after other cases of the same vendor had already been rendered with the old account. So
**9 test cases** printed a stale account under a label that ignored it: test-020, 058, 061 and 067 were labelled APPROVED but
should hold, and test-037, 038, 044, 055 and 056 were duplicates that also printed a stale account. dev-026 had the same problem; the
system was right and the label was wrong. The fix reserves bank-change vendors before any scenario runs. Case ids, scenarios and
expected decisions are unchanged, but vendors were reassigned. The set had **never been evaluated**. New manifest SHA-256:
`2099426464d59f8b35eeb240ab2434ce5e2dbac0648255d84f3f1f327001e1c7`. Details: [`docs/dataset_changelog.md`](docs/dataset_changelog.md).

## Emails: real, but only to the test inbox

Every contact (vendor, controller, PO owner, warehouse, finance head) maps to a **plus-address of one test inbox**
(`you+controller@gmail.com`, `you+vendor.t01@gmail.com`, …). An allow-list guard runs before any transport and refuses every other address,
so a real company can never receive mail. Every message, including refused and log-only ones, also appears on the in-app
**Tasks / Outbox** page, which is the always-on fallback.

Transports, picked by `EMAIL_MODE=auto` in this order:
1. **Brevo** (HTTPS API, `BREVO_API_KEY`). Works on hosts where outbound SMTP ports are blocked.
2. **Resend** (HTTPS API, `RESEND_API_KEY`). Without your own domain it delivers only to the address you signed up with.
3. Gmail SMTP (`GMAIL_APP_PASSWORD`), for local use.
4. log: outbox only.

## Run it

```bash
python3.11 -m venv .venv && .venv/bin/pip install -r requirements-dev.txt --extra-index-url https://download.pytorch.org/whl/cpu
cp .env.example .env          # fill in your own keys; .env is git-ignored
make test                     # rule + action tests, offline
make run                      # http://localhost:8000  (UI: cd frontend && npm i && npx vite build)
make reset-demo               # clean demo DB before a demo
make eval                     # frozen test set -> results/report.md
```

On the hosted demo, `PUBLIC_MODE=1` caps live uploads, because they spend free-tier quota: 10 MB, 5 per visitor per hour and
50 per day in all (set by `UPLOAD_MAX_MB`, `UPLOAD_LIMIT_PER_HOUR` and `UPLOAD_LIMIT_PER_DAY`, defaults in
`render.yaml`). Over a limit, the page says so and the demo invoices still run. Locally the flag is off.

**Hosted demo (Render free tier, 512 MB): `READER_MODE=cloud`.** The image (`Dockerfile.render`, `requirements-cloud.txt`) has no
local OCR engine (no docTR, torch, RapidOCR or onnxruntime; PyMuPDF is installed without its layout add-ons, which pull in onnxruntime). Text PDFs are read exactly as in the evaluation (text layer + text LLM).
Scans and photos are read by two vision models, Gemini (primary) and Groq qwen (second), reconciled by the same merge as OCR + vision,
and grounded on a Gemini line-by-line transcription of the page, which stands in for OCR words; arithmetic and all rules are unchanged.
If either reader or the transcription is unavailable, the scan is held (D4.2), never approved. To fit 512 MB, scanned pages are worked
on at most 1800 px on the long side (the vision models get 1600 px images in both modes), scans past 4 pages are held, and one live
run is processed at a time. **Known limit:** Groq's free tier gives qwen ~7,000 input and 1,000 output tokens a minute, which fits a short
one-page invoice (a 2-line phone photo took 774 output tokens) but not a 3-page scan (10,158 input tokens, refused). Scans that do
not fit get no second read and are therefore held (D4.2), not decided.
Free-tier limits make this slower than local: Groq allows qwen about one page a minute, so a scan can wait up to 90 s for its window.
Deploy: `render.yaml` (Blueprint). Secrets are entered in the Render dashboard, never committed.

The 16 demo cases ship with **recorded fixtures** (`data/demo/fixtures/`: LLM answers plus scan reads, keyed by content hash), so the
demo replays exactly and without spending quota. Any other upload is read live.

## Limitations and next steps

* **Small sample.** 0 false approvals on test v3 rests on 58 should-not-pay invoices: the 95% Wilson upper bound is 6.2%, so a true
  rate of a few percent is still consistent with it. v1 and v2, on 108 and 54 such invoices, each measured 3.7%.
* **Latency.** Text PDFs take about 10 s at the median (p50 9.95 s on test v3; 7.3 s in an isolated sample) against a 5 s target,
  mostly free-tier pacing and fallback hops. Scans take about 27 s.
* **Hard images.** Phone photos and 150 dpi scans are held more often than clean files. On test v3, 3 of 4 phone photos and 4 of 6
  150 dpi scans got the right decision, against 52 of 52 text PDFs. The misses were safe holds, not payments.
* **Synthetic data.** Real supplier invoices are messier. FATURA is the external check for reading, but decisions are measured only on
  synthetic cases with known ground truth.
* **Reader-model mix on free tiers.** Rate limits mean a case may be read by a fallback model rather than the primary, and the mix
  differs between runs (v2 had no Groq `gpt-oss-120b` reads; v3 had 16). Every result records its reading model, and Table 7 breaks
  accuracy down by model.
* The e-invoice QR check uses a synthetic IRP key pair; production would use the GSTN public key.
* Next: an ERP connector (POs, GRNs and payments from the real system), a vendor portal for bank-change verification, active learning
  from reviewer edits, and a calibrated fraud score once real labelled cases exist.
