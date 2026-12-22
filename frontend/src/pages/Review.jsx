import { ArrowRight, RefreshCw } from 'lucide-react'
import { Async, Badge, Empty, money, PageHead, RuleChip, useApi } from '../api.jsx'

export default function Review({ tick }) {
  const q = useApi('/api/review', [tick])
  return (
    <div>
      <PageHead eyebrow="Review queue" title="Invoices waiting for a person."
        lede="Held invoices land here with the reason in plain English. Open one to approve, reject, or correct a value and re-run every check. Reviewer time is recorded.">
        <button onClick={q.reload} disabled={q.loading} className="btn btn-ghost !py-1.5 text-[13px]"><RefreshCw size={14} strokeWidth={1.5} className={q.loading ? 'motion-safe:animate-spin' : ''} aria-hidden /> Refresh</button>
      </PageHead>
      <Async q={q} label="Loading the review queue…">{(rows) => rows.length === 0
        ? <Empty title="Nothing waiting for review" hint="Invoices that need a human (HOLD, or FROZEN for bank-detail risk) appear here. Try the demos “Near-duplicate, date shifted” or “No PO, two candidate POs”." action={<a className="link" href="#/run">Go to Live run</a>} />
        : <>
          <p className="mb-4 text-sm text-ink-60"><span className="num text-ink">{rows.length}</span> on hold · {rows.filter((r) => r.freeze).length} frozen for bank-detail risk</p>
          <ul className="grid gap-4 lg:grid-cols-2">
            {rows.map((r) => (
              <li key={r.run_id} className="card flex flex-col p-5">
                <div className="flex flex-wrap items-start justify-between gap-3">
                  <div className="min-w-0">
                    <h2 className="text-lg leading-snug">{r.vendor_name || 'Unknown vendor'}</h2>
                    <div className="num mt-0.5 flex flex-wrap gap-x-3 text-[12px] text-ink-60"><span>{r.invoice_no || r.internal_ref || '–'}</span><span>{money(r.total, r.currency)}</span><span>{r.run_id}</span></div>
                  </div>
                  <Badge d={r.decision} freeze={r.freeze} />
                </div>
                <p className="mt-3 text-[14px] leading-snug text-ink">{r.explain?.headline || r.reason}</p>
                {r.explain?.points?.length > 0 && (
                  <ul className="mt-3 space-y-2">
                    {r.explain.points.slice(0, 4).map((p) => <li key={p.rule_id} className="flex items-start gap-2 text-[13px] leading-snug text-ink-70"><RuleChip id={p.rule_id} sev={p.severity} /><span>{p.text}</span></li>)}
                    {r.explain.points.length > 4 && <li className="pl-[46px] text-xs text-ink-60">and {r.explain.points.length - 4} more</li>}
                  </ul>
                )}
                <div className="mt-auto pt-4"><a href={`#/run/${r.run_id}`} className="btn btn-primary !py-1.5 text-[13px]">Open and decide <ArrowRight size={14} strokeWidth={1.75} aria-hidden /></a></div>
              </li>
            ))}
          </ul>
        </>}
      </Async>
    </div>
  )
}
