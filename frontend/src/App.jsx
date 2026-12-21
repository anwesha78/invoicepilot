import { useEffect, useState } from 'react'
import { Badge, get, money, post } from './api.jsx'
import RunView from './RunView.jsx'

const TABS = ['Run', 'Dashboard', 'Review', 'Tasks & Outbox', 'Impact', 'Metrics']

export default function App() {
  const [tab, setTab] = useState('Run')
  const [runId, setRunId] = useState(null)
  const [tick, setTick] = useState(0)
  useEffect(() => {
    const h = (e) => { setRunId(e.detail); setTab('Run') }
    window.addEventListener('open-run', h)
    return () => window.removeEventListener('open-run', h)
  }, [])
  const open = (id) => { setRunId(id); setTab('Run') }
  return (
    <div className="mx-auto max-w-[1600px] p-4">
      <header className="mb-4 flex flex-wrap items-center gap-4">
        <div>
          <div className="text-lg font-bold">InvoicePilot</div>
          <div className="text-xs text-slate-500">Invoice PDF → decision. AI reads; arithmetic and grounding verify; deterministic rules decide.</div>
        </div>
        <nav className="flex gap-1">
          {TABS.map((t) => (
            <button key={t} onClick={() => setTab(t)} className={`rounded px-3 py-1.5 text-sm ${tab === t ? 'bg-slate-900 text-white' : 'bg-white hover:bg-slate-100'}`}>{t}</button>
          ))}
        </nav>
      </header>
      {tab === 'Run' && <RunPage runId={runId} setRunId={setRunId} onDone={() => setTick(tick + 1)} />}
      {tab === 'Dashboard' && <Dashboard open={open} tick={tick} />}
      {tab === 'Review' && <Review open={open} />}
      {tab === 'Tasks & Outbox' && <Tasks open={open} />}
      {tab === 'Impact' && <Impact />}
      {tab === 'Metrics' && <Metrics />}
    </div>
  )
}

function RunPage({ runId, setRunId, onDone }) {
  const [cases, setCases] = useState([])
  const [file, setFile] = useState(null)
  const [sender, setSender] = useState('')
  const [msg, setMsg] = useState('')
  useEffect(() => { get('/api/demo/cases').then(setCases).catch(() => {}) }, [])
  async function upload() {
    if (!file) return
    const fd = new FormData(); fd.append('file', file); if (sender) fd.append('sender_email', sender)
    const r = await (await fetch('/api/process', { method: 'POST', body: fd })).json()
    setRunId(r.run_id)
  }
  const groups = { 'Happy path': (c) => c.scenario.startsWith('happy') || c.scenario.includes('recurring'), D1: (c) => c.scenario.startsWith('d1') && !c.scenario.includes('recurring'),
    D2: (c) => c.scenario.startsWith('d2'), D3: (c) => c.scenario.startsWith('d3'), D4: (c) => c.scenario.startsWith('d4') }
  return (
    <div className="space-y-4">
      <div className="grid grid-cols-12 gap-4">
        <div className="col-span-12 rounded-lg border bg-white p-3 lg:col-span-4">
          <div className="mb-2 text-sm font-semibold">Upload an invoice</div>
          <input type="file" accept=".pdf,.png,.jpg,.jpeg" onChange={(e) => setFile(e.target.files[0])} className="text-xs" />
          <input value={sender} onChange={(e) => setSender(e.target.value)} placeholder="sender email (optional, used by D2.4)" className="mt-2 w-full rounded border px-2 py-1 text-xs" />
          <button onClick={upload} disabled={!file} className="mt-2 rounded bg-slate-900 px-3 py-1.5 text-xs font-medium text-white disabled:opacity-40">Process</button>
        </div>
        <div className="col-span-12 rounded-lg border bg-white p-3 lg:col-span-8">
          <div className="mb-2 flex items-center justify-between">
            <div className="text-sm font-semibold">Demo invoices <span className="font-normal text-slate-500">(separate from the evaluation set; see docs/demo_script.md)</span></div>
            <button onClick={async () => { await post('/api/demo/reset'); setMsg('Demo reset: clean snapshot restored.'); setRunId(null) }} className="rounded border px-2 py-1 text-xs">Reset demo</button>
          </div>
          {msg && <div className="mb-2 text-xs text-emerald-700">{msg}</div>}
          <div className="space-y-1.5">
            {Object.entries(groups).map(([g, f]) => (
              <div key={g} className="flex flex-wrap items-center gap-1.5">
                <span className="w-20 text-xs font-semibold text-slate-500">{g}</span>
                {cases.filter(f).map((c) => (
                  <button key={c.case_id} title={`${c.format} · ${c.template} · expected ${c.expected}`} onClick={async () => { const r = await post(`/api/demo/run/${c.case_id}`); setRunId(r.run_id) }}
                    className="rounded border bg-slate-50 px-2 py-1 text-xs hover:bg-slate-100">{c.scenario.replace(/^(d\d(neg)?-|happy-)/, '')} <span className="text-slate-400">· {c.format}</span></button>
                ))}
              </div>
            ))}
          </div>
        </div>
      </div>
      {runId ? <RunView runId={runId} onDone={onDone} /> : <div className="rounded-lg border border-dashed bg-white p-10 text-center text-sm text-slate-400">Upload an invoice or press a demo button.</div>}
    </div>
  )
}

