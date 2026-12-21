export async function get(path) {
  const r = await fetch(path)
  if (!r.ok) throw new Error(`${r.status} ${await r.text()}`)
  return r.json()
}

export async function post(path, fields = {}) {
  const fd = new FormData()
  for (const [k, v] of Object.entries(fields)) if (v !== undefined && v !== null) fd.append(k, v)
  const r = await fetch(path, { method: 'POST', body: fd })
  if (!r.ok) throw new Error(`${r.status} ${await r.text()}`)
  return r.json()
}

export const money = (v, cur = '') =>
  v === null || v === undefined ? '-' : `${cur ? cur + ' ' : ''}${Number(v).toLocaleString('en-IN', { minimumFractionDigits: 2, maximumFractionDigits: 2 })}`

export const DECISION_STYLE = {
  APPROVED: 'bg-emerald-100 text-emerald-800 border-emerald-300',
  PARTIAL: 'bg-amber-100 text-amber-800 border-amber-300',
  HOLD: 'bg-orange-100 text-orange-800 border-orange-300',
  REJECTED: 'bg-rose-100 text-rose-800 border-rose-300',
  SPLIT: 'bg-sky-100 text-sky-800 border-sky-300',
}

export const SEV_STYLE = {
  pass: 'bg-emerald-500', info: 'bg-sky-400', signal: 'bg-yellow-400', partial: 'bg-amber-500', hold: 'bg-orange-500',
  freeze: 'bg-rose-600', reject: 'bg-rose-700',
}

export function Badge({ d, freeze }) {
  if (!d) return <span className="text-slate-400">…</span>
  return (
    <span className={`inline-block rounded border px-2 py-0.5 text-xs font-semibold ${DECISION_STYLE[d] || 'bg-slate-100'}`}>
      {d}{freeze ? ' · FROZEN' : ''}
    </span>
  )
}
