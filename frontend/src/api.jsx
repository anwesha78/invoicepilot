import { Component, useCallback, useEffect, useRef, useState } from 'react'

// ------------------------------------------------------------------ HTTP
async function parse(r) {
  if (r.ok) return r.json()
  let msg = `${r.status} ${r.statusText}`
  try {
    const j = await r.json()
    if (j.detail) msg = typeof j.detail === 'string' ? j.detail : j.detail.map?.((d) => d.msg).join('; ') || msg
  } catch { /* not JSON */ }
  const e = new Error(msg)
  e.status = r.status
  throw e
}

export async function get(path, { signal } = {}) {
  let r
  try { r = await fetch(path, { signal }) } catch (e) { if (e.name === 'AbortError') throw e; throw new Error('Cannot reach the server. Is it running?') }
  return parse(r)
}

export async function post(path, fields = {}) {
  const fd = new FormData()
  for (const [k, v] of Object.entries(fields)) if (v !== undefined && v !== null && v !== '') fd.append(k, v)
  let r
  try { r = await fetch(path, { method: 'POST', body: fd }) } catch { throw new Error('Cannot reach the server. Is it running?') }
  return parse(r)
}

// useApi(path, deps): {data, error, loading, reload}. Stale responses are dropped; path=null skips the request.
export function useApi(path, deps = []) {
  const [state, setState] = useState({ data: null, error: null, loading: !!path })
  const seq = useRef(0)
  const load = useCallback(() => {
    if (!path) { setState({ data: null, error: null, loading: false }); return }
    const n = ++seq.current
    setState((s) => ({ ...s, loading: true, error: null }))
    get(path).then((data) => n === seq.current && setState({ data, error: null, loading: false }))
      .catch((error) => n === seq.current && setState((s) => ({ ...s, error, loading: false })))
  }, [path]) // eslint-disable-line
  useEffect(load, [load, ...deps]) // eslint-disable-line
  return { ...state, reload: load }
}

// useAction(): run a POST with busy + error state, no alert()
export function useAction() {
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState(null)
  const [result, setResult] = useState(null)
  const run = useCallback(async (fn) => {
    setBusy(true); setError(null)
    try { const r = await fn(); setResult(r); return r } catch (e) { setError(e); return null } finally { setBusy(false) }
  }, [])
  return { busy, error, result, run, clear: () => { setError(null); setResult(null) } }
}

// ------------------------------------------------------------------ formatting
export const money = (v, cur = '') =>
  v === null || v === undefined || v === '' || Number.isNaN(Number(v)) ? '–'
    : `${cur ? cur + ' ' : ''}${Number(v).toLocaleString('en-IN', { minimumFractionDigits: 2, maximumFractionDigits: 2 })}`

export const pct = (v, d = 1) => (v === null || v === undefined ? '–' : `${(v * 100).toFixed(d)}%`)

export const secs = (ms) => (ms === null || ms === undefined ? '' : ms < 1000 ? `${Math.round(ms)} ms` : `${(ms / 1000).toFixed(1)} s`)

// ------------------------------------------------------------------ status UI
// decision chips (AA: white on sage 4.8:1, ink on ochre 6.4:1, ochre-deep text 4.8:1, white on oxblood 8.3:1)
export const DECISION_STYLE = {
  APPROVED: 'bg-sage text-white border-sage',
  PARTIAL: 'bg-paper text-ochre-deep border-ochre',
  HOLD: 'bg-ochre text-ink border-ochre',
  REJECTED: 'bg-oxblood text-white border-oxblood',
  FROZEN: 'bg-oxblood text-white border-oxblood',
  SPLIT: 'bg-paper text-ink-70 border-ink-20',
  ERROR: 'bg-sand text-ink border-ink-20',
}

export const SEV_STYLE = {
  pass: 'bg-sage', info: 'bg-ink-60', signal: 'bg-ochre', partial: 'bg-ochre', hold: 'bg-ochre',
  freeze: 'bg-oxblood', reject: 'bg-oxblood',
}

export function Badge({ d, freeze }) {
  if (!d) return <span className="text-ink-60">running…</span>
  const k = freeze ? 'FROZEN' : d
  return (
    <span className={`num inline-flex items-center rounded-[5px] border px-2 py-[3px] text-[11px] font-semibold tracking-[.08em] ${DECISION_STYLE[k] || DECISION_STYLE.SPLIT}`}>
      {d}{freeze ? ' · FROZEN' : ''}
    </span>
  )
}

export function Loading({ label = 'Loading…', className = '' }) {
  return (
    <div role="status" aria-live="polite" className={`flex items-center gap-2 p-4 text-sm text-ink-60 ${className}`}>
      <span className="h-3 w-3 animate-spin rounded-full border-2 border-ink-20 border-t-terracotta" aria-hidden />
      {label}
    </div>
  )
}

export function ErrorBox({ error, onRetry, title = 'Something went wrong' }) {
  if (!error) return null
  return (
    <div role="alert" className="rounded-md border border-oxblood/30 bg-oxblood/[.04] p-3 text-sm text-oxblood">
      <b>{title}.</b> {String(error.message || error)}
      {onRetry && <button onClick={onRetry} className="ml-2 rounded border border-oxblood/40 bg-paper px-2 py-0.5 text-xs">Try again</button>}
    </div>
  )
}

export function Empty({ title, hint, action }) {
  return (
    <div className="rounded-lg border border-dashed border-ink-20 bg-paper/60 px-6 py-10 text-center">
      <div className="font-serif text-lg text-ink">{title}</div>
      {hint && <div className="mx-auto mt-1.5 max-w-md text-sm text-ink-60">{hint}</div>}
      {action && <div className="mt-4 text-sm">{action}</div>}
    </div>
  )
}

// shows loading / error / content for a useApi() result
export function Async({ q, label, children }) {
  if (q.error && !q.data) return <ErrorBox error={q.error} onRetry={q.reload} />
  if (!q.data) return <Loading label={label} />
  return <>{q.error && <ErrorBox error={q.error} onRetry={q.reload} title="Refresh failed" />}{children(q.data)}</>
}

export class ErrorBoundary extends Component {
  constructor(p) { super(p); this.state = { error: null } }
  static getDerivedStateFromError(error) { return { error } }
  componentDidUpdate(prev) { if (prev.resetKey !== this.props.resetKey && this.state.error) this.setState({ error: null }) }
  render() {
    if (this.state.error) return <ErrorBox error={this.state.error} title="This page failed to render" onRetry={() => this.setState({ error: null })} />
    return this.props.children
  }
}

// ------------------------------------------------------------------ routing (#/page/arg)
export function useRoute() {
  const read = () => { const [, page = 'home', arg = null] = window.location.hash.split('/'); return { page: page || 'home', arg } }
  const [r, setR] = useState(read)
  useEffect(() => { const h = () => setR(read()); window.addEventListener('hashchange', h); return () => window.removeEventListener('hashchange', h) }, [])
  return r
}
export const go = (page, arg) => { window.location.hash = `#/${page}${arg ? '/' + arg : ''}` }

// keyboard-accessible clickable row props
export const clickable = (fn) => ({ role: 'button', tabIndex: 0, onClick: fn, onKeyDown: (e) => { if (e.key === 'Enter' || e.key === ' ') { e.preventDefault(); fn() } } })
