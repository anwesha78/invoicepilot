# Interview notes: 22 questions I expect, with my answers

**1. In one sentence, what does InvoicePilot do?**
It turns an invoice file (PDF, scan or phone photo) into one of four decisions: APPROVED, PARTIAL, HOLD (human review or fraud freeze) or REJECTED. Every decision gives a reason that cites rule IDs: 38 rules in all, 7 intake checks (D0) and then 7, 7, 8 and 9 across the four defences D1–D4. For approved and partial invoices it also does the follow-on work: the payment-ready record, GL entry, PO update, watches, emails and tasks.

**2. Where is the AI, and why doesn't it decide?**
The LLMs only *read*: they turn text or pixels into a strict Pydantic object with per-field confidence. Arithmetic, grounding (is the value actually printed on the page?), agreement between two readers, and master-data checks then *verify* the reading. Deterministic rules *decide*. That keeps the decision auditable and reproducible, and stops a prompt injection printed on the invoice from changing the outcome (rule D0.4 flags the injection; the decision is unchanged).

**3. Why "asymmetric risk"?**
Paying a fraudster or paying twice costs the whole amount. Sending an invoice to review costs a few minutes. So uncertainty can only move an invoice *away* from APPROVED. If readers disagree, a value is ungrounded, the PO is ambiguous or the bank details differ, the invoice goes to HOLD. The headline target is zero false approvals. On the final, pre-registered test v3 I measured 0 of 58, and I always quote the 95% Wilson upper bound with it (6.2%), because zero observed doesn't prove zero. The earlier test sets v1 and v2 each had 3.7%.

**4. How do you catch duplicates that aren't byte-identical?**
Seven layers, combined as score = 1 - Π(1 - wᵢ):
- file SHA-256
- perceptual page hash, but only with the exact same amount (a re-scan)
- normalised invoice number, so `INV/2026/42` equals `INV-2026-0042`
- a content fingerprint (vendor entity + PO + lines + total), which catches renumbered resubmissions
- a near-match (same PO, amount within 1%, within 30 days)
- cross-vendor bank/tax-ID reuse
- the in-flight payment queue

A certain layer above 0.90 auto-rejects and links the original payment's date and UTR. A medium score goes to HOLD with a side-by-side diff.

**5. How do you avoid flagging legitimate monthly invoices?**
A recurring exemption applies only when all three hold: there's a contract on file for that vendor and PO, the billing period is new, and the invoice number is exactly the next in sequence. Otherwise the fingerprint fires. It's tested both ways: recurring cases must be APPROVED, and a copy of last month's bill must still be caught.

**6. Bank-detail fraud: what exactly happens?**
Any mismatch with the verified master account freezes the payment (D2.1/2.2/2.7). A score can never override a freeze. Four things go out:
- an urgent alert to the controller, with an acknowledgement link
- a verification request to the vendor contact **on file**, never the address on the invoice email
- a notice to the PO owner
- a call task with the *registered* phone number and a script that never reads the new details out

After a human confirms by phone, one click updates the master record (with an audit row) and releases the payment. If the alert isn't acknowledged within 24 h, it escalates to the finance head.

**7. Why not just compare the account number?**
Fraud rarely shows up in one field. D2 also checks:
- IFSC/SWIFT against the bank name and the IBAN country
- account holder against the legal name
- the sender domain against the vendor's, using look-alike skeletons and edit distance
- pressure language
- behaviour: first payment to an account, amount z-score, recent unverified change
- whether the account belongs to another vendor or an employee

Pressure language on its own is only a signal. Combined signals above 0.5 are promoted to HOLD.

**8. What does PARTIAL mean, and why is it better than HOLD?**
The 3-way match runs line by line. Received, correctly priced lines are paid now, and only the difference is held. Price tolerance is the lower of 2% or ₹500 per line (2% or 10 for EUR/USD/GBP). Each held amount gets a *watch* that auto-releases when a GRN or credit note arrives. The vendor gets a credit-note request, the warehouse a GRN check, and the PO owner a "PO x% consumed" note. Holding a whole invoice over one disputed line delays the vendor and adds work for AP without reducing risk.

**9. How do you handle messy scans?**
- **Quality fixes:** perspective warp for photos, sideways detection by stroke dilation, a 180° check from OCR confidence, deskew, CLAHE.
- **Two independent readers:** OCR text into a text LLM, and a vision LLM on the image.
- **Field-by-field merge**, with disagreements resolved in this order: identifier validity (IFSC/GSTIN/IBAN structure), then arithmetic, then grounding on the page, then an exact match to the verified master (bank account only, within 2 characters).
- **Rebuild:** totals that can't be read are rebuilt from the lines and labelled "computed".

