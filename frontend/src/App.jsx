import { useEffect, useState } from 'react'
import { FileUp, RotateCcw } from 'lucide-react'
import { Async, Badge, clickable, Empty, ErrorBoundary, ErrorBox, go, money, pct, post, useAction, useApi, useRoute } from './api.jsx'
import RunView from './RunView.jsx'
import Home from './Home.jsx'

const PAGES = [['home', 'Home'], ['run', 'Live run'], ['dashboard', 'Dashboard'], ['review', 'Review'], ['tasks', 'Outbox & tasks'], ['impact', 'Impact'], ['metrics', 'Metrics']]

export default function App() {
  const { page, arg } = useRoute()
  const [tick, setTick] = useState(0)          // bumps after a run finishes or the demo is reset -> lists reload
  const bump = () => setTick((t) => t + 1)
  return (
    <div className="min-h-screen">
      <a href="#main" className="sr-only focus:not-sr-only focus:absolute focus:left-4 focus:top-3 focus:z-50 focus:rounded focus:bg-paper focus:px-3 focus:py-2">Skip to content</a>
      <header className="border-b border-ink/15">
        <div className="mx-auto flex max-w-[1440px] flex-wrap items-center gap-x-8 gap-y-3 px-6 py-4">
          <a href="#/" className="flex items-baseline gap-2" aria-label="InvoicePilot home">
            <span className="font-serif text-[1.45rem] font-[560] tracking-[-0.01em]">InvoicePilot</span>
            <span className="h-1.5 w-1.5 translate-y-[-3px] rounded-full bg-terracotta" aria-hidden />
          </a>
          <nav aria-label="Main" className="order-3 -mx-1 flex w-full gap-1 overflow-x-auto md:order-none md:w-auto">
            {PAGES.map(([k, label]) => (
              <a key={k} href={`#/${k}`} aria-current={page === k ? 'page' : undefined}
                className={`whitespace-nowrap border-b px-2 py-1.5 text-[13.5px] transition-colors ${page === k ? 'border-ink text-ink' : 'border-transparent text-ink-60 hover:text-ink'}`}>{label}</a>
            ))}
          </nav>
          <ResetDemo onReset={() => { bump(); if (page === 'run') go('run') }} />
        </div>
      </header>
      <main id="main" className={page === 'home' ? '' : 'mx-auto max-w-[1440px] px-6 py-8'}>
        <ErrorBoundary resetKey={page + arg}>
          {page === 'home' && <Home />}
          {page === 'run' && <RunPage runId={arg} onDone={bump} />}
          {page === 'dashboard' && <Dashboard tick={tick} />}
          {page === 'review' && <Review tick={tick} />}
          {page === 'tasks' && <Tasks tick={tick} />}
          {page === 'impact' && <Impact tick={tick} />}
          {page === 'metrics' && <Metrics />}
          {!PAGES.some(([k]) => k === page) && <Empty title="Page not found" action={<a className="link" href="#/">Go home</a>} />}
        </ErrorBoundary>
      </main>
    </div>
  )
}

function ResetDemo({ onReset }) {
  const a = useAction()
  const [confirm, setConfirm] = useState(false)
  useEffect(() => { if (a.result) { const t = setTimeout(a.clear, 4000); return () => clearTimeout(t) } }, [a.result]) // eslint-disable-line
  return (
    <div className="ml-auto flex items-center gap-2 text-[13px]">
      {a.result && <span role="status" className="text-sage-deep">Demo reset: clean snapshot restored.</span>}
      {a.error && <span role="alert" className="text-oxblood">Reset failed: {a.error.message}</span>}
      {confirm ? <>
        <span className="hidden text-ink-70 lg:inline">Clear demo runs, payments, outbox and clock?</span>
        <button disabled={a.busy} onClick={async () => { setConfirm(false); if (await a.run(() => post('/api/demo/reset'))) onReset() }} className="btn btn-primary !px-3 !py-1.5 text-[13px]">Yes, reset</button>
        <button onClick={() => setConfirm(false)} className="btn btn-ghost !px-3 !py-1.5 text-[13px]">Cancel</button>
      </> : <button disabled={a.busy} onClick={() => setConfirm(true)} className="btn btn-ghost !px-3 !py-1.5 text-[13px]"><RotateCcw size={14} strokeWidth={1.5} aria-hidden />{a.busy ? 'Resetting…' : 'Reset demo'}</button>}
    </div>
  )
}

