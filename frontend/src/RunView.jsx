import { useCallback, useEffect, useRef, useState } from 'react'
import { motion, useReducedMotion } from 'framer-motion'
import { AlertTriangle, Check, ChevronDown, History, Info, Minus, ShieldCheck, X } from 'lucide-react'
import { amount, Badge, ErrorBox, fieldLabel, get, go, Loading, money, post, qty, regroup, RuleChip, secs } from './api.jsx'
import PdfView from './PdfView.jsx'
import Stamp from './Stamp.jsx'

const GROUPS = [
  ['Read', [['intake', 'Intake'], ['read', 'Read the file'], ['extract', 'Extract fields'], ['verify', 'Verify on the page'], ['match', 'Match records']]],
  ['Defend', [['D0', 'Intake checks'], ['D1', 'Duplicates'], ['D2', 'Bank fraud'], ['D3', '3-way match'], ['D4', 'Messy data']]],
  ['Decide', [['decide', 'Decision'], ['resolve', 'Resolve and act']]],
]
const DEF = {
  D0: ['Intake', 'Is this one readable invoice?'],
  D1: ['Duplicates', 'Has this been billed or paid before?'],
  D2: ['Bank-detail fraud', 'Is the money going where it should?'],
  D3: ['3-way match', 'Did we order and receive what is billed?'],
  D4: ['Messy & missing data', 'Can every value be trusted?'],
}
export const FIELDS = ['vendor_name', 'vendor_tax_id', 'invoice_number', 'invoice_date', 'due_date', 'po_number', 'currency', 'billing_period', 'subtotal',
  'tax_rate', 'tax_amount', 'total', 'amount_in_words', 'bank.account_holder', 'bank.account_number', 'bank.ifsc', 'bank.swift', 'bank.bank_name']
const NUMERIC = ['subtotal', 'tax_rate', 'tax_amount', 'total']
const MONO = /number|tax_id|po_|account|ifsc|swift|date|subtotal|total|amount|rate|currency/
const SRC = { invoice: 'printed on invoice', vendor_master: 'vendor master', po: 'purchase order', computed: 'computed', terms: 'payment terms', human: 'reviewer', invoice_label: 'invoice label' }

const getp = (o, p) => p.split('.').reduce((a, k) => (a == null ? a : a[k]), o)
const fmt = (v) => (v !== null && typeof v === 'object' ? JSON.stringify(v) : String(v))

// Live run: SSE for stage events; if the stream drops, poll the run until it is done.
function useRun(runId, onDone) {
  const [events, setEvents] = useState({})
  const [run, setRun] = useState(null)
  const [error, setError] = useState(null)
  const doneRef = useRef(false)
  const load = useCallback(async (tries = 1) => {
    for (let i = 0; i < tries; i++) {
      try { const r = await get(`/api/runs/${runId}`); setRun(r); setError(null); return r } catch (e) {
        if (e.status === 404 && i < tries - 1) { await new Promise((ok) => setTimeout(ok, 600)); continue }
        setError(e); return null
      }
    }
  }, [runId])
  useEffect(() => {
    doneRef.current = false
    let poll = null
    const finish = () => { if (!doneRef.current) { doneRef.current = true; onDone && onDone() } }
    const startPolling = () => {
      if (poll) return
      poll = setInterval(async () => { const r = await load(); if (r && ['done', 'error'].includes(r.status)) { clearInterval(poll); poll = null; finish() } }, 2000)
    }
    const es = new EventSource(`/api/runs/${runId}/events`)
    es.onmessage = (m) => {
      const e = JSON.parse(m.data)
      if (e.stage === '__end__') { es.close(); load(3).then(finish); return }
      if (e.run_id !== runId && !String(e.run_id).startsWith(runId + '-')) return
      setEvents((prev) => ({ ...prev, [e.stage]: { ...(prev[e.stage] || {}), [e.status]: e, status: e.status } }))
      if ((e.stage === 'decide' || e.stage === 'read') && e.status === 'done') load()   // read done -> the viewable PDF exists
    }
    es.onerror = () => { es.close(); startPolling() }
    load(5)
    return () => { es.close(); if (poll) clearInterval(poll) }
  }, [runId]) // eslint-disable-line
  return { events, run, error, load }
}

