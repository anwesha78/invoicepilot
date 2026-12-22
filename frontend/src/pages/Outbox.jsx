import { useState } from 'react'
import { ChevronDown, Clock, Mail, Phone, RefreshCw, Send } from 'lucide-react'
import { Async, Empty, ErrorBox, money, PageHead, post, qty, useAction, useApi } from '../api.jsx'

const KIND = {
  duplicate_vendor_reply: 'Duplicate notice to vendor', duplicate_ap_sidebyside: 'Duplicate side-by-side for AP', fraud_alert: 'Fraud alert to controller',
  fraud_escalation: 'Fraud escalation', po_owner_fraud_notice: 'Fraud notice to PO owner', vendor_bank_verification: 'Bank-change verification to vendor',
  vendor_reminder: 'Reminder to vendor', vendor_request: 'Missing-information request', credit_note_request: 'Credit-note request', warehouse_check: 'GRN check for warehouse',
  po_owner_note: 'PO consumption note', release_notice: 'Held amount released', ap_digest: 'AP daily digest', test_email: 'Test email',
}
const TASK = { callback: 'Call-back', review: 'Review', scan_review: 'Scan review', not_invoice: 'Not an invoice', unreadable: 'Unreadable file' }
const STATUS = { sent: 'text-sage-deep border-sage/50', logged: 'text-ink-70 border-ink-20', blocked: 'text-oxblood border-oxblood/40', failed: 'text-oxblood border-oxblood/40' }
const when = (s) => (s ? `${s.slice(8, 10)}/${s.slice(5, 7)} ${s.slice(11, 16)}` : '')

export default function Outbox({ tick }) {
  const t = useApi('/api/tasks', [tick])
  const ob = useApi('/api/outbox', [tick])
  const act = useAction()
  const [msg, setMsg] = useState(null)
  const reload = () => { t.reload(); ob.reload() }
  async function adv(h) {
    const r = await act.run(() => post('/api/clock/advance', { hours: h }))
    if (r) { setMsg(`Clock moved to ${r.clock.replace('T', ' ')}. ${r.followups.length ? `${r.followups.length} follow-up${r.followups.length > 1 ? 's' : ''} sent: ${r.followups.map((f) => KIND[f.kind] || f.kind).join(', ')}.` : 'No follow-ups were due.'}`); reload() }
  }
  async function digest() {
    const r = await act.run(() => post('/api/digest'))
    if (r) { setMsg(r.sent ? 'AP digest sent; it is at the top of the email list.' : 'Nothing new for the AP digest.'); reload() }
  }
  return (
    <div>
      <PageHead eyebrow="Outbox" title="Everything the system sent, asked for or is waiting on."
        lede="Real emails go only to plus-addresses of the test inbox; anything else is blocked by the allow-list and still recorded here. Move the clock to see reminders and escalations fire.">
        <button onClick={reload} className="btn btn-ghost !py-1.5 text-[13px]"><RefreshCw size={14} strokeWidth={1.5} aria-hidden /> Refresh</button>
      </PageHead>

      <section aria-labelledby="clk-h" className="card mb-8 flex flex-wrap items-center gap-x-6 gap-y-3 p-4">
        <h2 id="clk-h" className="flex items-center gap-2 font-sans text-sm font-semibold"><Clock size={16} strokeWidth={1.5} aria-hidden /> Simulated clock</h2>
        <span className="num text-[15px]">{t.data?.clock?.replace('T', ' ') || '…'}</span>
        <div className="flex flex-wrap gap-2">
          <button disabled={act.busy} onClick={() => adv(24)} className="btn btn-ghost !px-3 !py-1.5 text-[13px]">Advance 24 h</button>
          <button disabled={act.busy} onClick={() => adv(72)} className="btn btn-ghost !px-3 !py-1.5 text-[13px]">Advance 3 days</button>
          <button disabled={act.busy} onClick={digest} className="btn btn-ghost !px-3 !py-1.5 text-[13px]"><Send size={13} strokeWidth={1.5} aria-hidden /> Send AP digest</button>
        </div>
        {msg && <p role="status" className="w-full text-[13px] text-sage-deep">{msg}</p>}
        {act.error && <div className="w-full"><ErrorBox error={act.error} title="Action failed" /></div>}
      </section>

      <div className="grid gap-10 xl:grid-cols-[minmax(0,1.25fr)_minmax(0,1fr)]">
        <Emails ob={ob} />
        <div className="space-y-10">
          <Tasks t={t} />
          <Watches t={t} act={act} setMsg={setMsg} reload={reload} />
        </div>
      </div>
    </div>
  )
}