// ------------------------------------------------------------------ Run
const GROUPS = [
  ['Happy path', (c) => c.scenario.startsWith('happy') || c.scenario.includes('recurring')],
  ['D1 Duplicates', (c) => c.scenario.startsWith('d1') && !c.scenario.includes('recurring')],
  ['D2 Bank fraud', (c) => c.scenario.startsWith('d2')],
  ['D3 Over-billing', (c) => c.scenario.startsWith('d3')],
  ['D4 Messy data', (c) => c.scenario.startsWith('d4')],
]
const ACCEPT = ['.pdf', '.png', '.jpg', '.jpeg']

function RunPage({ runId, onDone }) {
  const cases = useApi('/api/demo/cases')
  const [file, setFile] = useState(null)
  const [sender, setSender] = useState('')
  const [fileErr, setFileErr] = useState(null)
  const up = useAction()
  const demo = useAction()
  const [pending, setPending] = useState(null)

  function pick(f) {
    setFileErr(null); setFile(null)
    if (!f) return
    if (!ACCEPT.some((x) => f.name.toLowerCase().endsWith(x))) return setFileErr('Choose a PDF, PNG or JPG file.')
    if (f.size > 25 * 1024 * 1024) return setFileErr('File is larger than 25 MB.')
    setFile(f)
  }
  async function upload() {
    const r = await up.run(() => post('/api/process', { file, sender_email: sender.trim() }))
    if (r?.run_id) go('run', r.run_id)
  }
  async function runDemo(c) {
    setPending(c.case_id)
    const r = await demo.run(() => post(`/api/demo/run/${c.case_id}`))
    setPending(null)
    if (r?.run_id) go('run', r.run_id)
  }
  const list = cases.data || []
  const grouped = GROUPS.map(([g, f]) => [g, list.filter(f)])
  const other = list.filter((c) => !GROUPS.some(([, f]) => f(c)))
  if (other.length) grouped.push(['Other', other])
  return (
    <div className="space-y-10">
      <header className="grid gap-8 lg:grid-cols-[minmax(0,1fr)_340px]">
        <section aria-labelledby="demo-h">
          <p className="eyebrow">Live run</p>
          <h1 id="demo-h" className="mt-2 text-[2.1rem] leading-tight">Pick an invoice and watch it get decided.</h1>
          <p className="mt-2 max-w-2xl text-sm text-ink-60">Sixteen demo invoices, each built to trip one defence. They are separate from the evaluation set; expected outcomes are in docs/demo_script.md.</p>
          {demo.error && <div className="mt-3"><ErrorBox error={demo.error} title="Could not start the demo" /></div>}
          <div className="mt-5">
            <Async q={cases} label="Loading demo cases…">{() => list.length === 0
              ? <Empty title="No demo invoices found" hint="data/demo/files is empty on this server. Run the generator (make data) to create them." />
              : <dl className="border-t border-ink">
                {grouped.filter(([, cs]) => cs.length).map(([g, cs]) => (
                  <div key={g} className="grid gap-2 border-b border-ink/10 py-2.5 sm:grid-cols-[150px_1fr]">
                    <dt className="pt-1 text-[13px] font-medium text-ink-70">{g}</dt>
                    <dd className="flex flex-wrap gap-1.5">
                      {cs.map((c) => (
                        <button key={c.case_id} disabled={!!pending} title={`${c.template} · expected ${c.expected}`} onClick={() => runDemo(c)}
                          className="group rounded-[6px] border border-ink-10 bg-paper px-2.5 py-1 text-[13px] text-ink transition hover:-translate-y-px hover:border-ink hover:shadow-[0_6px_14px_-10px_rgba(30,28,25,.5)] disabled:opacity-50">
                          {pending === c.case_id ? 'Starting…' : c.scenario.replace(/^(d\d(neg)?-|happy-)/, '').replace(/-/g, ' ')}<span className="num ml-1.5 text-[11px] text-ink-60">{c.format}</span></button>
                      ))}
                    </dd>
                  </div>
                ))}
              </dl>}
            </Async>
          </div>
        </section>
        <section aria-labelledby="up-h" className="card self-start p-5">
          <h2 id="up-h" className="flex items-center gap-2 text-lg"><FileUp size={18} strokeWidth={1.5} aria-hidden /> Your own invoice</h2>
          <label className="mt-3 block text-[13px] text-ink-70">PDF, PNG or JPG, up to 25 MB
            <input type="file" accept={ACCEPT.join(',')} onChange={(e) => pick(e.target.files[0])} className="mt-1.5 block w-full text-[13px] file:mr-3 file:rounded-[6px] file:border file:border-ink file:bg-transparent file:px-3 file:py-1.5 file:text-[13px] file:text-ink hover:file:bg-ink hover:file:text-ivory" />
          </label>
          {fileErr && <div role="alert" className="mt-1 text-[13px] text-oxblood">{fileErr}</div>}
          <label className="mt-3 block text-[13px] text-ink-70">Sender email <span className="text-ink-60">(optional; for the look-alike domain check)</span>
            <input type="email" value={sender} onChange={(e) => setSender(e.target.value)} placeholder="accounts@vendor.com" className="mt-1.5 w-full rounded-[6px] border border-ink-20 bg-paper px-2.5 py-1.5 text-[13px] placeholder:text-ink-60" />
          </label>
          <button onClick={upload} disabled={!file || up.busy} className="btn btn-primary mt-4 w-full justify-center">{up.busy ? 'Uploading…' : 'Read and decide'}</button>
          {up.error && <div className="mt-3"><ErrorBox error={up.error} title="Upload failed" /></div>}
        </section>
      </header>
      {runId ? <RunView key={runId} runId={runId} onDone={onDone} />
        : <Empty title="No invoice selected yet" hint="Press a demo invoice or upload your own. The run streams here stage by stage, then shows the decision, the rule behind it and the work done." />}
    </div>
  )
}