export default function RunView({ runId, onDone }) {
  const { events, run, error, load } = useRun(runId, onDone)
  const [hl, setHl] = useState(null)
  if (error && !run) return <ErrorBox error={error} title={error.status === 404 ? `Run ${runId} not found` : 'Could not load the run'} onRetry={() => load(3)} />
  const res = run?.result || {}
  const rules = run?.rules || []
  const finished = ['done', 'error'].includes(run?.status)
  const byDef = (d) => rules.filter((r) => r.defence === d || r.rule_id.startsWith(d + '.'))
  const ex = run?.explain || {}
  const plain = Object.fromEntries([...(ex.points || []), ...(ex.notes || []), ...(ex.done || [])].map((p) => [p.rule_id, p.text]))
  const parent = runId.split('-').slice(0, 3).join('-')
  const cur = run?.currency || res.ext?.currency || 'INR'
  const stampSub = run?.freeze ? 'Pending call-back' : run?.decision === 'PARTIAL' ? `Pay ${money(run.payable, cur)} now` : run?.decision === 'HOLD' ? 'Needs a reviewer'
    : run?.decision === 'REJECTED' ? 'Not paid' : null
  const avoid = Object.values(res.prov || {}).filter((p) => p && p.bbox && p.page === 1).map((p) => p.bbox)
  const stamp = run?.decision ? <Stamp key={run.decision + run.freeze} decision={run.decision} freeze={run.freeze} sub={stampSub} /> : null

  return (
    <article aria-label={`Run ${runId}`} className="space-y-10">
      <div className="grid gap-8 lg:grid-cols-[230px_minmax(0,1fr)] xl:grid-cols-[230px_minmax(0,1fr)_380px]">
        <Timeline events={events} run={run} finished={finished} runId={runId} />

        <div className="min-w-0">
          <div className="relative mx-auto max-w-[620px]" style={{ perspective: '1800px' }}>
            <div className="sheet relative origin-top transition-transform duration-500 ease-out [transform:rotateX(3deg)_rotateY(-4deg)_rotateZ(-.6deg)] hover:[transform:none] focus-within:[transform:none] motion-reduce:[transform:none]">
              <div data-scroll className="max-h-[78vh] overflow-auto rounded-[8px]">
                <PdfView url={run?.view_pdf || (finished && /\.pdf$/i.test(run?.stored_path || '')) ? `/api/runs/${parent}/pdf` : null} highlight={hl} waiting={!finished}
                  stamp={stamp} avoid={avoid} />
              </div>
            </div>
          </div>
        </div>

        <aside className="space-y-5 lg:col-span-2 xl:col-span-1">
          <Decision run={run} load={load} cur={cur} />
        </aside>
      </div>

      <section aria-labelledby="def-h">
        <div className="mb-4 flex items-end justify-between gap-4 border-b border-ink pb-2">
          <h2 id="def-h" className="text-2xl">Four defences</h2>
          <p className="hidden text-sm text-ink-60 sm:block">38 rules: 7 intake checks, then 7, 7, 8 and 9 per defence. Rules decide; nothing is paid until every check has run.</p>
        </div>
        <IntakeStrip rules={byDef('D0')} finished={finished} plain={plain} />
        <div className="mt-5 grid gap-6 md:grid-cols-2 2xl:grid-cols-4">
          {['D1', 'D2', 'D3', 'D4'].map((d, i) => <DefenceCard key={d} d={d} i={i} rules={byDef(d)} finished={finished} plain={plain} />)}
        </div>
      </section>

      {run?.result && <Fields run={run} res={res} hl={hl} setHl={setHl} cur={cur} />}
      {run && <Work run={run} cur={cur} />}
    </article>
  )
}

