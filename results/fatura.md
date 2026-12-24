| Condition | Invoices | Fields | Field accuracy | due_date | invoice_date | invoice_number | po_number | subtotal | total | vendor_name | vendor_tax_id |
|---|---|---|---|---|---|---|---|---|---|---|---|
| clean | 50 | 242 | 97.5% | 100% | 100% | 98% | 100% | 100% | 100% | 94% | 40% |
| degraded | 50 | 242 | 95.0% | 97% | 94% | 93% | 100% | 100% | 100% | 91% | 60% |

FATURA (Limam et al., 2023; CC BY 4.0): 1 invoice(s) from each of its 50 templates (its own test split; 50 invoices, each read clean and degraded = 100 readings planned), read by the production OCR + text-LLM reader. Degraded = the same images through our Augraphy scan/low-res/fade/photocopy pipelines. FATURA has no POs, GRNs or vendor master, so **decisions are evaluated only on our synthetic set**; this table is field reading only. Ground-truth values are parsed from FATURA's annotated text (labels stripped).
Degraded copies: fade 12, lowres 13, photocopy 12, scan 13.
