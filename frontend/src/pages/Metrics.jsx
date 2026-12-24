import { useState } from 'react'
import { ExternalLink } from 'lucide-react'
import { Async, Badge, Empty, PageHead, pct, Segmented, useApi } from '../api.jsx'

const DEFECT = {
  '5a': 'Missing field', '5b': 'Blurred, faded or stained', '5c': 'Vendor calculation error', '5d': 'Typo', '5e': 'Invalid check digits',
  '5f': 'Amount in words vs figures', '5g': 'OCR look-alikes in IDs', '5h': 'E-invoice QR mismatch', '5i': 'COPY / DUPLICATE watermark',
  '5j': 'Not an invoice', '5k': 'Two invoices in one PDF', '5l': 'Password-protected or corrupt', '5m': 'Prompt-injection text',
}
const FORMAT = {
  born_digital: 'Text PDF', landscape: 'Text PDF, landscape', scan300: 'Scan 300 dpi', scan150: 'Scan 150 dpi', photo: 'Phone photo', rot90: 'Rotated 90°',
  rot180: 'Rotated 180°', jpg: 'JPG', png: 'PNG', blur_mild: 'Blurred scan', blur_heavy: 'Heavily blurred scan', blankpage: 'Scan with blank page',
  two_in_one: 'Two invoices, one PDF', password: 'Password-protected PDF', corrupt: 'Damaged file',
}
const DEFENCE = { D0: 'Intake', D1: 'Duplicates', D2: 'Bank-detail fraud', D3: '3-way match', D4: 'Messy & missing data' }
// test v3 is the final, pre-registered evaluation; v1 and v2 are kept unchanged. Dev (used for tuning) is never shown as a result.
const SPLIT_ORDER = ['test_v3', 'test_v2', 'test']
const SPLIT_LABEL = { test_v3: 'Test v3 · final', test_v2: 'Test v2', test: 'Test v1' }
const SPLIT_NOTE = {
  test_v3: 'Test v3 is the final evaluation. It was pre-registered before it was generated; no fixes were made after it, and its results are reported as they came out.',
  test_v2: 'Test v2 was generated and frozen after fixes for the test-v1 errors were developed on dev. Its two false approvals led to the fixes measured on test v3.',
  test: 'Test v1, the first frozen test set, kept exactly as it was scored. Its four false approvals led to the fixes measured on test v2.',
}
const DECISIONS = ['APPROVED', 'PARTIAL', 'HOLD', 'REJECTED', 'SPLIT', 'ERROR']
const ci = (c) => (c && c[0] != null ? `${pct(c[0])} – ${pct(c[1])}` : '–')
const n0 = (v) => (v == null ? '–' : v)
const s1 = (v) => (v == null ? '–' : `${Number(v).toFixed(1)} s`)
// '>= 0.95' -> '≥ 95%', '1.00' -> '100%', '0' stays
const tgt = (t) => { if (t == null) return '–'; const m = String(t).match(/^(>=|<=)?\s*([\d.]+)$/); if (!m || !String(t).includes('.')) return String(t); return `${m[1] ? (m[1] === '>=' ? '≥ ' : '≤ ') : ''}${Math.round(Number(m[2]) * 100)}%` }

export default function Metrics() {
  const q = useApi('/api/metrics')
  const [split, setSplit] = useState(null)
  return (
    <Async q={q} label="Loading metrics…">{(m) => {
      const splits = m.splits || {}
      const keys = SPLIT_ORDER.filter((x) => splits[x])
      if (!keys.length) return <><Head /><Empty title="No evaluation results yet" hint="Metrics are computed only by the evaluation (make eval writes results/metrics.json). Run it, then reload this page." /></>
      const k = split && splits[split] ? split : keys[0]
      return <><Head>{keys.length > 1 && <Segmented label="Data split" value={k} onChange={setSplit} options={keys.map((x) => [x, SPLIT_LABEL[x] || x])} />}</Head>
        <Split s={splits[k]} k={k} readers={m.readers} fatura={m.fatura} /></>
    }}</Async>
  )
}