// ------------------------------------------------------------------ ledger timeline
function Timeline({ events, run, finished, runId }) {
  let n = 0
  return (
    <nav aria-label="Pipeline stages" className="lg:sticky lg:top-6 lg:self-start">
      <p className="eyebrow">{run?.demo ? 'Demo run' : 'Run'}</p>
      {run?.demo && <div className="mt-1 font-serif text-[1.15rem] leading-snug">{run.demo.title}</div>}
      <div className="num mt-1 text-sm">{runId}</div>
      <div className="mt-1 truncate text-xs text-ink-60" title={run?.filename}>{run?.demo ? `${run.demo.format_label} · ` : ''}{run?.filename || 'starting…'}</div>
      <ol className="mt-5 border-t border-ink">
        {GROUPS.map(([g, stages]) => (
          <li key={g}>
            <div className="eyebrow pb-1 pt-4">{g}</div>
            <ol className="relative">
              {stages.map(([s, label]) => {
                n += 1
                const e = events[s]
                const done = !!(e?.done || (run?.timings && run.timings[s] !== undefined))
                const failed = e?.status === 'error'
                const running = !done && !failed && !!e?.start
                const skipped = finished && !done && !running
                // stage times are shown only once the run is finished and we know whether they are live or a cached replay
                const ms = finished ? (run?.timings?.[s] ?? e?.done?.ms) : undefined
                return (
                  <li key={s} className="relative flex items-center gap-3 border-b border-ink/10 py-[7px] text-sm">
                    <span className={`grid h-[18px] w-[18px] shrink-0 place-items-center rounded-full border transition-colors duration-300 ${failed ? 'border-oxblood bg-oxblood text-white' : done ? 'border-ink bg-ink text-ivory' : running ? 'border-terracotta motion-safe:animate-pulse' : 'border-ink-20'}`} aria-hidden>
                      {done && <Check size={11} strokeWidth={2.5} />}{failed && <X size={11} strokeWidth={2.5} />}{skipped && <Minus size={11} className="text-ink-60" />}
                    </span>
                    <span className="num w-5 text-[11px] text-ink-60">{String(n).padStart(2, '0')}</span>
                    <span className={done || running ? 'text-ink' : 'text-ink-60'}>{label}</span>
                    <span className="num ml-auto text-[11px] text-ink-60">{done && ms !== undefined ? secs(ms) : running ? '…' : skipped ? 'skipped' : ''}</span>
                    <span className="sr-only">{failed ? 'failed' : done ? 'done' : running ? 'running' : skipped ? 'skipped' : 'waiting'}</span>
                  </li>
                )
              })}
            </ol>
          </li>
        ))}
      </ol>
      <div className="mt-3 flex items-baseline justify-between border-t border-ink pt-2 text-sm" aria-live="polite">
        <span className="text-ink-60">{run?.replay ? 'Replay time' : 'Total'}</span>
        <span className="num">{run?.timings?.total ? secs(run.timings.total) : finished ? '–' : '…'}</span>
      </div>
      {finished && run?.replay && <ReplayBadge replay={run.replay} />}
    </nav>
  )
}

function ReplayBadge({ replay }) {
  const x = replay.live_p50_s
  return (
    <div className="mt-3 rounded-md border border-ink-20 bg-sand/60 px-2.5 py-2 text-[12px] leading-snug text-ink-70">
      <div className="flex items-center gap-1.5 font-medium text-ink"><History size={13} strokeWidth={1.75} aria-hidden />Replayed from cache · live run ≈ {x != null ? `${Math.round(x)} s` : 'n/a'}</div>
      <div className="mt-0.5 text-ink-60">Readers answered from recorded responses, so these times are not real latency.
        {x != null && <> Live figure: median of {replay.n} uncached {replay.basis} runs in the final test (v3).</>}</div>
    </div>
  )
}

// ------------------------------------------------------------------ decision
function Decision({ run, load, cur }) {
  if (!run) return <Loading label="Starting the run…" />
  if (run.status === 'error') return <ErrorBox error={run.reason || 'The pipeline failed on this file.'} title="Run failed" />
  if (!run.decision) return (
    <div className="card p-5">
      <p className="eyebrow">Decision</p>
      <p className="mt-2 font-serif text-xl text-ink-60">Checking…</p>
      <p className="mt-2 text-sm text-ink-60">Every check runs before any payment record exists.</p>
    </div>
  )
  return (
    <div className="card p-5">
      <div className="flex items-center justify-between gap-3">
        <p className="eyebrow">Decision</p>
        <Badge d={run.decision} freeze={run.freeze} />
      </div>
      <h2 className="mt-3 text-[1.35rem] leading-snug">{run.vendor_name || 'Unknown vendor'}</h2>
      <dl className="mt-3 grid grid-cols-[auto_1fr] gap-x-4 gap-y-1.5 text-sm">
        <dt className="text-ink-60">Invoice</dt><dd className="num text-right">{run.invoice_no || run.internal_ref || '–'}</dd>
        <dt className="text-ink-60">PO</dt><dd className="num text-right">{run.po_id || '–'}{run.po_inferred ? <span className="ml-1 font-sans text-xs text-ink-60">(inferred)</span> : ''}</dd>
        <dt className="text-ink-60">Total</dt><dd className="num text-right">{money(run.total, cur)}</dd>
        {run.decision === 'PARTIAL' && <><dt className="text-ink-60">Pay now</dt><dd className="num text-right text-sage-deep">{money(run.payable, cur)}</dd>
          <dt className="text-ink-60">Held</dt><dd className="num text-right text-ochre-deep">{money(run.held, cur)}</dd></>}
      </dl>
      <Reason ex={run.explain} rules={run.rules || []} fallback={run.reason} />
      {run.human_decision && <p className="mt-2 text-xs text-ink-60">Reviewer: {run.human_decision}</p>}
      {run.superseded ? <p className="mt-2 text-xs text-ink-60">Superseded by a later run.</p> : null}
      {run.children?.length > 0 && (
        <ul className="mt-3 space-y-1 text-sm">{run.children.map((c) => <li key={c.run_id} className="flex items-center gap-2"><a className="link num" href={`#/run/${c.run_id}`}>{c.run_id}</a> <Badge d={c.decision} /> <span className="num ml-auto">{money(c.total, cur)}</span></li>)}</ul>
      )}
      <Actions run={run} reload={load} />
    </div>
  )
}