// ------------------------------------------------------------------ Dashboard
function useDebounced(v, ms = 300) {
  const [d, setD] = useState(v)
  useEffect(() => { const t = setTimeout(() => setD(v), ms); return () => clearTimeout(t) }, [v, ms])
  return d
}

function Dashboard({ tick }) {
  const [dec, setDec] = useState('')
  const [q, setQ] = useState('')
  const dq = useDebounced(q)
  const runs = useApi(`/api/runs?${new URLSearchParams({ ...(dec && { decision: dec }), ...(dq && { q: dq }) })}`, [tick])
  return (
    <section aria-labelledby="dash-h" className="rounded-lg border bg-white p-3">
      <h2 id="dash-h" className="sr-only">Run history</h2>
      <div className="mb-3 flex flex-wrap items-center gap-2 text-xs">
        <div role="group" aria-label="Filter by decision" className="flex flex-wrap gap-1">
          {['', 'APPROVED', 'PARTIAL', 'HOLD', 'REJECTED', 'SPLIT'].map((d) => <button key={d} aria-pressed={dec === d} onClick={() => setDec(d)} className={`rounded px-2 py-1 ${dec === d ? 'bg-slate-900 text-white' : 'bg-slate-100'}`}>{d || 'All'}</button>)}
        </div>
        <label className="ml-2">Search <input type="search" value={q} onChange={(e) => setQ(e.target.value)} placeholder="invoice no / file / reason" className="rounded border px-2 py-1" /></label>
        <a href="/api/export/payments.csv" download className="ml-auto rounded border px-2 py-1">Export payments CSV</a>
        <a href="/api/export/payments.json" download className="rounded border px-2 py-1">JSON</a>
      </div>
      <Async q={runs} label="Loading runs…">{(rows) => rows.length === 0
        ? (dec || dq ? <Empty title="No runs match these filters" action={<button className="underline" onClick={() => { setDec(''); setQ('') }}>Clear filters</button>} />
          : <Empty title="No runs yet" hint="Process an invoice or run a demo case; every run appears here with its decision and reason." action={<a className="underline" href="#/run">Go to Run</a>} />)
        : <div className="overflow-x-auto"><table className="w-full min-w-[900px] text-xs">
          <thead className="text-left text-slate-500"><tr><th scope="col">Run</th><th scope="col">Time</th><th scope="col">Vendor</th><th scope="col">Invoice</th><th scope="col">PO</th><th scope="col" className="text-right">Total</th><th scope="col" className="text-right">Payable</th><th scope="col">Decision</th><th scope="col">Reason</th><th scope="col" className="text-right">Latency</th></tr></thead>
          <tbody>{rows.map((r) => (
            <tr key={r.run_id} {...clickable(() => go('run', r.run_id))} className="cursor-pointer border-t hover:bg-slate-50 focus:bg-slate-100 focus:outline-none">
              <td className="py-1 font-mono">{r.run_id}</td><td>{r.created_at?.slice(11, 19)}</td><td>{r.vendor_name || '–'}</td><td>{r.invoice_no || r.internal_ref || '–'}</td>
              <td>{r.po_id || '–'}{r.po_inferred ? ' (inferred)' : ''}</td><td className="text-right font-mono">{money(r.total, r.currency)}</td><td className="text-right font-mono">{money(r.payable)}</td>
              <td><Badge d={r.decision} freeze={r.freeze} /></td><td className="max-w-md truncate" title={r.reason}>{r.reason}</td><td className="text-right">{r.timings?.total ? `${(r.timings.total / 1000).toFixed(1)} s` : ''}</td>
            </tr>))}</tbody>
        </table></div>}
      </Async>
    </section>
  )
}

