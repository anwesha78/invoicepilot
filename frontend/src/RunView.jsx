import { useCallback, useEffect, useRef, useState } from 'react'
import { Badge, ErrorBox, go, Loading, money, post, secs, SEV_STYLE, get } from './api.jsx'
import PdfView from './PdfView.jsx'

const STAGES = ['intake', 'read', 'extract', 'verify', 'match', 'D0', 'D1', 'D2', 'D3', 'D4', 'decide', 'resolve']
const STAGE_LABEL = { intake: 'Intake', read: 'Read', extract: 'Extract', verify: 'Verify', match: 'Match', D0: 'Intake checks', D1: 'D1 Duplicates',
  D2: 'D2 Bank fraud', D3: 'D3 3-way match', D4: 'D4 Messy data', decide: 'Decision', resolve: 'Resolve + act' }
const DEF_NAME = { D0: 'Intake & document integrity', D1: 'Duplicates', D2: 'Bank-detail fraud', D3: '3-way match / over-billing', D4: 'Messy & missing data' }
export const FIELDS = ['vendor_name', 'vendor_tax_id', 'invoice_number', 'invoice_date', 'due_date', 'po_number', 'currency', 'billing_period', 'subtotal',
  'tax_rate', 'tax_amount', 'total', 'amount_in_words', 'bank.account_holder', 'bank.account_number', 'bank.ifsc', 'bank.swift', 'bank.bank_name']