// plain-English reason: one sentence, then one point per rule that drove the decision; raw rule output behind "evidence"

function Reason({ ex, rules, fallback }) {
  const [open, setOpen] = useState(null)
  if (!ex?.headline) return <p className="mt-4 border-t border-ink/10 pt-3 text-sm leading-relaxed text-ink-70">{fallback}</p>
  const byId = Object.fromEntries(rules.map((r) => [r.rule_id, r]))
  const Item = ({ p }) => {
    const r = byId[p.rule_id]
    const k = p.rule_id + p.text
    return (
      <li className="text-[13.5px] leading-snug">
        <div className="flex items-start gap-2">
          <RuleChip id={p.rule_id} sev={p.severity} />
          <span className="min-w-0 flex-1 text-ink">{p.text}</span>
        </div>
        {r && <button type="button" onClick={() => setOpen(open === k ? null : k)} aria-expanded={open === k} className="ml-[46px] mt-0.5 text-[11.5px] text-terracotta-deep underline decoration-dotted underline-offset-2">{open === k ? 'hide evidence' : 'evidence'}</button>}
        {open === k && r && <div className="ml-[46px] mt-1 rounded bg-ivory p-2 text-[11px] text-ink-70"><div className="mb-1"><span className="font-semibold">Rule output:</span> {r.message}</div>
          {r.evidence && Object.keys(r.evidence).length > 0 && <pre className="num overflow-x-auto whitespace-pre-wrap">{JSON.stringify(r.evidence, null, 2)}</pre>}</div>}
      </li>
    )
  }
  return (
    <div className="mt-4 border-t border-ink/10 pt-3">
      <p className="text-[15px] leading-snug text-ink">{ex.headline}</p>
      {ex.points?.length > 0 && <ul className="mt-3 space-y-2.5">{ex.points.map((p) => <Item key={p.rule_id} p={p} />)}</ul>}
      {ex.notes?.length > 0 && <><p className="eyebrow mt-4">Also noted, not blocking</p><ul className="mt-2 space-y-2">{ex.notes.map((p) => <Item key={p.rule_id} p={p} />)}</ul></>}
      {ex.done?.length > 0 && <><p className="eyebrow mt-4">Done automatically</p><ul className="mt-2 space-y-2">{ex.done.map((p) => <Item key={p.rule_id} p={p} />)}</ul></>}
    </div>
  )
}

// ------------------------------------------------------------------ defences
function ruleIcon(r) {
  if (r.passed) return r.evidence?.acted ? [Info, 'text-ink-70', 'acted'] : [Check, 'text-sage-deep', 'passed']
  if (['freeze', 'reject'].includes(r.severity)) return [X, 'text-oxblood', r.severity]
  if (['hold', 'partial'].includes(r.severity)) return [AlertTriangle, 'text-ochre-deep', r.severity]
  return [Info, 'text-ink-60', r.severity]
}

function CheckList({ rules, base = 0, plain = {} }) {
  const reduce = useReducedMotion()
  const [open, setOpen] = useState(null)
  return (
    <ul className="divide-y divide-ink/10">
      {rules.map((r, j) => {
        const [Icon, cls, word] = ruleIcon(r)
        const ev = r.evidence && Object.keys(r.evidence).length > 0
        return (
          <motion.li key={r.rule_id} initial={reduce ? false : { opacity: 0, x: -6 }} animate={{ opacity: 1, x: 0 }} transition={{ delay: base + j * 0.09, duration: 0.25 }} className="py-1.5 text-[13px]">
            <button type="button" disabled={!ev} onClick={() => setOpen(open === r.rule_id ? null : r.rule_id)} aria-expanded={ev ? open === r.rule_id : undefined}
              className="group flex w-full items-start gap-2 text-left disabled:cursor-default" title={ev ? 'Show evidence' : undefined}>
              <Icon size={15} strokeWidth={2} className={`mt-[2px] shrink-0 ${cls}`} aria-hidden />
              <span className="num w-9 shrink-0 text-[12px] text-ink-60">{r.rule_id}</span>
              <span className={`min-w-0 ${r.passed ? 'text-ink-70' : 'font-medium text-ink'}`}><span className="sr-only">{word}: </span>{r.name}<span className="text-ink-60"> · {plain[r.rule_id] || r.message}</span></span>
              {ev && <ChevronDown size={14} className={`ml-auto mt-[3px] shrink-0 text-ink-60 transition-transform group-hover:text-ink ${open === r.rule_id ? 'rotate-180' : ''}`} aria-hidden />}
            </button>
            {open === r.rule_id && <div className="ml-[68px] mt-1.5 rounded bg-ivory p-2 text-[11px] text-ink-70"><div className="mb-1"><span className="font-semibold">Rule output:</span> {r.message}</div>
              <pre className="num overflow-x-auto whitespace-pre-wrap">{JSON.stringify(r.evidence, null, 2)}</pre></div>}
          </motion.li>
        )
      })}
    </ul>
  )
}