// ------------------------------------------------------------------ Review
function Review({ tick }) {
  const q = useApi('/api/review', [tick])
  return (
    <section aria-labelledby="rev-h" className="rounded-lg border bg-white p-3">
      <div className="mb-2 flex items-center gap-2">
        <h2 id="rev-h" className="text-sm font-semibold">Review queue</h2>
        <span className="text-xs text-slate-500">{q.data ? `${q.data.length} on hold · open one to Approve / Edit / Reject; reviewer time is recorded` : ''}</span>
        <button onClick={q.reload} className="ml-auto rounded border px-2 py-0.5 text-xs">Refresh</button>
      </div>
      <Async q={q} label="Loading review queue…">{(rows) => rows.length === 0
        ? <Empty title="Nothing waiting for review" hint="Invoices that need a human (HOLD, or FROZEN for bank-detail risk) appear here. Try the demo cases 'near-date-shift' or 'no-po-two-candidates'." />
        : rows.map((r) => (
          <div key={r.run_id} {...clickable(() => go('run', r.run_id))} className="cursor-pointer border-t py-2 text-xs hover:bg-slate-50 focus:bg-slate-100 focus:outline-none">
            <Badge d={r.decision} freeze={r.freeze} /> <b>{r.vendor_name || 'Unknown vendor'}</b> {r.invoice_no || r.internal_ref} · <span className="font-mono">{money(r.total, r.currency)}</span>
            <div className="text-slate-600">{r.reason}</div>
          </div>))}
      </Async>
    </section>
  )
}