function Emails({ ob }) {
  const [sel, setSel] = useState(null)
  return (
    <section aria-labelledby="ob-h">
      <h2 id="ob-h" className="mb-3 flex items-center gap-2 border-b border-ink pb-2 text-2xl"><Mail size={18} strokeWidth={1.5} aria-hidden /> Emails</h2>
      <Async q={ob} label="Loading the outbox…">{(rows) => rows.length === 0
        ? <Empty title="No emails yet" hint="Vendor replies, controller alerts, credit-note requests and digests are recorded here, whether they were sent, logged or blocked." />
        : <ul>{rows.map((n) => (
          <li key={n.notif_id} className="border-b border-ink/10">
            <button aria-expanded={sel === n.notif_id} onClick={() => setSel(sel === n.notif_id ? null : n.notif_id)} className="flex w-full items-start gap-3 py-3 text-left hover:bg-sand/30">
              <span className={`num mt-0.5 shrink-0 rounded-[4px] border bg-paper px-1.5 py-px text-[10.5px] font-semibold uppercase ${STATUS[n.status] || STATUS.logged}`}>{n.status}</span>
              <span className="min-w-0 flex-1">
                <span className="block text-[13.5px] font-medium leading-snug text-ink">{n.subject}</span>
                <span className="mt-0.5 block text-[12px] text-ink-60">{KIND[n.kind] || n.kind} · to {n.to_name} <span className="num">&lt;{n.to_email}&gt;</span>{n.needs_ack ? (n.acked_at ? ' · acknowledged' : ' · awaiting acknowledgement') : ''}</span>
              </span>
              <span className="num shrink-0 text-[11.5px] text-ink-60">{when(n.created_at)}</span>
              <ChevronDown size={14} className={`mt-1 shrink-0 text-ink-60 transition-transform ${sel === n.notif_id ? 'rotate-180' : ''}`} aria-hidden />
            </button>
            {sel === n.notif_id && (
              <div className="mb-3 ml-1 rounded-md border border-ink-10 bg-paper p-4">
                <div className="mb-2 text-[11.5px] text-ink-60">{n.notif_id}{n.transport ? ` · via ${n.transport}` : ''}{n.run_id ? <> · <a className="link" href={`#/run/${n.run_id}`}>open run</a></> : ''}</div>
                <pre className="whitespace-pre-wrap font-sans text-[13px] leading-relaxed text-ink-70">{n.body}</pre>
                {n.error && <p className="mt-2 text-[12px] text-oxblood">Transport error: {n.error}</p>}
              </div>
            )}
          </li>))}</ul>}
      </Async>
    </section>
  )
}

function Tasks({ t }) {
  return (
    <section aria-labelledby="task-h">
      <h2 id="task-h" className="mb-3 flex items-center gap-2 border-b border-ink pb-2 text-2xl"><Phone size={18} strokeWidth={1.5} aria-hidden /> Call tasks and reviews</h2>
      <Async q={t} label="Loading tasks…">{(d) => d.tasks.length === 0
        ? <Empty title="No tasks yet" hint="Call-backs for bank changes, review tasks and warehouse checks appear here when a run needs a person." />
        : <ul>{d.tasks.map((x) => (
          <li key={x.task_id} className="border-b border-ink/10 py-3 text-[13px]">
            <div className="flex flex-wrap items-baseline gap-x-2">
              <span className="font-medium text-ink">{TASK[x.type] || x.type}</span>
              <span className={x.status === 'open' ? 'text-ochre-deep' : 'text-sage-deep'}>{x.status}</span>{x.escalated_at && <span className="text-oxblood">escalated</span>}
              <span className="num ml-auto text-[11.5px] text-ink-60">{x.task_id}</span>
            </div>
            <a className="mt-0.5 block leading-snug text-ink-70 hover:text-ink hover:underline" href={`#/run/${x.run_id}`}>{x.title}</a>
            <div className="mt-0.5 text-[12px] text-ink-60">{x.assignee_name}{x.phone ? <> · call <span className="num">{x.phone}</span> (number on file)</> : ''}{x.due_at ? <> · due <span className="num">{when(x.due_at)}</span></> : ''}</div>
            {x.script && <p className="mt-1.5 rounded bg-sand/50 p-2 text-[12px] leading-snug text-ink-70">{x.script}</p>}
          </li>))}</ul>}
      </Async>
    </section>
  )
}