function IntakeStrip({ rules, finished, plain = {} }) {
  const failed = rules.filter((r) => !r.passed)
  return (
    <div className="card flex flex-wrap items-center gap-x-5 gap-y-2 px-4 py-3 text-[13px]">
      <span className="flex items-center gap-2 font-serif text-base"><ShieldCheck size={16} strokeWidth={1.5} aria-hidden /> Intake</span>
      {!rules.length ? <span className="text-ink-60">{finished ? 'Not run.' : 'Waiting…'}</span>
        : rules.map((r) => { const [Icon, cls] = ruleIcon(r); return <span key={r.rule_id} className="flex items-center gap-1.5" title={r.message}><Icon size={14} className={cls} aria-hidden /><span className="num text-ink-60">{r.rule_id}</span>{r.name}</span> })}
      {failed.length > 0 && <span className="w-full text-ink-70">{failed.map((r) => plain[r.rule_id] || r.message).join(' ')}</span>}
    </div>
  )
}

function DefenceCard({ d, i, rules, finished, plain }) {
  const [name, q] = DEF[d]
  const fails = rules.filter((r) => !r.passed)
  const worst = fails.some((r) => ['freeze', 'reject'].includes(r.severity)) ? 'oxblood' : fails.some((r) => ['hold', 'partial'].includes(r.severity)) ? 'ochre' : null
  const status = !rules.length ? (finished ? 'not run' : 'waiting') : worst === 'oxblood' ? 'blocked' : worst === 'ochre' ? 'flagged' : 'clear'
  return (
    // a small stack of paper: two sheets peek out behind the card
    <div className="relative pb-2 pr-2">
      <div className="absolute inset-0 translate-x-2 translate-y-2 rounded-lg border border-ink-10 bg-sand" aria-hidden />
      <div className="absolute inset-0 translate-x-1 translate-y-1 rounded-lg border border-ink-10 bg-[#F1EBDF]" aria-hidden />
      <section aria-label={`${d} ${name}`} className={`relative rounded-lg border bg-paper p-4 shadow-[var(--shadow-sheet)] ${worst === 'oxblood' ? 'border-oxblood/50' : worst === 'ochre' ? 'border-ochre' : 'border-ink-10'}`}>
        <header className="flex items-baseline gap-3 border-b border-ink pb-2">
          <span className="num text-sm text-ink-60">{d}</span>
          <h3 className="text-lg leading-tight">{name}</h3>
          <span className={`ml-auto text-[11px] font-semibold uppercase tracking-[.12em] ${worst === 'oxblood' ? 'text-oxblood' : worst === 'ochre' ? 'text-ochre-deep' : status === 'clear' ? 'text-sage-deep' : 'text-ink-60'}`}>{status}</span>
        </header>
        <p className="mt-2 text-xs text-ink-60">{q}</p>
        <div className="mt-2">
          {rules.length ? <CheckList rules={rules} base={i * 0.25} plain={plain} />
            : <p className="py-3 text-sm text-ink-60">{finished ? 'Not run: the decision was reached earlier (for example a certain duplicate or an unreadable file).' : 'Waiting for the reader…'}</p>}
        </div>
      </section>
    </div>
  )
}

// ------------------------------------------------------------------ extracted values
const MONEY_FIELDS = ['subtotal', 'tax_amount', 'total']
const show = (f, v, cur) => (MONEY_FIELDS.includes(f) ? money(v, cur) : f === 'tax_rate' && v !== null && v !== '' ? `${v}%` : fmt(v))