// ------------------------------------------------------------------ Tasks & Outbox
function Tasks({ tick }) {
  const t = useApi('/api/tasks', [tick])
  const ob = useApi('/api/outbox', [tick])
  const [sel, setSel] = useState(null)
  const act = useAction()
  const [msg, setMsg] = useState(null)
  const reload = () => { t.reload(); ob.reload() }
  const openWatches = (t.data?.watches || []).filter((w) => w.status === 'open' && w.kind === 'grn')
  const [grn, setGrn] = useState({ po_id: '', line_no: '', qty: '' })
  const grnOk = grn.po_id.trim() && Number(grn.line_no) >= 1 && Number(grn.qty) > 0

  async function adv(h) {
    const r = await act.run(() => post('/api/clock/advance', { hours: h }))
    if (r) { setMsg(`Clock moved to ${r.clock}. Follow-ups sent: ${r.followups.length}${r.followups.length ? ' (' + r.followups.map((f) => f.kind).join(', ') + ')' : ''}.`); reload() }
  }
  return (
    <div className="grid grid-cols-12 gap-4">
      <div className="col-span-12 space-y-4 lg:col-span-5">
        <section aria-labelledby="clk-h" className="rounded-lg border bg-white p-3 text-xs">
          <div className="mb-2 flex flex-wrap items-center gap-2"><h2 id="clk-h" className="text-sm font-semibold">Simulated clock</h2> <span className="font-mono">{t.data?.clock || '…'}</span>
            <button disabled={act.busy} onClick={() => adv(24)} className="rounded border px-2 py-1">+24 h</button>
            <button disabled={act.busy} onClick={() => adv(72)} className="rounded border px-2 py-1">+3 days</button>
            <button disabled={act.busy} onClick={async () => { const r = await act.run(() => post('/api/digest')); if (r) { setMsg(r.sent ? 'AP digest sent (see the Outbox).' : 'Nothing new for the AP digest.'); reload() } }} className="rounded border px-2 py-1">Send AP digest</button></div>
          {msg && <div role="status" className="mb-2 rounded bg-emerald-50 p-2 text-emerald-800">{msg}</div>}
          {act.error && <div className="mb-2"><ErrorBox error={act.error} title="Action failed" /></div>}
          <h3 className="mb-1 font-semibold">Post a goods receipt (GRN): releases matching watches</h3>
          <form className="flex flex-wrap items-end gap-1" onSubmit={async (e) => {
            e.preventDefault(); if (!grnOk) return
            const r = await act.run(() => post('/api/grn', grn))
            if (r) { setMsg(`GRN posted for ${grn.po_id} line ${grn.line_no}. Released ${r.released.length} watch(es).`); reload() }
          }}>
            <label>PO<input list="grn-pos" required value={grn.po_id} onChange={(e) => setGrn({ ...grn, po_id: e.target.value })} className="ml-1 w-28 rounded border px-1 py-0.5" /></label>
            <datalist id="grn-pos">{[...new Set(openWatches.map((w) => w.po_id))].map((p) => <option key={p} value={p} />)}</datalist>
            <label>Line<input type="number" min="1" required value={grn.line_no} onChange={(e) => setGrn({ ...grn, line_no: e.target.value })} className="ml-1 w-14 rounded border px-1 py-0.5" /></label>
            <label>Qty<input type="number" min="0" step="any" required value={grn.qty} onChange={(e) => setGrn({ ...grn, qty: e.target.value })} className="ml-1 w-16 rounded border px-1 py-0.5" /></label>
            <button disabled={!grnOk || act.busy} className="rounded bg-slate-900 px-2 py-1 text-white disabled:opacity-40">Post GRN</button>
          </form>
          {openWatches.length > 0 && <div className="mt-1 text-slate-500">Open GRN watches: {openWatches.map((w) =>
            <button key={w.watch_id} type="button" className="mr-1 underline" onClick={() => setGrn({ po_id: w.po_id, line_no: String(w.line_no ?? 1), qty: String(w.qty_needed ?? '') })}>{w.po_id} line {w.line_no} (needs {w.qty_needed})</button>)}</div>}
        </section>
        <section aria-labelledby="task-h" className="rounded-lg border bg-white p-3 text-xs">
          <h2 id="task-h" className="mb-2 text-sm font-semibold">Tasks</h2>
          <Async q={t} label="Loading tasks…">{(d) => <>
            {d.tasks.length === 0 ? <div className="text-slate-500">No tasks yet. Review, call-back and warehouse tasks appear here when a run needs a person.</div>
              : d.tasks.map((x) => (
                <div key={x.task_id} className="border-t py-1.5"><b className="font-mono">{x.task_id}</b> <span className={x.status === 'open' ? 'text-orange-700' : 'text-emerald-700'}>{x.status}</span>{x.escalated_at ? ' · escalated' : ''} · {x.type} → {x.assignee_name}{x.phone ? ` · tel ${x.phone}` : ''}
                  <div><a className="text-slate-700 underline-offset-2 hover:underline" href={`#/run/${x.run_id}`}>{x.title}</a></div>{x.script && <div className="text-slate-500">{x.script}</div>}</div>))}
            <h3 className="mb-1 mt-3 text-sm font-semibold">Watches</h3>
            {d.watches.length === 0 ? <div className="text-slate-500">No watches. A PARTIAL decision holds money behind a GRN or credit-note watch, listed here.</div>
              : d.watches.map((w) => <div key={w.watch_id} className="border-t py-1"><b className="font-mono">{w.watch_id}</b> {w.kind} · {w.po_id} line {w.line_no ?? '–'} · need {w.qty_needed ?? '–'} · held <span className="font-mono">{money(w.held_amount)}</span> · <span className={w.status === 'open' ? 'text-orange-700' : 'text-emerald-700'}>{w.status}</span> · {w.note}</div>)}
          </>}</Async>
        </section>
      </div>
      <section aria-labelledby="ob-h" className="col-span-12 rounded-lg border bg-white p-3 text-xs lg:col-span-7">
        <h2 id="ob-h" className="mb-2 text-sm font-semibold">Outbox <span className="font-normal text-slate-500">(every email; real sends go only to plus-addresses of the test inbox; anything else is blocked by the allow-list)</span></h2>
        <Async q={ob} label="Loading outbox…">{(rows) => rows.length === 0
          ? <Empty title="No emails yet" hint="Vendor replies, controller alerts, credit-note requests and digests are recorded here, whether they were sent, logged or blocked." />
          : rows.map((n) => (
            <div key={n.notif_id} className="border-t">
              <button aria-expanded={sel === n.notif_id} onClick={() => setSel(sel === n.notif_id ? null : n.notif_id)} className="w-full py-1.5 text-left hover:bg-slate-50">
                <span className={`mr-1 rounded px-1 ${n.status === 'sent' ? 'bg-emerald-100 text-emerald-800' : n.status === 'blocked' || n.status === 'failed' ? 'bg-rose-100 text-rose-800' : 'bg-slate-100'}`}>{n.status}</span>
                <b>{n.kind}</b> → {n.to_name} &lt;{n.to_email}&gt; · {n.created_at?.slice(0, 16)} {n.needs_ack ? (n.acked_at ? '· acked' : '· awaiting ack') : ''}
                <div>{n.subject}</div>
              </button>
              {sel === n.notif_id && <pre className="mb-2 whitespace-pre-wrap rounded bg-slate-50 p-2 font-sans">{n.body}{n.error ? `\n\n[transport error: ${n.error}]` : ''}</pre>}
            </div>))}
        </Async>
      </section>
    </div>
  )
}