function Head({ children }) {
  return (
    <PageHead eyebrow="Metrics" title="Measured, not claimed."
      lede="Every number here is computed by the evaluation harness from frozen test sets (each generated and hashed before it was run) and served unedited. Test v3 is the final, pre-registered result.">
      {children}
      <a className="btn btn-ghost !py-1.5 text-[13px]" href="/api/metrics/report" target="_blank" rel="noreferrer">Full report <ExternalLink size={13} strokeWidth={1.5} aria-hidden /></a>
    </PageHead>
  )
}

function Split({ s, k, readers, fatura }) {
  const t1 = s.table1 || {}
  const cv = s.coverage
  const fa = t1.false_approvals
  const lat = t1.latency_s || {}
  return (
    <div className="space-y-12">
      {cv && cv.evaluated !== cv.in_set && <div role="note" className="rounded-md border border-ochre bg-ochre/10 p-3 text-sm text-ink">
        <b>Partial results.</b> {cv.evaluated} of {cv.in_set} cases evaluated ({cv.deferred} deferred for free-tier quota or network, {cv.not_run} not run yet). Numbers will change.</div>}

      {/* headline tiles */}
      <dl className="grid grid-cols-1 border-l border-t border-ink/15 sm:grid-cols-2 lg:grid-cols-4">
        {[['Decision accuracy', pct(t1.decision_accuracy?.value), `95% CI ${ci(t1.decision_accuracy?.ci95)} · n=${n0(t1.decision_accuracy?.n)}`],
          ['Field accuracy', pct(t1.field_accuracy?.value), `95% CI ${ci(t1.field_accuracy?.ci95)} · ${n0(t1.field_accuracy?.n)} fields`],
          ['False approvals', fa ? `${fa.value} of ${fa.n_negatives}` : '–', fa ? `should-not-pay cases · 95% Wilson ${fa.value ? ci(fa.wilson95) : `upper bound ${pct(fa.wilson95?.[1])}`}` : ''],
          ['Straight-through', pct(t1.straight_through?.value), `${n0(t1.straight_through?.k)} of ${n0(t1.straight_through?.n)} invoices paid with no human`],
        ].map(([a, b, c]) => (
          <div key={a} className="border-b border-r border-ink/15 px-4 py-4">
            <dt className="text-xs text-ink-60">{a}</dt><dd className="num mt-1 text-[1.6rem] leading-tight">{b}</dd><dd className="mt-1 text-xs text-ink-60">{c}</dd>
          </div>
        ))}
      </dl>

      {SPLIT_NOTE[k] && <p className="max-w-3xl text-sm text-ink-70">{SPLIT_NOTE[k]}</p>}

      <T n="1" title="Headline" note={`${n0(t1.n_cases)} cases in ${SPLIT_LABEL[k] || k}. Latency counts live (uncached) runs only.`}
        head={['Metric', 'Value', '95% interval', 'Basis', 'Target']}
        rows={[
          ['Decision accuracy', pct(t1.decision_accuracy?.value), ci(t1.decision_accuracy?.ci95), `${n0(t1.decision_accuracy?.k)} / ${n0(t1.decision_accuracy?.n)}`, tgt(t1.decision_accuracy?.target)],
          ['Field accuracy', pct(t1.field_accuracy?.value), ci(t1.field_accuracy?.ci95), `${n0(t1.field_accuracy?.k)} / ${n0(t1.field_accuracy?.n)}`, tgt(t1.field_accuracy?.target)],
          ['False approvals', n0(fa?.value), fa?.wilson95 ? `${ci(fa.wilson95)} (Wilson)` : '–', `${n0(fa?.n_negatives)} should-not-pay`, tgt(fa?.target)],
          ['Auto-correction precision', pct(t1.autocorrection_precision?.value), ci(t1.autocorrection_precision?.wilson95), `${n0(t1.autocorrection_precision?.correct)} / ${n0(t1.autocorrection_precision?.made)}`, tgt(t1.autocorrection_precision?.target)],
          ['Missing-field recovery', pct(t1.missing_field_recovery?.value), ci(t1.missing_field_recovery?.wilson95), `${n0(t1.missing_field_recovery?.recovered)} / ${n0(t1.missing_field_recovery?.expected)}`, '–'],
          ['Straight-through', pct(t1.straight_through?.value), '–', `${n0(t1.straight_through?.k)} / ${n0(t1.straight_through?.n)}`, '–'],
          ['Latency, text PDF (p50 / p95)', `${s1(lat.text_p50)} / ${s1(lat.text_p95)}`, '–', `${n0(lat.n_text_live)} live runs`, '–'],
          ['Latency, scan (p50 / p95)', `${s1(lat.scan_p50)} / ${s1(lat.scan_p95)}`, '–', `${n0(lat.n_scan_live)} live runs`, '–'],
        ]} numeric={[1, 2, 3]} />

      <T n="2" title="Per defence: any rule fired" note="A positive is a case built to trip that defence. Hard negatives look like a positive but should pass (a monthly repeat bill, an urgent note with the correct bank). Here any rule of the defence that fired, non-blocking signals included, counts; Table 2b counts blocking flags only."
        head={['Defence', 'Positives', 'Precision', 'Recall', 'F1', 'Hard negatives', 'Passed']}
        rows={Object.entries(s.table2 || {}).map(([d, r]) => [`${d} ${DEFENCE[d] || ''}`, r.positives, pct(r.precision), pct(r.recall), pct(r.f1), r.hard_negatives, pct(r.hard_negative_pass)])} numeric={[1, 2, 3, 4, 5, 6]} />

      {Object.values(s.table2 || {}).some((r) => r.new) && <T n="2b" title="Per defence: blocking flags"
        note="A flag is a blocking rule (hold, reject, freeze or part payment). A false positive is a blocking flag on an invoice that should be paid. Must-stop positives must not be paid in full; fix-and-approve positives (a filled PO, a corrected tax ID) must be repaired and paid."
        head={['Defence', 'Must-stop', 'Held correctly', 'Should-pay blocked (FP)', 'Fixed and approved', 'Precision', 'Recall']}
        rows={Object.entries(s.table2).filter(([, r]) => r.new && (r.new.stop_positives || r.new.fp || r.new.fixed_and_approved_correctly?.n)).map(([d, r]) => [`${d} ${DEFENCE[d] || ''}`, r.new.stop_positives,
          `${r.new.held_correctly.k} / ${r.new.held_correctly.n}`, r.new.fp, `${r.new.fixed_and_approved_correctly.k} / ${r.new.fixed_and_approved_correctly.n}`, pct(r.new.precision), pct(r.new.recall)])} numeric={[1, 2, 3, 4, 5, 6]} />}

      <T n="3" title="Per defect type" head={['Defect', 'Cases', 'Decision acc.', 'Field acc.', 'False approvals']}
        rows={Object.entries(s.table3 || {}).map(([d, r]) => [<><span className="num mr-2 text-ink-60">{d}</span>{DEFECT[d] || d}</>, r.n, pct(r.decision_acc), pct(r.field_acc), r.false_approvals])} numeric={[1, 2, 3, 4]} />

      <div className="grid gap-12 xl:grid-cols-2">
        <T n="4a" title="Per format" head={['Format', 'Cases', 'Decision acc.', 'Field acc.', 'False appr.']}
          rows={Object.entries(s.table4?.format || {}).map(([f, r]) => [FORMAT[f] || f, r.n, pct(r.decision_acc), pct(r.field_acc), r.false_approvals])} numeric={[1, 2, 3, 4]} />
        <T n="4b" title="Per currency" head={['Currency', 'Cases', 'Decision acc.', 'Field acc.', 'False appr.']}
          rows={Object.entries(s.table4?.currency || {}).map(([f, r]) => [f, r.n, pct(r.decision_acc), pct(r.field_acc), r.false_approvals])} numeric={[1, 2, 3, 4]} />
      </div>

      <div className="grid gap-12 xl:grid-cols-2">
        <T n="5" title="Seen vs unseen templates" note="Unseen templates never appear in the dev split, so these numbers show how layouts the system was never developed on fare."
          head={['Templates', 'Cases', 'Decision acc.', 'Field acc.', 'False appr.']}
          rows={Object.entries(s.table5?.templates || {}).map(([f, r]) => [f === 'seen' ? 'Seen in dev' : f === 'unseen' ? 'Unseen' : f, r.n, pct(r.decision_acc), pct(r.field_acc), r.false_approvals])} numeric={[1, 2, 3, 4]} />
        {fatura ? <T n="5c" title="FATURA (external, field accuracy only)" note={fatura._meta?.complete === false ? `Partial: ${Object.entries(fatura).filter(([x]) => x !== '_meta').reduce((a, [, r]) => a + (r.invoices || 0), 0)} of ${fatura._meta?.planned_readings ?? '?'} readings scored by the 25 Dec 2026 23:59 IST deadline (${fatura._meta?.deferred ?? 0} deferred for free-tier quota, ${fatura._meta?.not_run ?? 0} not run).` : 'Public FATURA invoices (CC BY 4.0), one per template, each read clean and degraded.'}
          head={['Variant', 'Invoices', 'Fields', 'Field acc.']}
          rows={Object.entries(fatura).filter(([x]) => x !== '_meta').map(([f, r]) => [f, r.invoices, r.fields, pct(r.field_accuracy)])} numeric={[1, 2, 3]} />
          : <Pending n="5c" title="FATURA (external)" hint="50 public FATURA invoices, one from each of its 50 templates, each read clean and degraded (100 readings); field accuracy only. Runs until 25 Dec 2026 23:59 IST; whatever is unfinished then is reported as partial." />}
      </div>

      {readers ? <T n="6" title="Reader benchmark (dev scans)" note={readers._meta?.complete === false ? `Partial: ${readers._meta?.deferred_calls ?? 'some'} reader calls deferred for free-tier quota${readers._meta?.not_run ? `, ${readers._meta.not_run} scans not run` : ''}. Each row's Cases column is the exact n it was scored on; rows with different n are not directly comparable.` : 'Each reader on the same dev scans. CER = character error rate.'}
        head={['Reader', 'Cases', 'Field acc.', 'CER', 'Latency p50', 'Failures']}
        rows={Object.entries(readers).filter(([x]) => x !== '_meta').map(([f, r]) => [f, r.cases, pct(r.field_accuracy), pct(r.cer), r.latency_p50_s != null ? `${r.latency_p50_s} s` : 'cached', r.failures])} numeric={[1, 2, 3, 4, 5]} />
        : <Pending n="6" title="Reader benchmark" hint="Compares OCR engines and vision models on the dev scans." />}

      {s.confusion && <Confusion c={s.confusion} />}

      <section aria-labelledby="err-h">
        <h2 id="err-h" className="border-b border-ink pb-2 text-2xl">Error analysis <span className="num text-lg text-ink-60">({s.errors?.length || 0})</span></h2>
        <p className="mt-2 max-w-3xl text-sm text-ink-60">Every case where the decision differs from the ground truth, as it came out. These are written up, not tuned away. False approvals are marked.</p>
        {!s.errors?.length ? <p className="mt-4 text-sm text-ink-60">No decision errors in this split.</p>
          : <div className="mt-3 overflow-x-auto"><table className="ledger min-w-[720px]">
            <thead><tr><th scope="col">Case</th><th scope="col">Format</th><th scope="col">Expected</th><th scope="col">Got</th><th scope="col">Rules that fired</th><th scope="col">Reason recorded</th></tr></thead>
            <tbody>{s.errors.map((e) => {
              const fap = e.got === 'APPROVED' && e.expected !== 'APPROVED'
              return (
                <tr key={e.case_id} className={fap ? 'bg-oxblood/[.05]' : ''}>
                  <td className="num whitespace-nowrap text-[12px]">{e.case_id}{fap && <div className="font-sans text-[11px] font-semibold text-oxblood">false approval</div>}</td>
                  <td className="text-[12px]">{FORMAT[e.format] || e.format}</td><td><Badge d={e.expected} small /></td><td><Badge d={e.got} small /></td>
                  <td className="num text-[11.5px] text-ink-70">{(e.fired || []).join(' ') || '–'}</td>
                  <td className="max-w-[420px] text-[12px] text-ink-70">{e.reason}</td>
                </tr>
              )
            })}</tbody></table></div>}
      </section>

      {s.field_errors && Object.keys(s.field_errors).length > 0 && <T n="" title="Field errors by field" note="How many extracted values differed from the ground truth, per field."
        head={['Field', 'Errors']} rows={Object.entries(s.field_errors).map(([f, v]) => [f.replace('line.', 'line ').replace('bank.', 'bank ').replace(/_/g, ' '), v])} numeric={[1]} />}
    </div>
  )
}