const NUMERIC = ['subtotal', 'tax_rate', 'tax_amount', 'total']
const SRC_STYLE = { invoice: 'bg-slate-100 text-slate-700', vendor_master: 'bg-indigo-100 text-indigo-800', po: 'bg-violet-100 text-violet-800',
  computed: 'bg-teal-100 text-teal-800', terms: 'bg-cyan-100 text-cyan-800', human: 'bg-pink-100 text-pink-800', invoice_label: 'bg-slate-200 text-slate-700' }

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
  const ext = res.ext || {}
  const prov = res.prov || {}
  const fills = Object.fromEntries((res.fills || []).map((f) => [f.field, f]))
  const corr = Object.fromEntries((res.corrections || []).map((f) => [f.field, f]))
  const rules = run?.rules || []
  const finished = ['done', 'error'].includes(run?.status)
  const byDef = (d) => rules.filter((r) => r.defence === d || r.rule_id.startsWith(d + '.'))
  const parent = runId.split('-').slice(0, 3).join('-')

  return (
    <div className="grid grid-cols-12 gap-4">
      <div className="col-span-12 space-y-4 xl:col-span-7">
        <section aria-label="Pipeline stages" className="rounded-lg border bg-white p-3">
          <div className="mb-2 flex flex-wrap items-center justify-between gap-2">
            <h2 className="text-sm font-semibold">Run <span className="font-mono">{runId}</span> <span className="font-normal text-slate-500">· {run?.filename || '…'}</span></h2>
            <div className="text-xs text-slate-500" aria-live="polite">{run?.timings?.total ? `${(run.timings.total / 1000).toFixed(1)} s total` : run?.status || 'starting…'}</div>
          </div>
          <ol className="flex flex-wrap gap-1.5">
            {STAGES.map((s) => {
              const e = events[s]
              const done = e?.done || (run?.timings && run.timings[s] !== undefined)
              const ms = e?.done?.ms ?? run?.timings?.[s]
              const skipped = finished && !done && !e?.start
              const st = e?.status === 'error' ? 'bg-rose-600 text-white' : done ? 'bg-emerald-700 text-white' : e?.start ? 'bg-amber-300 text-amber-950 motion-safe:animate-pulse' : 'bg-slate-100 text-slate-500'
              return (
                <li key={s} className={`rounded px-2 py-1 text-xs ${st}`}>
                  {STAGE_LABEL[s]}{done && ms !== undefined ? <span className="opacity-80"> {secs(ms)}</span> : skipped ? <span> · skipped</span> : null}
                  <span className="sr-only">{done ? ' done' : e?.start ? ' running' : skipped ? ' skipped' : ' waiting'}</span>
                </li>
              )
            })}
          </ol>
        </section>

        {run?.status === 'error' && <ErrorBox error={run.reason || 'The pipeline failed on this file.'} title="Run failed" />}

        {run?.decision && (
          <section aria-label="Decision" className="rounded-lg border bg-white p-4">
            <div className="flex flex-wrap items-center gap-3">
              <Badge d={run.decision} freeze={run.freeze} />
              <div className="text-sm text-slate-600">{run.vendor_name || 'Unknown vendor'} · {run.invoice_no || run.internal_ref || 'no invoice no.'} · <span className="font-mono">{money(run.total, run.currency)}</span>
                {run.po_id ? ` · ${run.po_id}${run.po_inferred ? ' (PO inferred)' : ''}` : ''}</div>
              {run.human_decision && <span className="rounded bg-pink-100 px-2 text-xs text-pink-800">human: {run.human_decision}</span>}
              {run.superseded ? <span className="rounded bg-slate-100 px-2 text-xs text-slate-600">superseded by a later run</span> : null}
            </div>
            <p className="mt-2 text-sm leading-relaxed">{run.reason}</p>
            {run.decision === 'PARTIAL' && <p className="mt-1 text-sm">Pay now <b className="font-mono">{money(run.payable, run.currency)}</b> · held <b className="font-mono">{money(run.held, run.currency)}</b> (released automatically by a watch)</p>}
            {run.children?.length > 0 && (
              <ul className="mt-2 space-y-1 text-sm">{run.children.map((c) => <li key={c.run_id}><a className="font-mono underline" href={`#/run/${c.run_id}`}>{c.run_id}</a> <Badge d={c.decision} /> {c.invoice_no} <span className="font-mono">{money(c.total)}</span></li>)}</ul>
            )}
            <Actions run={run} reload={load} />
          </section>
        )}

        <section aria-label="Defences" className="grid grid-cols-1 gap-3 md:grid-cols-2">
          {['D0', 'D1', 'D2', 'D3', 'D4'].map((d) => <Defence key={d} d={d} rules={byDef(d)} finished={finished} />)}
        </section>

        {run?.result && (
          <section aria-label="Extracted values" className="rounded-lg border bg-white p-3">
            <h3 className="mb-2 text-xs font-semibold text-slate-600">Extracted values (select a value to locate it on the page)</h3>
            <div className="overflow-x-auto"><table className="w-full text-xs">
              <tbody>
                {FIELDS.filter((f) => getp(ext, f) !== null && getp(ext, f) !== undefined && getp(ext, f) !== '').map((f) => {
                  const p = prov[f] || {}
                  const src = fills[f]?.source || p.source || 'invoice'
                  const loc = p.bbox && p.page ? () => setHl({ page: p.page, bbox: p.bbox, label: f }) : null
                  return (
                    <tr key={f} className={`border-t ${hl?.label === f ? 'bg-fuchsia-50' : ''}`}>
                      <th scope="row" className="py-1 pr-2 text-left font-mono font-normal text-slate-600">{f}</th>
                      <td className="py-1 pr-2">
                        {loc ? <button onClick={loc} className="text-left underline decoration-dotted underline-offset-2 hover:decoration-solid">{fmt(getp(ext, f))}</button> : fmt(getp(ext, f))}
                        {corr[f] && <span className="ml-1 text-slate-500 line-through" title="value before correction">{fmt(corr[f].from)}</span>}
                      </td>
                      <td className="py-1"><span className={`rounded px-1.5 ${SRC_STYLE[src] || 'bg-slate-100'}`}>{src.replace('_', ' ')}</span>
                        {p.grounded ? <span className="ml-1 text-emerald-700">on page</span> : src === 'invoice' ? <span className="ml-1 text-slate-500">not located on page</span> : null}
                        {p.corroborated && <span className="ml-1 text-sky-700">2 readers agree</span>}
                        {(fills[f] || corr[f]) && <span className="ml-1 text-slate-600">{(fills[f] || corr[f]).how || (fills[f] || corr[f]).why}</span>}
                      </td>
                    </tr>
                  )
                })}
                {(ext.line_items || []).map((l, i) => {
                  const p = prov[`line_items.${i}.amount`] || prov[`line_items.${i}.description`]
                  const label = `line ${i + 1}`
                  return (
                    <tr key={`l${i}`} className={`border-t ${hl?.label === label ? 'bg-fuchsia-50' : ''}`}>
                      <th scope="row" className="py-1 pr-2 text-left font-mono font-normal text-slate-600">{label}</th>
                      <td className="py-1 pr-2" colSpan={2}>
                        {p?.bbox ? <button onClick={() => setHl({ page: p.page, bbox: p.bbox, label })} className="text-left underline decoration-dotted underline-offset-2">{l.item_code ? `[${l.item_code}] ` : ''}{l.description}</button>
                          : <>{l.item_code ? `[${l.item_code}] ` : ''}{l.description}</>} · <span className="font-mono">{l.quantity} × {money(l.unit_price)} = {money(l.amount)}</span></td>
                    </tr>
                  )
                })}
              </tbody>
            </table></div>
            {res.d3?.lines?.length > 0 && <D3Lines lines={res.d3.lines} />}
          </section>
        )}
        {!run && <Loading label="Starting the run…" />}
        {run && <Work run={run} />}
      </div>
      <aside aria-label="Document" className="col-span-12 xl:col-span-5">
        <div className="sticky top-2 max-h-[calc(100vh-1rem)] overflow-auto rounded-lg border bg-slate-100 p-2">
          <PdfView url={run?.view_pdf || (finished && /\.pdf$/i.test(run?.stored_path || '')) ? `/api/runs/${parent}/pdf` : null} highlight={hl} waiting={!finished} />
        </div>
      </aside>
    </div>
  )
}

