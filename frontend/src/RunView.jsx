import { useEffect, useRef, useState } from 'react'
import { Badge, get, money, post, SEV_STYLE } from './api.jsx'
import PdfView from './PdfView.jsx'

const STAGES = ['intake', 'read', 'extract', 'verify', 'match', 'D0', 'D1', 'D2', 'D3', 'D4', 'decide', 'resolve']
const STAGE_LABEL = { intake: 'Intake', read: 'Read', extract: 'Extract', verify: 'Verify', match: 'Match', D0: 'Intake checks', D1: 'D1 Duplicates',
  D2: 'D2 Bank fraud', D3: 'D3 3-way match', D4: 'D4 Messy data', decide: 'Decision', resolve: 'Resolve + act' }
const DEF_NAME = { D0: 'Intake & document integrity', D1: 'Duplicates', D2: 'Bank-detail fraud', D3: '3-way match / over-billing', D4: 'Messy & missing data' }
const FIELDS = ['vendor_name', 'vendor_tax_id', 'invoice_number', 'invoice_date', 'due_date', 'po_number', 'currency', 'billing_period', 'subtotal',
  'tax_rate', 'tax_amount', 'total', 'amount_in_words', 'bank.account_holder', 'bank.account_number', 'bank.ifsc', 'bank.swift', 'bank.bank_name']
const SRC_STYLE = { invoice: 'bg-slate-100 text-slate-700', vendor_master: 'bg-indigo-100 text-indigo-700', po: 'bg-violet-100 text-violet-700',
  computed: 'bg-teal-100 text-teal-700', terms: 'bg-cyan-100 text-cyan-700', human: 'bg-pink-100 text-pink-700', invoice_label: 'bg-slate-200 text-slate-700' }

const getp = (o, p) => p.split('.').reduce((a, k) => (a == null ? a : a[k]), o)