function Watches({ t, act, setMsg, reload }) {
  const [grn, setGrn] = useState({ po_id: '', line_no: '', qty: '' })
  const ok = grn.po_id.trim() && Number(grn.line_no) >= 1 && Number(grn.qty) > 0
  return (
    <section aria-labelledby="w-h">
      <h2 id="w-h" className="mb-3 border-b border-ink pb-2 text-2xl">Watches</h2>
      <Async q={t} label="Loading watches…">{(d) => {
        const open = d.watches.filter((w) => w.status === 'open' && w.kind === 'grn')
        return <>
          {d.watches.length === 0 ? <Empty title="No watches" hint="A PARTIAL decision holds money behind a GRN or credit-note watch; it is released automatically when the goods or the credit arrive." />
            : <ul>{d.watches.map((w) => (
              <li key={w.watch_id} className="border-b border-ink/10 py-2.5 text-[13px]">
                <div className="flex flex-wrap items-baseline gap-x-2">
                  <span className="font-medium">{w.kind === 'grn' ? 'Waiting for goods receipt' : 'Waiting for credit note'}</span>
                  <span className={w.status === 'open' ? 'text-ochre-deep' : w.status === 'released' ? 'text-sage-deep' : 'text-ink-60'}>{w.status}</span>
                  <span className="num ml-auto">{money((w.held_amount || 0) + (w.held_tax || 0), w.currency)}</span>
                </div>
                <div className="num mt-0.5 text-[12px] text-ink-60">{w.watch_id} · {w.po_id} line {w.line_no ?? '–'}{w.qty_needed != null ? ` · needs ${qty(w.qty_needed)}` : ''}</div>
              </li>))}</ul>}
          <form className="card mt-4 p-4" onSubmit={async (e) => {
            e.preventDefault(); if (!ok) return
            const r = await act.run(() => post('/api/grn', grn))
            if (r) { setMsg(`Goods receipt posted for ${grn.po_id} line ${grn.line_no}. ${r.released.length} watch${r.released.length === 1 ? '' : 'es'} released.`); setGrn({ po_id: '', line_no: '', qty: '' }); reload() }
          }}>
            <h3 className="font-sans text-sm font-semibold">Post a goods receipt (GRN)</h3>
            <p className="mt-0.5 text-[12px] text-ink-60">Releases matching watches and pays the held amount.</p>
            {open.length > 0 && <div className="mt-2 flex flex-wrap gap-1.5">{open.map((w) => (
              <button key={w.watch_id} type="button" onClick={() => setGrn({ po_id: w.po_id, line_no: String(w.line_no ?? 1), qty: String(w.qty_needed ?? '') })}
                className="num rounded-[5px] border border-ink-20 bg-paper px-2 py-1 text-[11.5px] hover:border-ink">{w.po_id} · line {w.line_no} · {qty(w.qty_needed)}</button>))}</div>}
            <div className="mt-3 grid grid-cols-[1fr_70px_80px] gap-2 text-[12px] text-ink-70">
              <label>PO<input list="grn-pos" required value={grn.po_id} onChange={(e) => setGrn({ ...grn, po_id: e.target.value })} className="num mt-1 w-full rounded border border-ink-20 bg-paper px-2 py-1.5 text-[13px]" /></label>
              <datalist id="grn-pos">{[...new Set(open.map((w) => w.po_id))].map((p) => <option key={p} value={p} />)}</datalist>
              <label>Line<input type="number" min="1" required value={grn.line_no} onChange={(e) => setGrn({ ...grn, line_no: e.target.value })} className="num mt-1 w-full rounded border border-ink-20 bg-paper px-2 py-1.5 text-[13px]" /></label>
              <label>Qty<input type="number" min="0" step="any" required value={grn.qty} onChange={(e) => setGrn({ ...grn, qty: e.target.value })} className="num mt-1 w-full rounded border border-ink-20 bg-paper px-2 py-1.5 text-[13px]" /></label>
            </div>
            <button disabled={!ok || act.busy} className="btn btn-primary mt-3 !py-1.5 text-[13px]">Post GRN</button>
          </form>
        </>
      }}</Async>
    </section>
  )
}
