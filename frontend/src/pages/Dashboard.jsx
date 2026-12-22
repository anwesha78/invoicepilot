import { useEffect, useState } from 'react'
import { Download, Search } from 'lucide-react'
import { Async, Badge, clickable, Empty, ErrorBox, go, money, PageHead, Segmented, useApi } from '../api.jsx'

function useDebounced(v, ms = 300) {
  const [d, setD] = useState(v)
  useEffect(() => { const t = setTimeout(() => setD(v), ms); return () => clearTimeout(t) }, [v, ms])
  return d
}

// {INR: 123, USD: 45} -> "₹123.00 + $45.00"
const perCur = (o) => { if (o === null) return '…'; const e = Object.entries(o || {}); return e.length ? e.map(([c, v]) => money(v, c)).join(' + ') : money(0, 'INR') }
// same tiles while loading, so nothing shifts when the numbers arrive
const PLACEHOLDER = { processed: '…', straight_through: '…', duplicates_blocked: null, frozen: null, overbilling_held: null, values_filled: '…', corrections: '…', reviews: '…', median_latency_s: null, live_runs: '…', open_tasks: '…', open_watches: '…', emails: '…', emails_sent: '…' }
const time = (s) => (s ? s.slice(11, 16) : '')
const latency = (r) => (r.replay ? 'replay' : r.timings?.total ? `${(r.timings.total / 1000).toFixed(1)} s` : '')