// ------------------------------------------------------------------ Impact
function Impact({ tick }) {
  const q = useApi('/api/impact', [tick])
  const card = (label, v, sub) => <div key={label} className="rounded-lg border bg-white p-4"><div className="text-xs text-slate-500">{label}</div><div className="font-mono text-2xl font-semibold">{v}</div>{sub && <div className="text-xs text-slate-500">{sub}</div>}</div>
  return (
    <Async q={q} label="Loading impact…">{(m) => <>
      {!m.processed && <div className="mb-3"><Empty title="No invoices processed yet" hint="These numbers fill in as you run invoices: money not paid twice, payments frozen for bank-detail risk, over-billing held." action={<a className="underline" href="#/run">Run a demo</a>} /></div>}
      <div className="grid grid-cols-2 gap-3 md:grid-cols-4">
        {card('Invoices processed', m.processed ?? 0, `${m.straight_through ?? 0} straight-through`)}
        {card('Duplicates blocked', money(m.duplicates_blocked), 'amount not paid twice')}
        {card('Frozen (bank-detail risk)', money(m.frozen), 'until verified by phone')}
        {card('Over-billing held', money(m.overbilling_held), 'released only on GRN / credit note')}
        {card('Values auto-filled', m.values_filled ?? 0, 'from trusted data, labelled')}
        {card('Auto-corrections', m.corrections ?? 0, 'unique candidate only')}
        {card('Human reviews', m.reviews ?? 0, m.reviews ? `avg ${m.avg_review_s} s` : 'none yet')}
        {card('Median latency', m.median_latency_s ? `${m.median_latency_s} s` : '–', 'per invoice')}
        {card('Emails', m.emails ?? 0, `${m.emails_sent ?? 0} delivered to test inbox`)}
        {card('Open tasks / watches', `${m.open_tasks ?? 0} / ${m.open_watches ?? 0}`)}
      </div>
    </>}</Async>
  )
}