Anything still uncertain goes to HOLD.

**10. "Complete the work wherever safe" sounds risky. Where's the line?**
Fills come only from trusted internal data: vendor master, PO, payment terms, arithmetic. Each fill is labelled with its source. Auto-corrections need exactly one candidate that matches exactly. Some examples:
- A PO typo is corrected only if one PO of *this vendor* fits every line.
- A GSTIN look-alike is repaired only if exactly one variant has a valid check character *and* is in the vendor master. Since test v2 there is one more condition: if the GSTIN fails its checksum *as read*, the repair may not touch the check character unless both readers read the corrected value. Otherwise an OCR misread of the check character could "repair" a genuinely invalid GSTIN into the master value, which is exactly what happened in v2 (t2-100). An invalid GSTIN is never paid.

Auto-correction precision is a headline metric with a target of 100%.

**11. How does the PO finder work when no PO is printed?**
It looks at the vendor's open POs and grades each one by fit. A *full fit* means every invoice line matches item and price with quantity equal to the remaining quantity, and nothing is left open. A *lines fit* means every line fits within the remaining quantity. Exactly one full fit, or else exactly one fit of any kind, gives "PO inferred" with all other checks still applied. Two candidates go to HOLD with both listed. A weighted score only ranks candidates for the reviewer; it never picks one on its own. I started with score + gap and dropped it on dev, because one vendor's POs share catalogue prices.

**12. Why a synthetic dataset? Isn't that easy mode?**
Real AP data with fraud, duplicates and GRNs isn't public. The decisions also depend on master data (POs, GRNs, payment history, contracts), which no public invoice set has. The generator covers:
- 13 templates, 4 currencies and 10 formats
- defects 5a–5m
- hard negatives, at least 10 per defence

To keep it honest:
- Three templates are held out for test only, and test vendors and amounts never appear in dev.
- Each test set (v1, v2, v3) was frozen with its own SHA-256 manifest before the code it measures existed, and a pytest fails if one changes.
- Seen and unseen templates are reported separately.
- FATURA (real-looking layouts, CC BY 4.0) is used for field accuracy only.

**13. What did tuning on dev actually change?**
I don't quote dev numbers as results, because dev is what I tuned on. The fixes were general:
- an OCR engine that keeps word spaces (docTR rather than RapidOCR)
- a blank-page detector that no longer erased faint text
- arithmetic for discounts and tax-inclusive prices
- CGST+SGST half-rates
- validation-based reader reconciliation
- tiered PO fit
- a title-line document classifier ("Bill To" is not a title)

None of these is specific to one case, and none of them looked at test.

**14. You found a labelling bug. How did you handle the frozen test set?**
On dev, an APPROVED case was held because a hard-negative scenario had changed that vendor's verified bank account *after* other cases were rendered with the old one. The system was right and the label was wrong. I fixed the generator (vendors for bank-change scenarios are now reserved) and **did not** silently regenerate the frozen test set. Re-freezing is a decision for the project owner, and the README documents it either way.

**15. What are the metrics and how are they computed?**
Only `make eval` computes them, from per-case result files. They cover:
- field accuracy, decision accuracy, false approvals (95% Wilson interval), auto-correction precision, missing-field recovery, straight-through rate
- p50/p95 latency for text vs scan, and cost
- per-defence P/R/F1 with the hard-negative pass rate
- results per defect type, per format and currency, and seen vs unseen templates
- the reader benchmark and a confusion matrix
- a full list of every wrong case

CIs come from a 1,000-resample case bootstrap; proportions use Wilson intervals.

**16. Latency and cost?**
Born-digital PDFs skip OCR and go through one text-LLM call. Scans run OCR and a vision call in parallel. Every call is cached on disk by (model, prompt version, input hash), so evaluation is reproducible and fits free tiers. Latency is reported on live (uncached) calls only. Cost is $0 on free tiers. I do not quote a paid-tier equivalent: token counts are not logged per case in the results, so it could not be checked.

**17. What breaks it today?**
- Free-tier rate limits. Groq gpt-oss-120b allows about 200K tokens/day, so eval has to be spread across providers and days.
- Heavily blurred QR codes can't be decoded, so the IRN is recomputed and compared instead.
- Phone photos and 150 dpi scans: leading digits get lost under stains or at low resolution, so these are held more often (all 6 test-v3 errors are of this kind or a reader disagreement).
- Text-PDF latency: about 10 s at the median on free tiers, against a 5 s target.
- Vendor-master quality: duplicate vendor records are flagged as a signal, not cleaned up.
- No real bank-account validation API (penny drop) and no real ERP connection.