export default function RunView({ runId, onDone }) {
  const [events, setEvents] = useState({})
  const [run, setRun] = useState(null)
  const [hl, setHl] = useState(null)
  const [busy, setBusy] = useState(false)
  const started = useRef(Date.now())

  const load = () => get(`/api/runs/${runId}`).then(setRun).catch(() => {})
  useEffect(() => {
    setEvents({}); setRun(null); setHl(null); started.current = Date.now()
    const es = new EventSource(`/api/runs/${runId}/events`)
    es.onmessage = (m) => {
      const e = JSON.parse(m.data)
      if (e.stage === '__end__') { es.close(); load(); onDone && onDone(); return }
      if (e.run_id !== runId && !String(e.run_id).startsWith(runId)) return
      setEvents((prev) => ({ ...prev, [e.stage]: { ...(prev[e.stage] || {}), [e.status]: e, status: e.status, child: e.run_id !== runId ? e.run_id : null } }))
      if (['decide', 'complete'].includes(e.stage)) load()
    }
    es.onerror = () => { es.close(); load() }
    load()
    return () => es.close()
  }, [runId])

  const res = run?.result || {}
  const ext = res.ext || {}
  const prov = res.prov || {}
  const fills = Object.fromEntries((res.fills || []).map((f) => [f.field, f]))
  const corr = Object.fromEntries((res.corrections || []).map((f) => [f.field, f]))
  const rules = run?.rules || []
  const byDef = (d) => rules.filter((r) => r.defence === d || r.rule_id.startsWith(d + '.'))

  async function act(path, fields) {
    setBusy(true)
    try { await post(path, fields); await load() } catch (e) { alert(e.message) } finally { setBusy(false) }
  }

  return (
    <div className="grid grid-cols-12 gap-4">
      <div className="col-span-12 xl:col-span-7 space-y-4">
        {/* stages */}
        <div className="rounded-lg border bg-white p-3">
          <div className="mb-2 flex items-center justify-between">
            <div className="text-sm font-semibold">Run {runId} <span className="font-normal text-slate-500">· {run?.filename}</span></div>
            <div className="text-xs text-slate-500">{run?.timings?.total ? `${(run.timings.total / 1000).toFixed(1)} s total` : run?.status}</div>
          </div>
          <div className="flex flex-wrap gap-1.5">
            {STAGES.map((s) => {
              const e = events[s]
              const done = e?.done || (run?.timings && run.timings[s] !== undefined)
              const ms = e?.done?.ms ?? run?.timings?.[s]
              const st = e?.status === 'error' ? 'bg-rose-500 text-white' : done ? 'bg-emerald-600 text-white' : e?.start ? 'bg-amber-400 animate-pulse' : 'bg-slate-100 text-slate-400'
              return (
                <div key={s} className={`rounded px-2 py-1 text-xs ${st}`} title={JSON.stringify(e?.done?.data || {}).slice(0, 400)}>
                  {STAGE_LABEL[s]}{ms !== undefined && done ? <span className="opacity-75"> {ms < 1000 ? `${Math.round(ms)}ms` : `${(ms / 1000).toFixed(1)}s`}</span> : null}
                </div>
              )
            })}
          </div>
        </div>

        {/* decision */}
        {run?.decision && (
          <div className="rounded-lg border bg-white p-4">
            <div className="flex items-center gap-3">
              <Badge d={run.decision} freeze={run.freeze} />
              <div className="text-sm text-slate-500">{run.vendor_name} · {run.invoice_no || run.internal_ref} · {money(run.total, run.currency)}
                {run.po_id ? ` · ${run.po_id}${run.po_inferred ? ' (PO inferred)' : ''}` : ''}</div>
              {run.human_decision && <span className="rounded bg-pink-100 px-2 text-xs text-pink-700">human: {run.human_decision}</span>}
            </div>
            <p className="mt-2 text-sm leading-relaxed">{run.reason}</p>
            {run.decision === 'PARTIAL' && <p className="mt-1 text-sm">Pay now <b>{money(run.payable, run.currency)}</b> · held <b>{money(run.held, run.currency)}</b> (auto-released by watch)</p>}
            {run.children?.length > 0 && (
              <ul className="mt-2 text-sm">{run.children.map((c) => <li key={c.run_id}>{c.run_id}: <Badge d={c.decision} /> {c.invoice_no} {money(c.total)}</li>)}</ul>
            )}
            <Actions run={run} busy={busy} act={act} />
          </div>
        )}

        {/* defence stacks */}
        <div className="grid grid-cols-1 gap-3 md:grid-cols-2">
          {['D0', 'D1', 'D2', 'D3', 'D4'].map((d) => (
            <div key={d} className="rounded-lg border bg-white p-3">
              <div className="mb-2 text-xs font-semibold text-slate-600">{d} · {DEF_NAME[d]}</div>
              <div className="space-y-1">
                {(byDef(d).length ? byDef(d) : Array.from({ length: 7 }, (_, i) => ({ rule_id: `${d}.${i + 1}`, pending: true }))).map((r) => {
                  const sev = r.pending ? null : r.passed ? (r.evidence?.acted ? 'info' : 'pass') : r.severity
                  return (
                    <div key={r.rule_id} className="flex items-start gap-2 text-xs" title={r.evidence ? JSON.stringify(r.evidence).slice(0, 600) : ''}>
                      <span className={`mt-0.5 inline-block h-3 w-3 shrink-0 rounded-sm ${sev ? SEV_STYLE[sev] : 'bg-slate-200'}`} />
                      <span className="w-9 shrink-0 font-mono text-slate-500">{r.rule_id}</span>
                      <span className={r.passed === 0 || r.passed === false ? 'font-medium' : 'text-slate-600'}>
                        {r.pending ? <span className="text-slate-300">waiting</span> : <>{r.name}: {r.message}</>}
                      </span>
                    </div>
                  )
                })}
              </div>
            </div>
          ))}
        </div>

        {/* fields */}
        {run?.result && (
          <div className="rounded-lg border bg-white p-3">
            <div className="mb-2 text-xs font-semibold text-slate-600">Extracted values (click to locate on the page)</div>
            <table className="w-full text-xs">
              <tbody>
                {FIELDS.filter((f) => getp(ext, f) !== null && getp(ext, f) !== undefined && getp(ext, f) !== '').map((f) => {
                  const p = prov[f] || {}
                  const src = fills[f]?.source || p.source || 'invoice'
                  return (
                    <tr key={f} className="cursor-pointer border-t hover:bg-slate-50" onClick={() => p.bbox && setHl({ page: p.page, bbox: p.bbox, label: f })}>
                      <td className="py-1 pr-2 font-mono text-slate-500">{f}</td>
                      <td className="py-1 pr-2">{String(getp(ext, f))}{corr[f] && <span className="ml-1 text-slate-400 line-through">{String(corr[f].from)}</span>}</td>
                      <td className="py-1"><span className={`rounded px-1.5 ${SRC_STYLE[src] || 'bg-slate-100'}`}>{src}</span>
                        {p.grounded ? <span className="ml-1 text-emerald-600">● on page</span> : src === 'invoice' ? <span className="ml-1 text-slate-400">○</span> : null}
                        {p.corroborated && <span className="ml-1 text-sky-600">2 readers</span>}
                        {(fills[f] || corr[f]) && <span className="ml-1 text-slate-500">{(fills[f] || corr[f]).how || (fills[f] || corr[f]).why}</span>}
                      </td>
                    </tr>
                  )
                })}
                {(ext.line_items || []).map((l, i) => (
                  <tr key={`l${i}`} className="cursor-pointer border-t hover:bg-slate-50"
                    onClick={() => { const p = prov[`line_items.${i}.amount`] || prov[`line_items.${i}.description`]; p?.bbox && setHl({ page: p.page, bbox: p.bbox, label: `line ${i + 1}` }) }}>
                    <td className="py-1 pr-2 font-mono text-slate-500">line {i + 1}</td>
                    <td className="py-1 pr-2" colSpan={2}>{l.item_code ? `[${l.item_code}] ` : ''}{l.description} · {l.quantity} × {money(l.unit_price)} = {money(l.amount)}</td>
                  </tr>
                ))}
              </tbody>
            </table>
            {res.d3?.lines?.length > 0 && <D3Lines lines={res.d3.lines} cur={ext.currency} />}
          </div>
        )}

        {run && <Work run={run} />}
      </div>
      <div className="col-span-12 xl:col-span-5">
        <div className="sticky top-2 max-h-[calc(100vh-1rem)] overflow-auto rounded-lg border bg-slate-100 p-2">
          <PdfView url={run?.view_pdf || run?.stored_path ? `/api/runs/${runId.split('-').slice(0, 3).join('-')}/pdf` : null} highlight={hl} />
        </div>
      </div>
    </div>
  )
}