function T({ n, title, note, head, rows, numeric = [] }) {
  if (!rows?.length) return null
  return (
    <section aria-label={`Table ${n} ${title}`}>
      <h2 className="border-b border-ink pb-2 text-2xl">{n && <span className="num mr-2 text-base text-ink-60">Table {n}</span>}{title}</h2>
      {note && <p className="mt-2 max-w-3xl text-sm text-ink-60">{note}</p>}
      <div className="mt-3 overflow-x-auto">
        <table className="ledger min-w-[600px]">
          <thead><tr>{head.map((h, i) => <th key={h} scope="col" className={`whitespace-nowrap ${numeric.includes(i) ? 'n' : ''}`}>{h}</th>)}</tr></thead>
          <tbody>{rows.map((r, j) => <tr key={j}>{r.map((c, i) => i === 0 ? <th key={i} scope="row" className="!border-b-ink/10 !font-sans !text-[13px] !font-normal !normal-case !tracking-normal !text-ink">{c}</th>
            : <td key={i} className={numeric.includes(i) ? 'n whitespace-nowrap' : 'whitespace-nowrap text-ink-70'}>{c ?? '–'}</td>)}</tr>)}</tbody>
        </table>
      </div>
    </section>
  )
}

function Pending({ n, title, hint }) {
  return (
    <section aria-label={`Table ${n} ${title}`}>
      <h2 className="border-b border-ink pb-2 text-2xl"><span className="num mr-2 text-base text-ink-60">Table {n}</span>{title}</h2>
      <div className="mt-3"><Empty title="Not run yet" hint={hint} /></div>
    </section>
  )
}