function Defence({ d, rules, finished }) {
  const [open, setOpen] = useState(null)
  const shown = rules.length ? rules : null
  return (
    <div className="rounded-lg border bg-white p-3">
      <h3 className="mb-2 text-xs font-semibold text-slate-600">{d} · {DEF_NAME[d]}</h3>
      {!shown ? <div className="text-xs text-slate-500">{finished ? 'Not run: the decision was reached earlier (e.g. a certain duplicate or an unreadable file).' : 'Waiting…'}</div>
        : <ul className="space-y-1">{shown.map((r) => {
          const sev = r.passed ? (r.evidence?.acted ? 'info' : 'pass') : r.severity
          const hasEv = r.evidence && Object.keys(r.evidence).length > 0
          return (
            <li key={r.rule_id} className="text-xs">
              <div className="flex items-start gap-2">
                <span className={`mt-0.5 inline-block h-3 w-3 shrink-0 rounded-sm ${SEV_STYLE[sev] || 'bg-slate-300'}`} aria-hidden />
                <span className="w-9 shrink-0 font-mono text-slate-600">{r.rule_id}</span>
                <span className={r.passed ? 'text-slate-700' : 'font-medium'}>
                  <span className="sr-only">{r.passed ? 'passed: ' : `${r.severity}: `}</span>{r.name}: {r.message}
                  {hasEv && <button onClick={() => setOpen(open === r.rule_id ? null : r.rule_id)} aria-expanded={open === r.rule_id} className="ml-1 text-slate-500 underline">evidence</button>}
                </span>
              </div>
              {open === r.rule_id && <pre className="ml-14 mt-1 overflow-x-auto whitespace-pre-wrap rounded bg-slate-50 p-2 font-mono text-[11px]">{JSON.stringify(r.evidence, null, 2)}</pre>}
            </li>
          )
        })}</ul>}
    </div>
  )
}