function D3Lines({ lines, cur }) {
  return (
    <div className="mt-3">
      <div className="mb-1 text-xs font-semibold text-slate-600">3-way match, line by line</div>
      <table className="w-full text-xs">
        <thead className="text-slate-500"><tr><th className="text-left">Line</th><th className="text-left">Item</th><th>Billed</th><th>Received</th><th>Before</th><th>Pay qty</th><th>Inv price</th><th>PO price</th><th>Pay</th><th>Held</th><th className="text-left">Why</th></tr></thead>
        <tbody>{lines.map((l) => (
          <tr key={l.inv_line} className={`border-t ${l.status === 'ok' ? '' : 'bg-amber-50'}`}>
            <td>{l.inv_line}</td><td className="font-mono">{l.item_code || '-'}</td><td className="text-center">{l.qty_billed}</td><td className="text-center">{l.qty_received ?? '-'}</td>
            <td className="text-center">{l.billed_before ?? '-'}</td><td className="text-center">{l.payable_qty}</td><td className="text-right">{money(l.invoice_price)}</td>
            <td className="text-right">{money(l.po_price)}</td><td className="text-right">{money(l.payable_net)}</td><td className="text-right">{money(l.held_net)}</td><td>{l.reason}</td>
          </tr>))}</tbody>
      </table>
    </div>
  )
}