function Fields({ run, res, hl, setHl, cur }) {
  const ext = res.ext || {}
  const prov = res.prov || {}
  const fills = Object.fromEntries((res.fills || []).map((f) => [f.field, f]))
  const corr = Object.fromEntries((res.corrections || []).map((f) => [f.field, f]))
  const rows = FIELDS.filter((f) => getp(ext, f) !== null && getp(ext, f) !== undefined && getp(ext, f) !== '')
  return (
    <section aria-labelledby="fields-h" className="grid gap-8 xl:grid-cols-[minmax(0,1.15fr)_minmax(0,1fr)]">
      <div>
        <div className="mb-3 flex items-end justify-between border-b border-ink pb-2">
          <h2 id="fields-h" className="text-2xl">What was read</h2>
          <p className="text-sm text-ink-60">Select a value to find it on the page.</p>
        </div>
        <div className="overflow-x-auto">
          <table className="ledger">
            <thead><tr><th scope="col">Field</th><th scope="col">Value</th><th scope="col">Source</th></tr></thead>
            <tbody>
              {rows.map((f) => {
                const p = prov[f] || {}
                const src = fills[f]?.source || p.source || 'invoice'
                const v = show(f, getp(ext, f), cur)
                const loc = p.bbox && p.page ? () => setHl({ page: p.page, bbox: p.bbox, key: f, label: fieldLabel(f) }) : null
                return (
                  <tr key={f} className={hl?.key === f ? 'bg-terracotta/[.06]' : ''}>
                    <td className="whitespace-nowrap text-ink-60">{fieldLabel(f)}</td>
                    <td className={MONO.test(f) ? 'num' : ''}>
                      {loc ? <button onClick={loc} className="text-left underline decoration-ink/30 decoration-dotted underline-offset-4 hover:decoration-terracotta">{v}</button> : v}
                      {corr[f] && <span className="ml-2 text-ink-60 line-through" title="value before correction">{show(f, corr[f].from, cur)}</span>}
                    </td>
                    <td className="text-xs">
                      <span className={src === 'invoice' ? 'text-ink-70' : 'font-medium text-terracotta-deep'}>{SRC[src] || src.replace('_', ' ')}</span>
                      {p.grounded ? <span className="text-ink-60"> · on page</span> : src === 'invoice' ? <span className="text-ink-60"> · not located</span> : null}
                      {p.corroborated && <span className="text-ink-60"> · 2 readers agree</span>}
                      {(fills[f] || corr[f]) && <div className="text-ink-60">{(fills[f] || corr[f]).how || (fills[f] || corr[f]).why}</div>}
                    </td>
                  </tr>
                )
              })}
            </tbody>
          </table>
        </div>
      </div>
      <div>
        <div className="mb-3 flex items-end justify-between border-b border-ink pb-2">
          <h2 className="text-2xl">Line items</h2>
          <p className="text-sm text-ink-60">{(ext.line_items || []).length} lines</p>
        </div>
        <div className="overflow-x-auto">
          <table className="ledger">
            <thead><tr><th scope="col">#</th><th scope="col">Description</th><th scope="col" className="n">Qty</th><th scope="col" className="n">Rate ({cur})</th><th scope="col" className="n">Amount ({cur})</th></tr></thead>
            <tbody>{(ext.line_items || []).map((l, i) => {
              const p = prov[`line_items.${i}.amount`] || prov[`line_items.${i}.description`]
              const key = `line ${i + 1}`
              return (
                <tr key={i} className={hl?.key === key ? 'bg-terracotta/[.06]' : ''}>
                  <td className="num text-ink-60">{i + 1}</td>
                  <td>{p?.bbox ? <button onClick={() => setHl({ page: p.page, bbox: p.bbox, key, label: `Line ${i + 1}` })} className="text-left underline decoration-ink/30 decoration-dotted underline-offset-4 hover:decoration-terracotta">{l.description}</button> : l.description}
                    {l.item_code && <span className="num ml-1 text-[11px] text-ink-60">{l.item_code}</span>}</td>
                  <td className="n">{qty(l.quantity)}</td><td className="n">{amount(l.unit_price, cur)}</td><td className="n">{amount(l.amount, cur)}</td>
                </tr>
              )
            })}</tbody>
          </table>
        </div>
        {res.d3?.lines?.length > 0 && <D3Lines lines={res.d3.lines} cur={cur} />}
      </div>
    </section>
  )
}

function D3Lines({ lines, cur }) {
  return (
    <div className="mt-6 overflow-x-auto">
      <h3 className="mb-2 text-lg">3-way match, line by line</h3>
      <table className="ledger min-w-[640px]">
        <thead><tr><th>Line</th><th className="n">Billed</th><th className="n">Received</th><th className="n">Billed before</th><th className="n">Pay qty</th><th className="n">Invoice price</th><th className="n">PO price</th><th className="n">Pay ({cur})</th><th className="n">Held ({cur})</th></tr></thead>
        <tbody>{lines.map((l) => (
          <tr key={l.inv_line} className={l.status === 'ok' ? '' : 'bg-ochre/[.10]'} title={regroup(l.reason, cur)}>
            <td className="num">{l.inv_line}{l.item_code ? <span className="ml-1 text-[11px] text-ink-60">{l.item_code}</span> : null}</td><td className="n">{qty(l.qty_billed)}</td><td className="n">{qty(l.qty_received)}</td>
            <td className="n">{qty(l.billed_before)}</td><td className="n">{qty(l.payable_qty)}</td><td className="n">{amount(l.invoice_price, cur)}</td>
            <td className="n">{amount(l.po_price, cur)}</td><td className="n">{amount(l.payable_net, cur)}</td><td className="n">{amount(l.held_net, cur)}</td>
          </tr>))}</tbody>
      </table>
      {lines.some((l) => l.status !== 'ok') && <ul className="mt-2 space-y-0.5 text-xs text-ink-70">{lines.filter((l) => l.status !== 'ok').map((l) => <li key={l.inv_line}>Line {l.inv_line}: {regroup(l.reason, cur)}</li>)}</ul>}
    </div>
  )
}