// ------------------------------------------------------------------ Metrics
function Metrics() {
  const q = useApi('/api/metrics')
  const [split, setSplit] = useState(null)
  return (
    <Async q={q} label="Loading metrics…">{(m) => {
      const splits = m.splits || {}
      const keys = Object.keys(splits).sort((a, b) => (a === 'test' ? -1 : b === 'test' ? 1 : a.localeCompare(b)))
      if (!keys.length) return <Empty title="No evaluation results yet" hint="Metrics are computed only by `make eval` (results/metrics.json). Run it, then reload this page." />
      const k = split && splits[split] ? split : keys[0]
      return <MetricsSplit s={splits[k]} k={k} keys={keys} setSplit={setSplit} readers={m.readers} fatura={m.fatura} />
    }}</Async>
  )
}

function MetricsSplit({ s, k, keys, setSplit, readers, fatura }) {
  const ci = (c) => (c && c[0] !== null && c[0] !== undefined ? `[${pct(c[0])}, ${pct(c[1])}]` : '')
  const t1 = s.table1 || {}
  const cv = s.coverage
  const v = (o, f) => (o ? f(o) : '–')
  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-center gap-2 text-xs">
        <div role="group" aria-label="Split" className="flex gap-1">{keys.map((x) => <button key={x} aria-pressed={x === k} onClick={() => setSplit(x)} className={`rounded px-2 py-1 ${x === k ? 'bg-slate-900 text-white' : 'bg-white'}`}>{x}</button>)}</div>
        <span className="text-slate-500">Computed only by <code>make eval</code> → results/metrics.json · <a className="underline" href="/api/metrics/report" target="_blank" rel="noreferrer">full report</a></span>
      </div>
      {cv && cv.evaluated !== cv.in_set && <div role="note" className="rounded-lg border border-amber-300 bg-amber-50 p-3 text-xs text-amber-900">
        <b>Partial results.</b> {cv.evaluated} of {cv.in_set} cases evaluated ({cv.deferred} deferred for free-tier quota or network, {cv.not_run} not run yet). Numbers will change.</div>}
      <div className="grid grid-cols-2 gap-3 md:grid-cols-4">
        {[['Field accuracy', v(t1.field_accuracy, (o) => pct(o.value)), v(t1.field_accuracy, (o) => `${ci(o.ci95)} · n=${o.n}`)],
          ['Decision accuracy', v(t1.decision_accuracy, (o) => pct(o.value)), v(t1.decision_accuracy, (o) => `${ci(o.ci95)} · n=${o.n}`)],
          ['False approvals', v(t1.false_approvals, (o) => o.value), v(t1.false_approvals, (o) => `of ${o.n_negatives} should-not-pay · 95% upper ${pct(o.upper95_rule_of_three)}`)],
          ['Auto-correction precision', v(t1.autocorrection_precision, (o) => pct(o.value)), v(t1.autocorrection_precision, (o) => `${o.correct}/${o.made}`)],
          ['Missing-field recovery', v(t1.missing_field_recovery, (o) => pct(o.value)), v(t1.missing_field_recovery, (o) => `${o.recovered}/${o.expected}`)],
          ['Straight-through', v(t1.straight_through, (o) => pct(o.value)), v(t1.straight_through, (o) => `${o.k}/${o.n}`)],
          ['Latency text p50/p95', v(t1.latency_s, (o) => `${o.text_p50 ?? '–'} / ${o.text_p95 ?? '–'} s`), 'live calls only'],
          ['Latency scan p50/p95', v(t1.latency_s, (o) => `${o.scan_p50 ?? '–'} / ${o.scan_p95 ?? '–'} s`), 'live calls only'],
        ].map(([a, b, c]) => <div key={a} className="rounded-lg border bg-white p-3"><div className="text-xs text-slate-500">{a}</div><div className="font-mono text-xl font-semibold">{b}</div><div className="text-[11px] text-slate-500">{c}</div></div>)}
      </div>
      <Table title="Per defence" rows={s.table2} cols={['positives', 'precision', 'recall', 'f1', 'hard_negatives', 'hard_negative_pass']} />
      <Table title="Per defect type" rows={s.table3} cols={['n', 'decision_acc', 'field_acc', 'false_approvals']} />
      <Table title="Per format" rows={s.table4?.format} cols={['n', 'decision_acc', 'field_acc', 'false_approvals']} />
      <Table title="Per currency" rows={s.table4?.currency} cols={['n', 'decision_acc', 'field_acc', 'false_approvals']} />
      <Table title="Seen vs unseen templates" rows={s.table5?.templates} cols={['n', 'decision_acc', 'field_acc', 'false_approvals']} />
      {readers ? <Table title="Reader benchmark (dev scans)" rows={Object.fromEntries(Object.entries(readers).filter(([x]) => x !== '_meta'))} cols={['cases', 'field_accuracy', 'cer', 'latency_p50_s', 'failures']} />
        : <Empty title="Reader benchmark not run yet" hint="`make bench` compares OCR engines and vision models on the dev scans." />}
      {fatura ? <Table title="FATURA (external, field accuracy only)" rows={Object.fromEntries(Object.entries(fatura).filter(([x]) => x !== '_meta'))} cols={['invoices', 'fields', 'field_accuracy']} />
        : <Empty title="FATURA check not run yet" hint="`python -m eval.fatura run` reads 200 FATURA invoices (CC BY 4.0), clean and degraded." />}
      {s.confusion && <div className="overflow-x-auto rounded-lg border bg-white p-3 text-xs"><h3 className="mb-2 text-sm font-semibold">Confusion matrix (rows expected, columns got)</h3>
        <table><thead><tr><th></th>{['APPROVED', 'PARTIAL', 'HOLD', 'REJECTED', 'SPLIT', 'ERROR'].map((g) => <th key={g} scope="col" className="px-3 font-normal text-slate-500">{g}</th>)}</tr></thead>
          <tbody>{Object.entries(s.confusion).map(([e, row]) => <tr key={e}><th scope="row" className="pr-3 text-left">{e}</th>{['APPROVED', 'PARTIAL', 'HOLD', 'REJECTED', 'SPLIT', 'ERROR'].map((g) => <td key={g} className={`px-3 py-1 text-center font-mono ${e === g ? 'bg-emerald-50 font-semibold' : row[g] ? 'bg-rose-50' : ''}`}>{row[g] || ''}</td>)}</tr>)}</tbody></table></div>}
      <div className="rounded-lg border bg-white p-3 text-xs"><h3 className="mb-2 text-sm font-semibold">Error analysis ({s.errors?.length || 0})</h3>
        {!s.errors?.length ? <div className="text-slate-500">No decision errors in this split.</div>
          : s.errors.map((e) => <div key={e.case_id} className="border-t py-1"><b className="font-mono">{e.case_id}</b> expected {e.expected}, got {e.got} · {e.reason}</div>)}</div>
    </div>
  )
}

const COUNT_COLS = ['n', 'positives', 'hard_negatives', 'false_approvals', 'cases', 'invoices', 'fields', 'failures', 'latency_p50_s']
function Table({ title, rows, cols }) {
  if (!rows || !Object.keys(rows).length) return null
  return (
    <div className="overflow-x-auto rounded-lg border bg-white p-3 text-xs">
      <h3 className="mb-2 text-sm font-semibold">{title}</h3>
      <table className="w-full"><thead className="text-slate-500"><tr><th></th>{cols.map((c) => <th key={c} scope="col" className="text-right font-normal">{c.replace(/_/g, ' ')}</th>)}</tr></thead>
        <tbody>{Object.entries(rows).map(([k, r]) => <tr key={k} className="border-t"><th scope="row" className="py-1 text-left font-medium">{k}</th>{cols.map((c) => <td key={c} className="text-right font-mono">{typeof r[c] === 'number' && !COUNT_COLS.includes(c) ? pct(r[c]) : r[c] ?? '–'}</td>)}</tr>)}</tbody></table>
    </div>
  )
}
