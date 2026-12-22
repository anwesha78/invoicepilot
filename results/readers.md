| Reader | Cases | Field accuracy | CER (IDs, names, dates, account) | Latency p50 (live) | OCR p50 | Failures |
|---|---|---|---|---|---|---|
| Vision gemini-3.5-flash | 1 | 100.0% | 0.0% | None s | - s | 0 |
| Vision gemini-3.1-flash-lite | 24 | 99.4% | 1.9% | None s | - s | 0 |
| OCR paddleocr + openai/gpt-oss-120b | 3 | 98.5% | 0.0% | None s | 40.31 s | 0 |
| Vision qwen/qwen3.8-27b | 10 | 97.4% | 3.9% | None s | - s | 0 |
| OCR rapidocr + openai/gpt-oss-120b | 6 | 39.9% | 16.0% | 10.73 s | 1.09 s | 1 |
| OCR doctr + openai/gpt-oss-120b | 6 | 39.9% | 15.3% | 68.96 s | 2.26 s | 1 |

Dev scans only (n = 24: 300/150 dpi, photo, rotated, JPG/PNG, blur/fade/stain). Each OCR engine feeds the same text LLM (groq:openai/gpt-oss-120b); vision models read the page image alone. The production pipeline runs the best OCR reader AND a vision reader and reconciles them (Table 1). Latency counts live calls only.

**PARTIAL: 94 reader calls deferred for free-tier quota; re-run `make bench` to complete.**