function D3Lines({ lines }) {
  return (
    <div className="mt-3 overflow-x-auto">
      <h4 className="mb-1 text-xs font-semibold text-slate-600">3-way match, line by line</h4>
      <table className="w-full min-w-[760px] text-xs">
        <thead className="text-slate-500"><tr><th className="text-left">Line</th><th className="text-left">Item</th><th className="text-right">Billed</th><th className="text-right">Received</th><th className="text-right">Before</th><th className="text-right">Pay qty</th><th className="text-right">Inv price</th><th className="text-right">PO price</th><th className="text-right">Pay</th><th className="text-right">Held</th><th className="pl-2 text-left">Why</th></tr></thead>
        <tbody>{lines.map((l) => (
          <tr key={l.inv_line} className={`border-t ${l.status === 'ok' ? '' : 'bg-amber-50'}`}>
            <td>{l.inv_line}</td><td className="font-mono">{l.item_code || '–'}</td><td className="text-right font-mono">{l.qty_billed}</td><td className="text-right font-mono">{l.qty_received ?? '–'}</td>
            <td className="text-right font-mono">{l.billed_before ?? '–'}</td><td className="text-right font-mono">{l.payable_qty}</td><td className="text-right font-mono">{money(l.invoice_price)}</td>
            <td className="text-right font-mono">{money(l.po_price)}</td><td className="text-right font-mono">{money(l.payable_net)}</td><td className="text-right font-mono">{money(l.held_net)}</td><td className="pl-2">{l.reason}</td>
          </tr>))}</tbody>
      </table>
    </div>
  )
}

function Actions({ run, reload }) {
  const t0 = useRef(Date.now())
  const [busy, setBusy] = useState(false)
  const [err, setErr] = useState(null)
  const [done, setDone] = useState(null)
  const elapsed = () => ((Date.now() - t0.current) / 1000).toFixed(1)
  const hasCallback = (run.tasks || []).some((t) => t.type === 'callback' && t.status === 'open')
  const reviewable = run.decision === 'HOLD' && !run.freeze && !run.human_decision && !run.superseded
  if (!hasCallback && !reviewable) return done ? <div role="status" className="mt-3 border-t pt-3 text-xs text-emerald-800">{done}</div> : null
  async function act(path, fields, okMsg) {
    setBusy(true); setErr(null)
    try { const r = await post(path, fields); setDone(okMsg); await reload(); return r } catch (e) { setErr(e); return null } finally { setBusy(false) }
  }
  return (
    <div className="mt-3 space-y-2 border-t pt-3">
      <div className="flex flex-wrap gap-2">
        {hasCallback && <>
          <button disabled={busy} onClick={() => act(`/api/runs/${run.run_id}/confirm-bank`, {}, 'Bank change confirmed: vendor master updated and payment released.')} className="rounded bg-emerald-700 px-3 py-1.5 text-xs font-medium text-white disabled:opacity-50">Vendor confirmed by phone → update master & release</button>
          <button disabled={busy} onClick={() => act(`/api/runs/${run.run_id}/reject-fraud`, {}, 'Rejected as fraud; the vendor contact on file was notified.')} className="rounded bg-rose-700 px-3 py-1.5 text-xs font-medium text-white disabled:opacity-50">Vendor denies → reject as fraud</button>
        </>}
        {reviewable && <>
          <button disabled={busy} onClick={() => act(`/api/runs/${run.run_id}/review`, { action: 'approve', seconds: elapsed() }, 'Approved by reviewer.')} className="rounded bg-emerald-700 px-3 py-1.5 text-xs font-medium text-white disabled:opacity-50">Approve</button>
          <EditButton run={run} elapsed={elapsed} busy={busy} setBusy={setBusy} setErr={setErr} />
          <button disabled={busy} onClick={() => act(`/api/runs/${run.run_id}/review`, { action: 'reject', seconds: elapsed() }, 'Rejected by reviewer.')} className="rounded bg-rose-700 px-3 py-1.5 text-xs font-medium text-white disabled:opacity-50">Reject</button>
        </>}
      </div>
      {err && <ErrorBox error={err} title="Action failed" />}
    </div>
  )
}