function Actions({ run, busy, act }) {
  const t0 = useRef(Date.now())
  const secs = () => ((Date.now() - t0.current) / 1000).toFixed(1)
  const hasCallback = (run.tasks || []).some((t) => t.type === 'callback' && t.status === 'open')
  const reviewable = run.decision === 'HOLD' && !run.freeze && !run.human_decision
  if (!hasCallback && !reviewable) return null
  return (
    <div className="mt-3 flex flex-wrap gap-2 border-t pt-3">
      {hasCallback && <>
        <button disabled={busy} onClick={() => act(`/api/runs/${run.run_id}/confirm-bank`, {})} className="rounded bg-emerald-600 px-3 py-1.5 text-xs font-medium text-white">Vendor confirmed by phone → update master & release</button>
        <button disabled={busy} onClick={() => act(`/api/runs/${run.run_id}/reject-fraud`, {})} className="rounded bg-rose-600 px-3 py-1.5 text-xs font-medium text-white">Vendor denies → reject as fraud</button>
      </>}
      {reviewable && <>
        <button disabled={busy} onClick={() => act(`/api/runs/${run.run_id}/review`, { action: 'approve', seconds: secs() })} className="rounded bg-emerald-600 px-3 py-1.5 text-xs font-medium text-white">Approve</button>
        <EditButton run={run} act={act} secs={secs} busy={busy} />
        <button disabled={busy} onClick={() => act(`/api/runs/${run.run_id}/review`, { action: 'reject', seconds: secs() })} className="rounded bg-rose-600 px-3 py-1.5 text-xs font-medium text-white">Reject</button>
      </>}
    </div>
  )
}

function EditButton({ run, act, secs, busy }) {
  const [open, setOpen] = useState(false)
  const [field, setField] = useState('po_number')
  const [value, setValue] = useState('')
  if (!open) return <button onClick={() => setOpen(true)} className="rounded bg-slate-700 px-3 py-1.5 text-xs font-medium text-white">Edit & re-check</button>
  return (
    <span className="flex items-center gap-1 text-xs">
      <select value={field} onChange={(e) => setField(e.target.value)} className="rounded border px-1 py-1">
        {FIELDS.map((f) => <option key={f}>{f}</option>)}
      </select>
      <input value={value} onChange={(e) => setValue(e.target.value)} placeholder="correct value" className="w-40 rounded border px-2 py-1" />
      <button disabled={busy} className="rounded bg-slate-700 px-2 py-1 text-white" onClick={async () => {
        const num = ['subtotal', 'tax_rate', 'tax_amount', 'total'].includes(field)
        const r = await post(`/api/runs/${run.run_id}/review`, { action: 'edit', seconds: secs(), edits: JSON.stringify({ [field]: num ? Number(value) : value }) })
        if (r.rerun) window.dispatchEvent(new CustomEvent('open-run', { detail: r.rerun }))
      }}>Re-run all checks</button>
    </span>
  )
}

function Work({ run }) {
  const has = (run.payments?.length || run.notifications?.length || run.tasks?.length || run.watches?.length || run.gl?.length)
  if (!has) return null
  return (
    <div className="rounded-lg border bg-white p-3 text-xs">
      <div className="mb-2 font-semibold text-slate-600">Work completed</div>
      {run.payments?.map((p) => <div key={p.payment_id} className="mb-1">💳 <b>{p.payment_id}</b> {p.status} · {money(p.amount, p.currency)} on {p.scheduled_date}{p.discount ? ` (discount ${money(p.discount)})` : ''} · acct …{String(p.account || '').slice(-4)} · {p.note}</div>)}
      {run.gl?.length > 0 && <div className="mb-1">📒 GL: {run.gl.map((g) => `${g.account} ${g.debit ? 'Dr ' + money(g.debit) : 'Cr ' + money(g.credit)}`).join(' · ')}</div>}
      {run.watches?.map((w) => <div key={w.watch_id} className="mb-1">⏳ <b>{w.watch_id}</b> {w.kind} watch · held {money(w.held_amount + (w.held_tax || 0), w.currency)} · {w.status} · {w.note}</div>)}
      {run.notifications?.map((n) => <div key={n.notif_id} className="mb-1">✉️ <b>{n.kind}</b> → {n.to_name} &lt;{n.to_email}&gt; · {n.status}{n.needs_ack ? (n.acked_at ? ' · acked' : ' · awaiting ack') : ''} · “{n.subject}”</div>)}
      {run.tasks?.map((t) => <div key={t.task_id} className="mb-1">☑️ <b>{t.task_id}</b> {t.type} → {t.assignee_name} · {t.status}{t.phone ? ` · ☎ ${t.phone}` : ''} · {t.title}{t.script && <div className="ml-5 text-slate-500">{t.script}</div>}</div>)}
    </div>
  )
}