function Dashboard({ open, tick }) {
  const [rows, setRows] = useState([])
  const [dec, setDec] = useState('')
  const [q, setQ] = useState('')
  useEffect(() => { get(`/api/runs?${new URLSearchParams({ ...(dec && { decision: dec }), ...(q && { q }) })}`).then(setRows) }, [dec, q, tick])
  return (
    <div className="rounded-lg border bg-white p-3">
      <div className="mb-3 flex flex-wrap gap-2 text-xs">
        {['', 'APPROVED', 'PARTIAL', 'HOLD', 'REJECTED', 'SPLIT'].map((d) => <button key={d} onClick={() => setDec(d)} className={`rounded px-2 py-1 ${dec === d ? 'bg-slate-900 text-white' : 'bg-slate-100'}`}>{d || 'All'}</button>)}
        <input value={q} onChange={(e) => setQ(e.target.value)} placeholder="search invoice no / file / reason" className="ml-2 rounded border px-2 py-1" />
        <a href="/api/export/payments.csv" className="ml-auto rounded border px-2 py-1">Export payments CSV</a>
        <a href="/api/export/payments.json" className="rounded border px-2 py-1">JSON</a>
      </div>
      <table className="w-full text-xs">
        <thead className="text-left text-slate-500"><tr><th>Run</th><th>Time</th><th>Vendor</th><th>Invoice</th><th>PO</th><th className="text-right">Total</th><th className="text-right">Payable</th><th>Decision</th><th>Reason</th><th>Latency</th></tr></thead>
        <tbody>{rows.map((r) => (
          <tr key={r.run_id} onClick={() => open(r.run_id)} className="cursor-pointer border-t hover:bg-slate-50">
            <td className="py-1 font-mono">{r.run_id}</td><td>{r.created_at?.slice(11, 19)}</td><td>{r.vendor_name}</td><td>{r.invoice_no || r.internal_ref}</td>
            <td>{r.po_id}{r.po_inferred ? ' *' : ''}</td><td className="text-right">{money(r.total, r.currency)}</td><td className="text-right">{money(r.payable)}</td>
            <td><Badge d={r.decision} freeze={r.freeze} /></td><td className="max-w-md truncate" title={r.reason}>{r.reason}</td><td>{r.timings?.total ? `${(r.timings.total / 1000).toFixed(1)}s` : ''}</td>
          </tr>))}</tbody>
      </table>
    </div>
  )
}