// ------------------------------------------------------------------ actions
function Actions({ run, reload }) {
  const t0 = useRef(Date.now())
  const [busy, setBusy] = useState(false)
  const [err, setErr] = useState(null)
  const [done, setDone] = useState(null)
  const elapsed = () => ((Date.now() - t0.current) / 1000).toFixed(1)
  const hasCallback = (run.tasks || []).some((t) => t.type === 'callback' && t.status === 'open')
  const reviewable = run.decision === 'HOLD' && !run.freeze && !run.human_decision && !run.superseded
  if (!hasCallback && !reviewable) return done ? <div role="status" className="mt-4 border-t border-ink/10 pt-3 text-sm text-sage-deep">{done}</div> : null
  async function act(path, fields, okMsg) {
    setBusy(true); setErr(null)
    try { const r = await post(path, fields); setDone(okMsg); await reload(); return r } catch (e) { setErr(e); return null } finally { setBusy(false) }
  }
  return (
    <div className="mt-4 space-y-3 border-t border-ink/10 pt-4">
      <p className="eyebrow">{hasCallback ? 'After the call-back' : 'Reviewer'}</p>
      <div className="flex flex-col gap-2">
        {hasCallback && <>
          <button disabled={busy} onClick={() => act(`/api/runs/${run.run_id}/confirm-bank`, {}, 'Bank change confirmed: vendor master updated and payment released.')} className="btn justify-center bg-sage text-white hover:bg-sage-deep">Vendor confirmed by phone · update master and release</button>
          <button disabled={busy} onClick={() => act(`/api/runs/${run.run_id}/reject-fraud`, {}, 'Rejected as fraud; the vendor contact on file was notified.')} className="btn justify-center bg-oxblood text-white hover:bg-[#6f2323]">Vendor denies · reject as fraud</button>
        </>}
        {reviewable && <>
          <div className="flex gap-2">
            <button disabled={busy} onClick={() => act(`/api/runs/${run.run_id}/review`, { action: 'approve', seconds: elapsed() }, 'Approved by reviewer.')} className="btn flex-1 justify-center bg-sage text-white hover:bg-sage-deep">Approve</button>
            <button disabled={busy} onClick={() => act(`/api/runs/${run.run_id}/review`, { action: 'reject', seconds: elapsed() }, 'Rejected by reviewer.')} className="btn flex-1 justify-center bg-oxblood text-white hover:bg-[#6f2323]">Reject</button>
          </div>
          <EditButton run={run} elapsed={elapsed} busy={busy} setBusy={setBusy} setErr={setErr} />
          {run.sandbox?.ok && <SandboxButton run={run} busy={busy} setBusy={setBusy} setErr={setErr} />}
        </>}
      </div>
      {err && <ErrorBox error={err} title="Action failed" />}
    </div>
  )
}

function SandboxButton({ run, busy, setBusy, setErr }) {
  const what = [!run.sandbox.vendor_known && 'vendor', !run.sandbox.po_known && 'PO'].filter(Boolean).join(' and ')
  async function onboard() {
    setBusy(true); setErr(null)
    try {
      const r = await post(`/api/runs/${run.run_id}/sandbox-onboard`, {})
      if (r.rerun) go('run', r.rerun)
    } catch (e) { setErr(e) } finally { setBusy(false) }
  }
  return (
    <div className="mt-1 border border-dashed border-ink/30 p-3">
      <p className="eyebrow mb-1">Demo convenience</p>
      <button disabled={busy} onClick={onboard} className="btn w-full justify-center border border-ink/40 hover:bg-ink/5">
        Add this {what} to the demo records and re-check
      </button>
      <p className="mt-2 text-xs text-ink-60">
        Held only because the {what} {what.includes(' and ') ? 'are' : 'is'} unknown. This adds a sandbox vendor (name, tax ID and bank from this
        invoice, marked "sandbox, verified by reviewer") and a PO with a goods receipt matching the invoice lines to the demo database, then re-runs
        every check on the same file. Logged in the audit trail, never used in evaluation, removed by Reset demo. Later uploads from this vendor
        are checked against this record (bank changes and duplicates are still caught).
      </p>
    </div>
  )
}

