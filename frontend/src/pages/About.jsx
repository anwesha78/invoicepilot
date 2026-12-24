import { ExternalLink } from 'lucide-react'
import { PageHead } from '../api.jsx'

const PRINCIPLES = [
  ['The AI reads; the rules decide.', 'Language models only extract what is printed. Arithmetic, grounding on the page and deterministic rules make the decision, and every decision names the rules behind it.'],
  ['Uncertainty only moves away from paying.', 'A wrongly held invoice costs a reviewer a few minutes; a wrongly approved one can cost the whole amount. Anything unclear becomes a hold, never an approval.'],
  ['All checks run before any payment exists.', 'A payment record is created only after the decision, and it always uses the verified bank account from the vendor master, never the one printed on the invoice.'],
  ['Every value is traceable.', 'Each extracted value carries its page and position; select it and its box lights up on the document. A value that cannot be found on the page is never trusted on its own.'],
  ['Fill gaps only from trusted data, and say so.', 'A missing PO number, tax ID or due date is filled only from the vendor master, PO book or contract, only when exactly one candidate fits, and every fill is labelled with its source.'],
  ['Models are untrusted readers.', 'Strict schemas, document text treated as data (instruction-like text is flagged and ignored), and two independent readers reconciled on scans.'],
]

const SOURCES = [
  ['FBI IC3 2025 report: business email compromise losses of about $3.0 B, mostly by wire transfer', 'SecurityWeek', 'https://securityweek.com/fbi-cybercrime-losses-neared-21-billion-in-2025'],
  ['IC3 2025 coverage: cybercrime losses up 26% in 2025', 'ABA Banking Journal', 'https://bankingjournal.aba.com/2026/04/fbi-cybercrime-losses-increased-26-in-2025/'],
  ['IC3 2024: $2.77 B in BEC losses from 21,442 complaints', 'Nacha', 'https://www.nacha.org/news/fbis-ic3-finds-almost-85-billion-lost-business-email-compromise-last-three-years'],
  ['AFP 2025 Payments Fraud and Control Survey: 79% of organisations hit; BEC the top avenue (63%)', 'AFP', 'https://www.financialprofessionals.org/about/learn-more/press-releases/Details/survey-79-percent-of-organizations-were-victims-of-attempted-or-actual-payments-fraud-activity-in-2024'],
  ['AFP 2026 survey: 74% affected by BEC in 2025', 'Nacha', 'https://www.nacha.org/news/business-email-compromise-attempts-rose-sharply-2025-report-finds'],
  ['How the e-invoice IRN is generated (hash of GSTIN, year, type and number)', 'ClearTax', 'https://docs.cleartax.in/cleartax-docs/e-invoicing-api/e-invoicing-api-reference/govt-compatible-apis/generate-irn'],
  ['The signed QR code on GST e-invoices', 'ClearTax', 'https://cleartax.in/s/gst-e-invoice-qr-code-generation'],
  ['Invoice Reference Number explained', 'Tally', 'https://tallysolutions.com/gst/invoice-reference-number/'],
  ['FATURA: a public invoice dataset used as the external reading check (CC BY 4.0)', 'Zenodo', 'https://zenodo.org/records/10371464'],
]

const LIMITS = [
  'The evaluation data is synthetic. Real supplier invoices are messier; FATURA is the external check for reading, but decisions are measured only on synthetic cases with known ground truth.',
  'Zero false approvals on the final test (v3) is a measurement on 58 should-not-pay synthetic invoices, not a guarantee: the 95% Wilson upper bound is 6.2%. Test v1 (4 of 108) and test v2 (2 of 54) each had a 3.7% false-approval rate; every one is in the error analysis on the Metrics page.',
  'Text PDFs take about 10 s at the median on free-tier models (p50 on test v3), against a 5 s target. Phone photos and 150 dpi scans are held for review more often than clean files.',
  'Free-tier models mean rate limits and fallbacks: a case may be read by a different model than the primary. The report shows the model mix.',
  'The e-invoice QR check uses a synthetic signing key; production would use the GSTN public key.',
  'Demo runs on this site replay recorded model answers so they work without API keys; their timings are labelled as replays, and live latency comes from the evaluation.',
  'Next: an ERP connector (POs, GRNs and payments from the real system), a vendor portal for bank-change verification, learning from reviewer edits, and a calibrated fraud score once real labelled cases exist.',
]

export default function About() {
  return (
    <div className="max-w-5xl">
      <PageHead eyebrow="About" title="How InvoicePilot thinks, and where it stops."
        lede="A case study in accounts-payable automation: read a supplier invoice, prove every value, and decide to pay, pay in part, hold or reject, with the reason in plain English." />
      <section aria-labelledby="p-h">
        <h2 id="p-h" className="text-2xl">Principles</h2>
        <ol className="mt-4 grid gap-x-10 border-t border-ink md:grid-cols-2">
          {PRINCIPLES.map(([t, d], i) => (
            <li key={t} className="flex gap-4 border-b border-ink/10 py-4">
              <span className="num pt-0.5 text-sm text-terracotta-deep">{String(i + 1).padStart(2, '0')}</span>
              <div><h3 className="font-sans text-[15px] font-semibold">{t}</h3><p className="mt-1 text-sm leading-relaxed text-ink-70">{d}</p></div>
            </li>
          ))}
        </ol>
      </section>
      <section aria-labelledby="s-h" className="mt-14">
        <h2 id="s-h" className="text-2xl">Research sources</h2>
        <ul className="mt-4 border-t border-ink">
          {SOURCES.map(([t, pub, url]) => (
            <li key={url} className="border-b border-ink/10 py-3">
              <a href={url} target="_blank" rel="noreferrer" className="group flex items-start gap-3">
                <span className="min-w-0 flex-1 text-[14px] leading-snug text-ink group-hover:underline">{t}</span>
                <span className="shrink-0 text-xs text-ink-60">{pub}</span>
                <ExternalLink size={13} strokeWidth={1.5} className="mt-0.5 shrink-0 text-ink-60" aria-label="opens in a new tab" />
              </a>
            </li>
          ))}
        </ul>
      </section>
      <section aria-labelledby="l-h" className="mt-14">
        <h2 id="l-h" className="text-2xl">Limitations</h2>
        <ul className="mt-4 space-y-3 border-t border-ink pt-4">
          {LIMITS.map((t) => <li key={t} className="flex gap-3 text-sm leading-relaxed text-ink-70"><span className="mt-2 h-1 w-3 shrink-0 bg-terracotta" aria-hidden />{t}</li>)}
        </ul>
      </section>
    </div>
  )
}