function Review({ open }) {
  const [rows, setRows] = useState([])
  useEffect(() => { get('/api/review').then(setRows) }, [])
  return (
    <div className="rounded-lg border bg-white p-3">
      <div className="mb-2 text-sm font-semibold">Review queue <span className="font-normal text-slate-500">({rows.length} on hold; open one to Approve / Edit / Reject; reviewer time is recorded)</span></div>
      {rows.map((r) => (
        <div key={r.run_id} onClick={() => open(r.run_id)} className="cursor-pointer border-t py-2 text-xs hover:bg-slate-50">
          <Badge d={r.decision} freeze={r.freeze} /> <b>{r.vendor_name}</b> {r.invoice_no || r.internal_ref} · {money(r.total, r.currency)}
          <div className="text-slate-600">{r.reason}</div>
        </div>
      ))}
    </div>
  )
}

function Tasks({ open }) {
  const [t, setT] = useState(null)
  const [ob, setOb] = useState([])
  const [sel, setSel] = useState(null)
  const [grn, setGrn] = useState({ po_id: '', line_no: 1, qty: '' })
  const load = () => { get('/api/tasks').then(setT); get('/api/outbox').then(setOb) }
  useEffect(load, [])
  const adv = async (h) => { const r = await post('/api/clock/advance', { hours: h }); alert(`Clock now ${r.clock}. Follow-ups sent: ${r.followups.length}`); load() }
  return (
    <div className="grid grid-cols-12 gap-4">
      <div className="col-span-12 space-y-4 lg:col-span-5">
        <div className="rounded-lg border bg-white p-3 text-xs">
          <div className="mb-2 flex items-center gap-2"><b className="text-sm">Simulated clock</b> {t?.clock}
            <button onClick={() => adv(24)} className="rounded border px-2 py-1">+24 h</button><button onClick={() => adv(72)} className="rounded border px-2 py-1">+3 days</button>
            <button onClick={async () => { await post('/api/digest'); load() }} className="rounded border px-2 py-1">Send AP digest</button></div>
          <div className="mb-1 font-semibold">Post a GRN (releases matching watches)</div>
          <div className="flex gap-1">
            <input placeholder="PO" value={grn.po_id} onChange={(e) => setGrn({ ...grn, po_id: e.target.value })} className="w-28 rounded border px-1" />
            <input placeholder="line" value={grn.line_no} onChange={(e) => setGrn({ ...grn, line_no: e.target.value })} className="w-12 rounded border px-1" />
            <input placeholder="qty" value={grn.qty} onChange={(e) => setGrn({ ...grn, qty: e.target.value })} className="w-16 rounded border px-1" />
            <button className="rounded bg-slate-900 px-2 text-white" onClick={async () => { const r = await post('/api/grn', grn); alert(`Released ${r.released.length} watch(es)`); load() }}>Post GRN</button>
          </div>
        </div>
        <div className="rounded-lg border bg-white p-3 text-xs">
          <div className="mb-2 text-sm font-semibold">Tasks</div>
          {t?.tasks.map((x) => (
            <div key={x.task_id} className="border-t py-1.5"><b>{x.task_id}</b> <span className={x.status === 'open' ? 'text-orange-600' : 'text-emerald-600'}>{x.status}</span>{x.escalated_at ? ' · escalated' : ''} · {x.type} → {x.assignee_name}{x.phone ? ` ☎ ${x.phone}` : ''}
              <div className="cursor-pointer text-slate-600 hover:underline" onClick={() => open(x.run_id)}>{x.title}</div>{x.script && <div className="text-slate-500">{x.script}</div>}</div>
          ))}
          <div className="mb-1 mt-3 text-sm font-semibold">Watches</div>
          {t?.watches.map((w) => <div key={w.watch_id} className="border-t py-1"><b>{w.watch_id}</b> {w.kind} · {w.po_id} line {w.line_no ?? '-'} · need {w.qty_needed} · held {money(w.held_amount)} · <span className={w.status === 'open' ? 'text-orange-600' : 'text-emerald-600'}>{w.status}</span> · {w.note}</div>)}
        </div>
      </div>
      <div className="col-span-12 rounded-lg border bg-white p-3 text-xs lg:col-span-7">
        <div className="mb-2 text-sm font-semibold">Outbox <span className="font-normal text-slate-500">(every email; real sends go only to plus-addresses of the test inbox; anything else is blocked by the allow-list)</span></div>
        {ob.map((n) => (
          <div key={n.notif_id} onClick={() => setSel(sel === n.notif_id ? null : n.notif_id)} className="cursor-pointer border-t py-1.5 hover:bg-slate-50">
            <span className={`mr-1 rounded px-1 ${n.status === 'sent' ? 'bg-emerald-100 text-emerald-700' : n.status === 'blocked' ? 'bg-rose-100 text-rose-700' : 'bg-slate-100'}`}>{n.status}</span>
            <b>{n.kind}</b> → {n.to_name} &lt;{n.to_email}&gt; · {n.created_at?.slice(0, 16)} {n.needs_ack ? (n.acked_at ? '· acked' : '· awaiting ack') : ''}
            <div>{n.subject}</div>
            {sel === n.notif_id && <pre className="mt-1 whitespace-pre-wrap rounded bg-slate-50 p-2 font-sans">{n.body}</pre>}
          </div>
        ))}
      </div>
    </div>
  )
}