function EditButton({ run, elapsed, busy, setBusy, setErr }) {
  const [open, setOpen] = useState(false)
  const [field, setField] = useState('po_number')
  const [value, setValue] = useState('')
  const num = NUMERIC.includes(field)
  const invalid = !value.trim() || (num && Number.isNaN(Number(value)))
  if (!open) return <button disabled={busy} onClick={() => setOpen(true)} className="rounded bg-slate-700 px-3 py-1.5 text-xs font-medium text-white disabled:opacity-50">Edit & re-check</button>
  return (
    <form className="flex flex-wrap items-center gap-1 text-xs" onSubmit={async (e) => {
      e.preventDefault(); if (invalid) return
      setBusy(true); setErr(null)
      try {
        const r = await post(`/api/runs/${run.run_id}/review`, { action: 'edit', seconds: elapsed(), edits: JSON.stringify({ [field]: num ? Number(value) : value.trim() }) })
        if (r.rerun) go('run', r.rerun)
      } catch (er) { setErr(er) } finally { setBusy(false) }
    }}>
      <label className="sr-only" htmlFor="edit-field">Field</label>
      <select id="edit-field" value={field} onChange={(e) => setField(e.target.value)} className="rounded border px-1 py-1">
        {FIELDS.map((f) => <option key={f}>{f}</option>)}
      </select>
      <label className="sr-only" htmlFor="edit-value">Correct value</label>
      <input id="edit-value" value={value} onChange={(e) => setValue(e.target.value)} inputMode={num ? 'decimal' : 'text'} placeholder={num ? 'number, e.g. 1234.50' : 'correct value'} className="w-44 rounded border px-2 py-1" />
      <button disabled={busy || invalid} className="rounded bg-slate-700 px-2 py-1 text-white disabled:opacity-40">Re-run all checks</button>
      <button type="button" onClick={() => setOpen(false)} className="rounded border px-2 py-1">Cancel</button>
    </form>
  )
}

function Work({ run }) {
  const has = run.payments?.length || run.notifications?.length || run.tasks?.length || run.watches?.length || run.gl?.length
  if (!has) return null
  return (
    <section aria-label="Work completed" className="rounded-lg border bg-white p-3 text-xs">
      <h3 className="mb-2 font-semibold text-slate-600">Work completed</h3>
      <ul className="space-y-1">
        {run.payments?.map((p) => <li key={p.payment_id}><b>Payment</b> <span className="font-mono">{p.payment_id}</span> {p.status} · <span className="font-mono">{money(p.amount, p.currency)}</span> on {p.scheduled_date}{p.discount ? ` (discount ${money(p.discount)})` : ''} · acct …{String(p.account || '').slice(-4)} · {p.note}</li>)}
        {run.gl?.length > 0 && <li><b>GL</b> {run.gl.map((g) => `${g.account} ${g.debit ? 'Dr ' + money(g.debit) : 'Cr ' + money(g.credit)}`).join(' · ')}</li>}
        {run.watches?.map((w) => <li key={w.watch_id}><b>Watch</b> <span className="font-mono">{w.watch_id}</span> {w.kind} · held <span className="font-mono">{money(w.held_amount + (w.held_tax || 0), w.currency)}</span> · {w.status} · {w.note}</li>)}
        {run.notifications?.map((n) => <li key={n.notif_id}><b>Email</b> {n.kind} → {n.to_name} &lt;{n.to_email}&gt; · {n.status}{n.needs_ack ? (n.acked_at ? ' · acked' : ' · awaiting ack') : ''} · “{n.subject}”</li>)}
        {run.tasks?.map((t) => <li key={t.task_id}><b>Task</b> <span className="font-mono">{t.task_id}</span> {t.type} → {t.assignee_name} · {t.status}{t.phone ? ` · tel ${t.phone}` : ''} · {t.title}{t.script && <div className="ml-10 text-slate-500">{t.script}</div>}</li>)}
      </ul>
    </section>
  )
}
