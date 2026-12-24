
### 2026-12-22 16:55
Harness fix: readers that failed on network errors (DNS/connection outage on this machine) were scored as decisions; such cases are now DEFERRED and re-run, like quota failures. 21 of the first 51 test cases were re-marked (rule applied regardless of correctness). No pipeline change.

### 2026-12-22 18:47
(a) frozen test: 254/254 cases evaluated this far (+224 in this batch), 0 deferred for quota.
Partial numbers (not final): decisions 94.1%, fields 97.5%, false approvals 4/108.
Next: reader benchmark.

### 2026-12-22 19:20
(b) reader benchmark: 24 dev scans, 108 reader calls deferred for quota.
Next: resume benchmark after the quota resets.

### 2026-12-22 21:37
(b) reader benchmark: 24 dev scans, 95 reader calls deferred for quota.
Next: resume benchmark after the quota resets.

### 2026-12-22 22:08
(b) reader benchmark: 24 dev scans, 95 reader calls deferred for quota.
Next: resume benchmark after the quota resets.

### 2026-12-22 22:39
(b) reader benchmark: 24 dev scans, 94 reader calls deferred for quota.
Next: resume benchmark after the quota resets.


### 2026-12-22 23:40
Reporting fix (no pipeline change, no re-run): eval/metrics.py classified text PDFs by quality kind "digital", but the pipeline labels
them "text", so every text PDF was counted as a scan and text latency showed as n/a. Fixed and recomputed from the stored case files:
text p50/p95 8.7 / 51.9 s (n=110 live), scan p50/p95 36.6 / 409.6 s (n=132 live). Decisions and accuracy are unchanged.
Added latency per format (by_format). Note: the running campaign process still has the old metrics code loaded; re-run
`python -m eval.metrics --split test` after it finishes.
### 2026-12-23 01:39
(b) reader benchmark: 24 dev scans, 95 reader calls deferred for quota.
Next: resume benchmark after the quota resets.

### 2026-12-23 02:10
(b) reader benchmark: 24 dev scans, 95 reader calls deferred for quota.
Next: resume benchmark after the quota resets.

### 2026-12-23 05:11
(b) reader benchmark: 24 dev scans, 95 reader calls deferred for quota.
Next: resume benchmark after the quota resets.

### 2026-12-23 05:42
(b) reader benchmark: 24 dev scans, 94 reader calls deferred for quota.
Next: resume benchmark after the quota resets.

### 2026-12-23 06:12
(b) reader benchmark: 24 dev scans, 95 reader calls deferred for quota.
Next: resume benchmark after the quota resets.

### 2026-12-23 15:54
(b) reader benchmark: 24 dev scans, 79 reader calls deferred for quota.
Next: resume benchmark after the quota resets.

### 2026-12-23 16:49
(b) reader benchmark: 24 dev scans, 52 reader calls deferred for quota.
Next: resume benchmark after the quota resets.

### 2026-12-23 20:23
(b) reader benchmark: 24 dev scans, 53 reader calls deferred for quota.
Next: resume benchmark after the quota resets.

### 2026-12-23 23:24
(b) reader benchmark: 24 dev scans, 53 reader calls deferred for quota.
Next: resume benchmark after the quota resets.

### 2026-12-24 18:49
(b) reader benchmark: 24 dev scans, 55 reader calls deferred for quota.
Next: resume benchmark after the quota resets.

### 2026-12-24 19:43
(b) reader benchmark: 24 dev scans, 47 reader calls deferred for quota.

### 2026-12-24 19:58
(c) FATURA (50 invoices x clean + degraded): 0 readings deferred for quota, 0 not run.

### 2026-12-24 20:28
(b) reader benchmark: 24 dev scans, 47 reader calls deferred for quota.

### 2026-12-24 20:58
(b) reader benchmark: 24 dev scans, 47 reader calls deferred for quota.

### 2026-12-24 21:29
(b) reader benchmark: 24 dev scans, 47 reader calls deferred for quota.

### 2026-12-24 22:02
(b) reader benchmark: 24 dev scans, 45 reader calls deferred for quota.

