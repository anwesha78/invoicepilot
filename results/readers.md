| Reader | Cases | Field accuracy | CER (IDs, names, dates, account) | Latency p50 (live) | OCR p50 | Failures |
|---|---|---|---|---|---|---|
| Vision gemini-3.5-flash | 13 | 99.8% | 0.2% | cached | - s | 0 |
| Vision gemini-3.1-flash-lite | 24 | 99.4% | 1.9% | cached | - s | 0 |
| Vision qwen/qwen3.8-27b | 23 | 97.8% | 2.7% | cached | - s | 0 |
| OCR paddleocr + openai/gpt-oss-120b | 12 | 96.8% | 4.1% | 46.0 s | 25.64 s | 0 |
| OCR doctr + openai/gpt-oss-120b | 13 | 92.1% | 3.0% | 4.87 s | 2.29 s | 0 |
| OCR rapidocr + openai/gpt-oss-120b | 14 | 61.1% | 8.0% | 10.34 s | 1.24 s | 1 |

Dev scans only (n = 24: 300/150 dpi, photo, rotated, JPG/PNG, blur/fade/stain). Each OCR engine feeds the same text LLM (groq:openai/gpt-oss-120b); vision models read the page image alone. The production pipeline runs the best OCR reader AND a vision reader and reconciles them (Table 1). Latency counts live calls only.

**PARTIAL: stopped early to fit free-tier quota; 45 reader calls deferred and not scored. The Cases column gives the exact n each reader was scored on; rows with different n are not directly comparable.**