function Confusion({ c }) {
  const rows = DECISIONS.filter((d) => c[d])
  const cols = DECISIONS.filter((d) => rows.includes(d) || rows.some((r) => c[r][d]))
  const total = rows.reduce((a, r) => a + Object.values(c[r]).reduce((x, y) => x + y, 0), 0)
  return (
    <section aria-labelledby="cm-h">
      <h2 id="cm-h" className="border-b border-ink pb-2 text-2xl">Confusion matrix</h2>
      <p className="mt-2 text-sm text-ink-60">Rows: expected decision. Columns: what the system decided. The diagonal is correct; a number in the APPROVED column of any other row is a false approval.</p>
      <div className="mt-3 overflow-x-auto">
        <table className="ledger w-auto min-w-[560px]">
          <thead><tr><th scope="col">Expected ↓ · Got →</th>{cols.map((g) => <th key={g} scope="col" className="n">{g}</th>)}<th scope="col" className="n">Total</th></tr></thead>
          <tbody>{rows.map((e) => {
            const sum = Object.values(c[e]).reduce((x, y) => x + y, 0)
            return (
              <tr key={e}>
                <th scope="row" className="!font-sans !text-[12px] !text-ink">{e}</th>
                {cols.map((g) => {
                  const v = c[e][g] || 0
                  const cls = e === g ? 'bg-sage/15 font-semibold text-ink' : v && g === 'APPROVED' ? 'bg-oxblood/10 font-semibold text-oxblood' : v ? 'bg-ochre/10 text-ink' : 'text-ink-20'
                  return <td key={g} className={`n ${cls}`}>{v || '·'}</td>
                })}
                <td className="n text-ink-60">{sum}</td>
              </tr>
            )
          })}</tbody>
          <tfoot><tr><td colSpan={cols.length + 1} className="text-[12px] text-ink-60">All cases</td><td className="n">{total}</td></tr></tfoot>
        </table>
      </div>
    </section>
  )
}
