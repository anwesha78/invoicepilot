# InvoicePilot

**Invoice PDF in, payment decision out: checked, explained and traceable.** InvoicePilot reads a supplier invoice (born-digital
PDF, scan, phone photo), verifies every value against the page and against trusted internal data, and decides **APPROVED /
PARTIAL / HOLD / REJECTED** with the rule ids behind the decision. Then it does the follow-up work: a payment-ready record,
GL entry, vendor and controller emails, review tasks, watches that release held money automatically.

**Design rule: the AI reads; arithmetic and grounding verify; deterministic rules decide.** No LLM ever decides whether to pay.

* Live app: _Hugging Face Space URL (added at deploy)_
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
**The target is 0 false approvals**, and the evaluation reports an upper confidence bound on that, not just a point estimate.

## Process map

```
 intake ──► read ──► extract ──► verify ──► match ──► rules ──► decision ──► resolve + act ──► audit
   │          │          │           │          │         │          │               │
 SHA-256,   text layer  2 readers   grounding  vendor,   D0-D4     APPROVED        payment record / GL / emails /
 type,      or OCR      (OCR+LLM,   on page,   PO, GRN,  28 rules  PARTIAL         tasks / watches / follow-ups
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

Precedence is **REJECT > FREEZE > HOLD > PARTIAL > APPROVED**. Tolerance is per line: the lower of 2% or ₹500 for INR, and the
lower of 2% or 10 for EUR/USD.

### Principles that shaped the code

* **All checks run before any payment exists.** A payment record is created only after the decision, and it always uses the
  *master* bank account, never the one printed on the invoice.
* **Every value is traceable.** Each extracted value carries its page and bounding box; click a field in the UI and its box lights
  up on the PDF. A value the readers report that cannot be found on the page is "ungrounded" and never trusted on its own.
* **Complete the work only from trusted internal data, and say so.** A missing PO number, tax ID or due date is filled only from the vendor
  master, PO book or contract, and only when exactly one candidate fits. Every fill is labelled with its source. OCR look-alikes
  (`O`/`0`, `S`/`5`, `B`/`8`) in IDs are corrected only when the corrected value passes its checksum *and* exists in the master.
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

* **Data.** A synthetic generator (fixed seed, 13 templates, 15 formats from born-digital to rotated phone photos, defect types 5a–5m)
  produces a **dev set (86)** for tuning and a **frozen test set (254)**. The test set is locked by a SHA-256 manifest, and a pytest
  fails if any file changes. Test vendors, amounts and 3 of the 13 templates never appear in dev. Each defence has at least 20 positives
  and 10 hard negatives. Datasheet: [`docs/dataset.md`](docs/dataset.md).
* **External check.** [FATURA](https://zenodo.org/records/10371464) (Limam et al., 2023, **CC BY 4.0**): a stratified 200 invoices across its
  50 templates, clean and degraded. FATURA has no POs or vendor master, so it is used for **field-reading accuracy only**. It is
  downloaded by `make fatura` and not redistributed in this repo.
* **Tables** (in the report): headline metrics with bootstrap/Wilson CIs and a rule-of-three bound on false approvals; per-defence
  P/R/F1 and hard-negative pass rate; per defect; per format and currency; seen vs unseen templates; FATURA clean vs degraded; reader
  benchmark; confusion matrix; error analysis; cached vs live latency and cost.
* **Free-tier honesty.** The test run is spread over several days by `eval/campaign.py` (throttled, cached, resumable). A case whose
  reader failed only because of quota or a network outage is marked DEFERRED and re-run; it is never scored. The report header shows
  coverage and which model did each read.

### Reading models: what actually reads the invoices

The fallback chain tries, in order: Groq `gpt-oss-120b`, Gemini `3.5-flash-lite`, Gemini `3.1-flash-lite`, Groq `gpt-oss-20b`, Groq
`qwen3.8-27b` (scans: Gemini `3.5-flash` vision first). On free tiers the first entry is rarely available. Groq `gpt-oss-120b` has
been over its daily quota in every window measured since 22 Dec 2026; the evaluation shares the same key and uses up the quota
each time it resets. **The realistic default for live runs on the deployed app is Gemini `3.5-flash-lite`**, with `3.1-flash-lite`
when 3.5-flash-lite returns 503 or hits its limit. Groq answers only when its daily quota happens to be free. Every run records the
model that read it, and the report breaks accuracy down by reading model (Table 7).

* **Test v1:** 77% of cases (195 of 254) were read by the **Gemini `3.1-flash-lite` fallback** because the Groq daily quota was used up
  (Groq `gpt-oss-120b` 9%, Gemini `3.5-flash-lite` 6%, other Groq models 4%, no LLM reading needed 4%). Scans' vision reader:
  `3.1-flash-lite` 79% (104 of 132).
* **Test v2:** _filled in after its single run._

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

_Filled from `results/report.md` when the frozen-test campaign completes._ Tuning was done on dev only. The test set was run once with
the final code, and errors found on test are written up in the error analysis rather than fixed.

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
1. **Brevo** (HTTPS API, `BREVO_API_KEY`). Works on Hugging Face Spaces, where SMTP ports are blocked.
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

The 16 demo cases ship with **recorded fixtures** (`data/demo/fixtures/`: LLM answers plus scan reads, keyed by content hash), so the
demo replays exactly and without spending quota. Any other upload is read live.

## Limitations and next steps

* The data is synthetic. Real supplier invoices are messier; FATURA is the external check for reading, but decisions are only
  measured on synthetic cases with known ground truth.
* Free-tier LLMs mean rate limits and fallbacks: a case may be read by a different model than the primary. The report shows the mix.
* The e-invoice QR check uses a synthetic IRP key pair; production would use the GSTN public key.
* Next: an ERP connector (POs, GRNs and payments from the real system), a vendor portal for bank-change verification, active learning
  from reviewer edits, and a calibrated fraud score once real labelled cases exist.