function Impact() {
  const [m, setM] = useState(null)
  useEffect(() => { get('/api/impact').then(setM) }, [])
  if (!m) return null
  const card = (label, v, sub) => <div className="rounded-lg border bg-white p-4"><div className="text-xs text-slate-500">{label}</div><div className="text-2xl font-semibold">{v}</div>{sub && <div className="text-xs text-slate-400">{sub}</div>}</div>
  return (
    <div className="grid grid-cols-2 gap-3 md:grid-cols-4">
      {card('Invoices processed', m.processed, `${m.straight_through} straight-through`)}
      {card('Duplicates blocked', money(m.duplicates_blocked), 'amount not paid twice')}
      {card('Frozen (bank-detail risk)', money(m.frozen), 'until verified by phone')}
      {card('Over-billing held', money(m.overbilling_held), 'released only on GRN / credit note')}
      {card('Values auto-filled', m.values_filled, 'from trusted data, labelled')}
      {card('Auto-corrections', m.corrections, 'unique candidate only')}
      {card('Human reviews', m.reviews, `avg ${m.avg_review_s}s`)}
      {card('Median latency', m.median_latency_s ? `${m.median_latency_s}s` : '-', 'per invoice')}
      {card('Emails', m.emails, `${m.emails_sent} delivered to test inbox`)}
      {card('Open tasks / watches', `${m.open_tasks} / ${m.open_watches}`)}
    </div>
  )
}