function EditButton({ run, elapsed, busy, setBusy, setErr }) {
  const [open, setOpen] = useState(false)
  const [field, setField] = useState('po_number')
  const [value, setValue] = useState('')
  const num = NUMERIC.includes(field)
  const invalid = !value.trim() || (num && Number.isNaN(Number(value)))
  if (!open) return <button disabled={busy} onClick={() => setOpen(true)} className="btn btn-ghost justify-center">Edit a value and re-check</button>
  return (
    <form className="space-y-2 rounded-md border border-ink-10 bg-ivory p-3 text-sm" onSubmit={async (e) => {
      e.preventDefault(); if (invalid) return
      setBusy(true); setErr(null)
      try {
        const r = await post(`/api/runs/${run.run_id}/review`, { action: 'edit', seconds: elapsed(), edits: JSON.stringify({ [field]: num ? Number(value) : value.trim() }) })
        if (r.rerun) go('run', r.rerun)
      } catch (er) { setErr(er) } finally { setBusy(false) }
    }}>
      <label className="block text-xs text-ink-60" htmlFor="edit-field">Field</label>
      <select id="edit-field" value={field} onChange={(e) => setField(e.target.value)} className="w-full rounded border border-ink-20 bg-paper px-2 py-1.5">
        {FIELDS.map((f) => <option key={f}>{f}</option>)}
      </select>
      <label className="block text-xs text-ink-60" htmlFor="edit-value">Correct value</label>
      <input id="edit-value" value={value} onChange={(e) => setValue(e.target.value)} inputMode={num ? 'decimal' : 'text'} placeholder={num ? 'number, e.g. 1234.50' : 'as printed'} className="num w-full rounded border border-ink-20 bg-paper px-2 py-1.5" />
      <div className="flex gap-2 pt-1">
        <button disabled={busy || invalid} className="btn btn-primary">Re-run all checks</button>
        <button type="button" onClick={() => setOpen(false)} className="btn btn-ghost">Cancel</button>
      </div>
    </form>
  )
}

// ------------------------------------------------------------------ work completed
function Work({ run, cur }) {
  const has = run.payments?.length || run.notifications?.length || run.tasks?.length || run.watches?.length || run.gl?.length
  if (!has) return null
  const Row = ({ k, children }) => <li className="grid grid-cols-[92px_1fr] gap-3 border-b border-ink/10 py-2 text-sm"><span className="eyebrow pt-0.5">{k}</span><div className="min-w-0">{children}</div></li>
  return (
    <section aria-labelledby="work-h">
      <div className="mb-1 flex items-end justify-between border-b border-ink pb-2">
        <h2 id="work-h" className="text-2xl">Work done</h2>
        <a className="link text-sm" href="#/tasks">Open the outbox</a>
      </div>
      <ul>
        {run.payments?.map((p) => <Row key={p.payment_id} k="Payment"><span className="num">{p.payment_id}</span> · {p.status} · <span className="num">{money(p.amount, p.currency || cur)}</span> on <span className="num">{p.scheduled_date}</span>{p.discount ? <> (discount <span className="num">{money(p.discount, p.currency || cur)}</span>)</> : ''} · to the master account ending <span className="num">{String(p.account || '').slice(-4)}</span><div className="text-xs text-ink-60">{p.note}</div></Row>)}
        {run.gl?.length > 0 && <Row k="Ledger"><span className="num text-[13px]">{run.gl.map((g) => `${g.account} ${g.debit ? 'Dr ' + money(g.debit, cur) : 'Cr ' + money(g.credit, cur)}`).join('  ·  ')}</span></Row>}
        {run.watches?.map((w) => <Row key={w.watch_id} k="Watch"><span className="num">{w.watch_id}</span> · {w.kind} · held <span className="num">{money(w.held_amount + (w.held_tax || 0), w.currency || cur)}</span> · {w.status}<div className="text-xs text-ink-60">{regroup(w.note, w.currency || cur)}</div></Row>)}
        {run.notifications?.map((n) => <Row key={n.notif_id} k="Email">“{n.subject}” → {n.to_name}<div className="text-xs text-ink-60">{n.kind} · {n.status}{n.needs_ack ? (n.acked_at ? ' · acknowledged' : ' · awaiting acknowledgement') : ''}</div></Row>)}
        {run.tasks?.map((t) => <Row key={t.task_id} k="Task"><span className="num">{t.task_id}</span> · {t.title} → {t.assignee_name} · {t.status}{t.phone ? <> · <span className="num">{t.phone}</span></> : ''}{t.script && <div className="mt-1 text-xs text-ink-60">{t.script}</div>}</Row>)}
      </ul>
    </section>
  )
}
