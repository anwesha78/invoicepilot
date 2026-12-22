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
export const DECISION_STYLE = {
  APPROVED: 'bg-emerald-100 text-emerald-800 border-emerald-300',
  PARTIAL: 'bg-amber-100 text-amber-800 border-amber-300',
  HOLD: 'bg-orange-100 text-orange-800 border-orange-300',
  REJECTED: 'bg-rose-100 text-rose-800 border-rose-300',
  SPLIT: 'bg-sky-100 text-sky-800 border-sky-300',
  ERROR: 'bg-slate-200 text-slate-700 border-slate-300',
}

export const SEV_STYLE = {
  pass: 'bg-emerald-500', info: 'bg-sky-400', signal: 'bg-yellow-400', partial: 'bg-amber-500', hold: 'bg-orange-500',
  freeze: 'bg-rose-600', reject: 'bg-rose-700',
}

export function Badge({ d, freeze }) {
  if (!d) return <span className="text-slate-400">running…</span>
  return (
    <span className={`inline-block rounded border px-2 py-0.5 text-xs font-semibold ${DECISION_STYLE[d] || 'bg-slate-100'}`}>
      {d}{freeze ? ' · FROZEN' : ''}
    </span>
  )
}

export function Loading({ label = 'Loading…', className = '' }) {
  return (
    <div role="status" aria-live="polite" className={`flex items-center gap-2 p-4 text-sm text-slate-500 ${className}`}>
      <span className="h-3 w-3 animate-spin rounded-full border-2 border-slate-300 border-t-slate-600" aria-hidden />
      {label}
    </div>
  )
}

export function ErrorBox({ error, onRetry, title = 'Something went wrong' }) {
  if (!error) return null
  return (
    <div role="alert" className="rounded-lg border border-rose-200 bg-rose-50 p-3 text-sm text-rose-800">
      <b>{title}.</b> {String(error.message || error)}
      {onRetry && <button onClick={onRetry} className="ml-2 rounded border border-rose-300 bg-white px-2 py-0.5 text-xs">Try again</button>}
    </div>
  )
}

export function Empty({ title, hint, action }) {
  return (
    <div className="rounded-lg border border-dashed bg-white p-8 text-center">
      <div className="text-sm font-medium text-slate-700">{title}</div>
      {hint && <div className="mx-auto mt-1 max-w-md text-xs text-slate-500">{hint}</div>}
      {action && <div className="mt-3">{action}</div>}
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
  const read = () => { const [, page = 'run', arg = null] = window.location.hash.split('/'); return { page: page || 'run', arg } }
  const [r, setR] = useState(read)
  useEffect(() => { const h = () => setR(read()); window.addEventListener('hashchange', h); return () => window.removeEventListener('hashchange', h) }, [])
  return r
}
export const go = (page, arg) => { window.location.hash = `#/${page}${arg ? '/' + arg : ''}` }

// keyboard-accessible clickable row props
export const clickable = (fn) => ({ role: 'button', tabIndex: 0, onClick: fn, onKeyDown: (e) => { if (e.key === 'Enter' || e.key === ' ') { e.preventDefault(); fn() } } })