**18. How would you take it to production?**
- an email/SFTP intake connector
- ERP connectors for the PO, GRN and vendor master, plus payment-file export to the bank format
- a penny-drop account check before release
- SSO and role-based approval limits
- an immutable audit store
- a feedback loop where reviewer edits become labelled data
- monitoring of reader disagreement and hold rates per vendor
- a paid LLM tier with an SLA, keeping the deterministic rule layer unchanged

**19. Why FastAPI + SSE + React?**
SSE streams each stage as it finishes, so a reviewer sees *where* time goes and *which* rule fired. PDF.js draws the page, and clicking a field jumps to its box on the page, which makes "traceable to the page" visible rather than just claimed. SQLite keeps it to a single deployable container (hosted on Render's free tier).

**20. What would you measure first with real customers?**
The false-approval rate on audited samples, the straight-through rate per vendor, reviewer minutes per held invoice, and how often reviewers overturn a HOLD. A high overturn rate means a rule is too strict and costs time. A rising straight-through rate with zero false approvals is the success curve.

**21. Walk me through v1 → v2 → v3. Isn't fixing things after a test run just tuning on test?**
It would be, if I re-scored the same set. I never did. Each set was frozen before the code it measures existed, run once, and kept as it came out.

- **Test v1** (254 cases): 94.1% decisions, **4 false approvals of 108 (3.7%; Wilson 1.5–9.1%)**. The four were defect types dev never contained: a handwritten correction of the total, a stain over the invoice number, a tax rate stated as 2.5% + 2.5% but charged at 6%, and a PO typo with a second matching PO. I added those types to dev (with pass-cases) and fixed them there: D4.8 unexplained amount on the page, D4.9 mark over a field nothing independent confirms, per-row tax arithmetic plus D3.8 payable = printed total, and PO correction unique by content. v1 cannot measure its own fixes honestly, so I generated a fresh set.
- **Test v2** (126 cases, new seed and vendors): 93.7% decisions, **2 false approvals of 54 (3.7%; Wilson 1.0–12.5%)**. All 8 v2 cases of the v1 failure types were right. The two new ones:
  - an invalid GSTIN whose bad check character OCR read as `O`, which the look-alike repair turned into the valid master value;
  - a crop that cut off the amounts, where both readers agreed on values that were not on the page.

  Fixes, again on dev: a tax ID that fails its checksum as read may not be "repaired" at the check character unless both readers read the corrected value; and reader agreement alone is no longer grounding, so a critical amount must be on the page or proven by arithmetic from values that are.
- **Test v3** (134 cases): I **pre-registered it as final before generating it**: no fixes after it, results reported as-is. Result: 95.5% decisions (128/134), **0 false approvals of 58 (Wilson upper bound 6.2%)**, 93.8% of should-pay invoices approved. All 3 invalid GSTINs and all 3 amount-cutting crops were held; their pass-cases were approved.

Honest caveats:
- 28 v3 cases were deferred for free-tier quota and finished later in the same single run with `--skip-done`, which re-runs only deferred cases; no decided case was re-scored. Those 28 were mostly read by Groq gpt-oss-120b, whose quota had reset by then.
- 0 of 58 is not proof of zero.

**22. What did v3 get wrong?**
Six cases, all held when they should not have been. None was a payment that should not have happened, and none was fixed, as pre-registered.

1. **t3-047** (150 dpi scan, billed beyond the PO's cumulative limit): should have been part-paid. The reader dropped leading digits (12,732.00 read as 732.00), so the arithmetic check called it a vendor error and held everything.
2. **t3-061** (phone photo): one unit price could not be located on the page, so it was unproven (D4.3).
3. **t3-062** (150 dpi scan): the account number was misread (66… for 88…), so D2.1 froze it. That is the safe failure.
4. **t3-078** (missing PO number): the PO was found, but the two readers disagreed on the invoice date (D4.4).
5. **t3-082** (stain over the total): the tax was read as 7,595.80 instead of 27,595.80 under the stain, so arithmetic flagged it (D3.7).
6. **t3-111** (a purchase order sent as an invoice): it should have been rejected. It was classified as not an invoice, but the page read was unreliable, so a person checks it rather than an automatic rejection.

The pattern is reading quality on hard images, not the rules. The next step would be a better reader for low-resolution and stained scans, measured on a fresh set.