export default function Dashboard({ tick }) {
  const [dec, setDec] = useState('')
  const [q, setQ] = useState('')
  const dq = useDebounced(q)
  const runs = useApi(`/api/runs?${new URLSearchParams({ ...(dec && { decision: dec }), ...(dq && { q: dq }) })}`, [tick])
  const imp = useApi('/api/impact', [tick])
  return (
    <div>
      <PageHead eyebrow="Dashboard" title="Every decision, and the money it protected."
        lede="All runs on this demo server, newest first. Open one to see the page, the checks and the work done.">
        <a href="/api/export/payments.csv" download className="btn btn-ghost !py-1.5 text-[13px]"><Download size={14} strokeWidth={1.5} aria-hidden /> Payments CSV</a>
        <a href="/api/export/payments.json" download className="btn btn-ghost !py-1.5 text-[13px]">JSON</a>
      </PageHead>

      <section aria-labelledby="imp-h" className="mb-10">
        <h2 id="imp-h" className="sr-only">Impact</h2>
        {imp.error && !imp.data ? <ErrorBox error={imp.error} onRetry={imp.reload} title="Could not load the impact numbers" /> : ((m) => (
          <dl aria-busy={!imp.data} className="grid grid-cols-1 border-l border-t border-ink/15 sm:grid-cols-2 lg:grid-cols-4">
            {[
              ['Invoices decided', m.processed ?? 0, `${m.straight_through ?? 0} paid straight through`],
              ['Duplicates blocked', perCur(m.duplicates_blocked), 'not paid twice'],
              ['Frozen for bank risk', perCur(m.frozen), 'until a call-back confirms'],
              ['Over-billing held', perCur(m.overbilling_held), 'released on GRN or credit note'],
              ['Values filled', m.values_filled ?? 0, `${m.corrections ?? 0} auto-corrections, each labelled`],
              ['Human reviews', m.reviews ?? 0, m.reviews ? `average ${m.avg_review_s} s each` : 'none yet'],
              ['Median latency', m.median_latency_s != null ? `${m.median_latency_s} s` : '–', `${m.live_runs ?? 0} live runs${m.replayed_runs ? `, ${m.replayed_runs} cached replays excluded` : ''}`],
              ['Open tasks · watches', `${m.open_tasks ?? 0} · ${m.open_watches ?? 0}`, `${m.emails ?? 0} emails, ${m.emails_sent ?? 0} delivered`],
            ].map(([k, v, sub]) => (
              <div key={k} className="border-b border-r border-ink/15 px-4 py-4">
                <dt className="text-xs text-ink-60">{k}</dt>
                <dd className="num mt-1 text-[1.3rem] leading-tight text-ink">{v}</dd>
                <dd className="mt-1 text-xs text-ink-60">{sub}</dd>
              </div>
            ))}
          </dl>
        ))(imp.data || PLACEHOLDER)}
      </section>

      <section aria-labelledby="runs-h">
        <div className="mb-3 flex flex-wrap items-center gap-3">
          <h2 id="runs-h" className="mr-auto text-2xl">Runs</h2>
          <Segmented label="Filter by decision" value={dec} onChange={setDec}
            options={[['', 'All'], ['APPROVED', 'Approved'], ['PARTIAL', 'Partial'], ['HOLD', 'Hold'], ['REJECTED', 'Rejected'], ['SPLIT', 'Split']]} />
          <label className="relative block w-full sm:w-64">
            <span className="sr-only">Search runs</span>
            <Search size={14} strokeWidth={1.5} className="pointer-events-none absolute left-2.5 top-1/2 -translate-y-1/2 text-ink-60" aria-hidden />
            <input type="search" value={q} onChange={(e) => setQ(e.target.value)} placeholder="Invoice no., file or reason"
              className="w-full rounded-[7px] border border-ink-20 bg-paper py-1.5 pl-8 pr-2.5 text-[13px] placeholder:text-ink-60" />
          </label>
        </div>
        <Async q={runs} label="Loading runs…">{(rows) => rows.length === 0
          ? (dec || dq ? <Empty title="No runs match these filters" action={<button className="link" onClick={() => { setDec(''); setQ('') }}>Clear filters</button>} />
            : <Empty title="No runs yet" hint="Run a demo invoice or upload your own; every run appears here with its decision and reason." action={<a className="link" href="#/run">Go to Live run</a>} />)
          : <>
            {/* desktop: ledger table */}
            <div className="hidden overflow-x-auto md:block">
              <table className="ledger min-w-[900px]">
                <thead><tr><th scope="col">Run</th><th scope="col">Time</th><th scope="col">Vendor</th><th scope="col">Invoice</th><th scope="col">PO</th>
                  <th scope="col" className="n">Total</th><th scope="col" className="n">Payable</th><th scope="col">Decision</th><th scope="col">Why</th><th scope="col" className="n">Latency</th></tr></thead>
                <tbody>{rows.map((r) => (
                  <tr key={r.run_id} {...clickable(() => go('run', r.run_id))} className="cursor-pointer hover:bg-sand/40 focus:bg-sand/60 focus:outline-none">
                    <td className="num whitespace-nowrap text-[12px]">{r.run_id}</td><td className="num text-[12px] text-ink-60">{time(r.created_at)}</td>
                    <td className="max-w-[200px] truncate">{r.vendor_name || '–'}</td><td className="num text-[12px]">{r.invoice_no || r.internal_ref || '–'}</td>
                    <td className="num text-[12px]">{r.po_id || '–'}{r.po_inferred ? <span className="font-sans text-ink-60"> (inferred)</span> : ''}</td>
                    <td className="n whitespace-nowrap">{money(r.total, r.currency)}</td><td className="n whitespace-nowrap">{money(r.payable, r.currency)}</td>
                    <td><Badge d={r.decision} freeze={r.freeze} /></td>
                    <td className="max-w-[340px] text-[12.5px] text-ink-70"><span className="line-clamp-2">{r.explain?.headline || r.reason}</span></td>
                    <td className="n text-[12px] text-ink-60" title={r.replay ? 'Cached replay; not real latency' : undefined}>{latency(r)}</td>
                  </tr>))}</tbody>
              </table>
            </div>
            {/* mobile: cards */}
            <ul className="space-y-3 md:hidden">{rows.map((r) => (
              <li key={r.run_id}>
                <a href={`#/run/${r.run_id}`} className="card block p-4">
                  <div className="flex items-start justify-between gap-3"><span className="font-medium leading-snug">{r.vendor_name || 'Unknown vendor'}</span><Badge d={r.decision} freeze={r.freeze} small /></div>
                  <div className="num mt-1 flex flex-wrap gap-x-3 text-[12px] text-ink-60"><span>{r.invoice_no || r.internal_ref || '–'}</span><span>{money(r.total, r.currency)}</span><span>{time(r.created_at)}</span></div>
                  <p className="mt-2 text-[13px] leading-snug text-ink-70">{r.explain?.headline || r.reason}</p>
                </a>
              </li>))}
            </ul>
          </>}
        </Async>
      </section>
    </div>
  )
}