function Metrics() {
  const [m, setM] = useState(null)
  const [split, setSplit] = useState('test')
  useEffect(() => { get('/api/metrics').then(setM) }, [])
  if (!m) return null
  const s = m[split]
  const pct = (v) => (v === null || v === undefined ? '-' : `${(v * 100).toFixed(1)}%`)
  const ci = (c) => (c && c[0] !== null ? `[${pct(c[0])}, ${pct(c[1])}]` : '')
  return (
    <div className="space-y-4">
      <div className="flex gap-2 text-xs">{Object.keys(m).map((k) => <button key={k} onClick={() => setSplit(k)} className={`rounded px-2 py-1 ${split === k ? 'bg-slate-900 text-white' : 'bg-white'}`}>{k}</button>)}
        <span className="text-slate-500">Computed only by <code>make eval</code> → results/metrics.json</span></div>
      {!s ? <div className="text-sm text-slate-500">No results for {split} yet.</div> : <>
        <div className="grid grid-cols-2 gap-3 md:grid-cols-4">
          {[['Field accuracy', pct(s.table1.field_accuracy.value), `${ci(s.table1.field_accuracy.ci95)} · n=${s.table1.field_accuracy.n}`],
            ['Decision accuracy', pct(s.table1.decision_accuracy.value), `${ci(s.table1.decision_accuracy.ci95)} · n=${s.table1.decision_accuracy.n}`],
            ['False approvals', s.table1.false_approvals.value, `of ${s.table1.false_approvals.n_negatives} should-not-pay · 95% upper ${pct(s.table1.false_approvals.upper95_rule_of_three)}`],
            ['Auto-correction precision', pct(s.table1.autocorrection_precision.value), `${s.table1.autocorrection_precision.correct}/${s.table1.autocorrection_precision.made}`],
            ['Missing-field recovery', pct(s.table1.missing_field_recovery.value), `${s.table1.missing_field_recovery.recovered}/${s.table1.missing_field_recovery.expected}`],
            ['Straight-through', pct(s.table1.straight_through.value), `${s.table1.straight_through.k}/${s.table1.straight_through.n}`],
            ['Latency text p50/p95', `${s.table1.latency_s.text_p50 ?? '-'}s / ${s.table1.latency_s.text_p95 ?? '-'}s`, 'live calls'],
            ['Latency scan p50/p95', `${s.table1.latency_s.scan_p50 ?? '-'}s / ${s.table1.latency_s.scan_p95 ?? '-'}s`, 'live calls'],
          ].map(([a, b, c]) => <div key={a} className="rounded-lg border bg-white p-3"><div className="text-xs text-slate-500">{a}</div><div className="text-xl font-semibold">{b}</div><div className="text-[11px] text-slate-400">{c}</div></div>)}
        </div>
        <Table title="Per defence" rows={s.table2} cols={['positives', 'precision', 'recall', 'f1', 'hard_negatives', 'hard_negative_pass']} pct={pct} />
        <Table title="Per defect type" rows={s.table3} cols={['n', 'decision_acc', 'field_acc', 'false_approvals']} pct={pct} />
        <Table title="Per format" rows={s.table4.format} cols={['n', 'decision_acc', 'field_acc', 'false_approvals']} pct={pct} />
        <Table title="Per currency" rows={s.table4.currency} cols={['n', 'decision_acc', 'field_acc', 'false_approvals']} pct={pct} />
        <Table title="Seen vs unseen templates" rows={s.table5.templates} cols={['n', 'decision_acc', 'field_acc', 'false_approvals']} pct={pct} />
        <div className="rounded-lg border bg-white p-3 text-xs"><div className="mb-2 text-sm font-semibold">Confusion matrix (rows expected, columns got)</div>
          <table><tbody>{Object.entries(s.confusion).map(([e, row]) => <tr key={e}><td className="pr-3 font-semibold">{e}</td>{['APPROVED', 'PARTIAL', 'HOLD', 'REJECTED', 'SPLIT', 'ERROR'].map((g) => <td key={g} className={`px-3 text-center ${e === g ? 'bg-emerald-50 font-semibold' : row[g] ? 'bg-rose-50' : ''}`}>{row[g] || ''}<div className="text-[9px] text-slate-400">{g.slice(0, 4)}</div></td>)}</tr>)}</tbody></table></div>
        <div className="rounded-lg border bg-white p-3 text-xs"><div className="mb-2 text-sm font-semibold">Error analysis ({s.errors.length})</div>
          {s.errors.map((e) => <div key={e.case_id} className="border-t py-1"><b>{e.case_id}</b> expected {e.expected}, got {e.got} · {e.reason}</div>)}</div>
      </>}
    </div>
  )
}

function Table({ title, rows, cols, pct }) {
  return (
    <div className="rounded-lg border bg-white p-3 text-xs">
      <div className="mb-2 text-sm font-semibold">{title}</div>
      <table className="w-full"><thead className="text-left text-slate-500"><tr><th></th>{cols.map((c) => <th key={c}>{c.replace(/_/g, ' ')}</th>)}</tr></thead>
        <tbody>{Object.entries(rows).map(([k, r]) => <tr key={k} className="border-t"><td className="py-1 font-medium">{k}</td>{cols.map((c) => <td key={c}>{typeof r[c] === 'number' && r[c] <= 1 && !['n', 'positives', 'hard_negatives', 'false_approvals'].includes(c) ? pct(r[c]) : r[c] ?? '-'}</td>)}</tr>)}</tbody></table>
    </div>
  )
}
