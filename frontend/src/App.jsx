import { lazy, Suspense, useEffect, useRef, useState } from 'react'
import { Menu, RotateCcw, X } from 'lucide-react'
import { Empty, ErrorBoundary, go, Loading, post, useAction, useRoute } from './api.jsx'
import Home from './Home.jsx'

const RunPage = lazy(() => import('./RunPage.jsx'))
const Dashboard = lazy(() => import('./pages/Dashboard.jsx'))
const Review = lazy(() => import('./pages/Review.jsx'))
const Outbox = lazy(() => import('./pages/Outbox.jsx'))
const Metrics = lazy(() => import('./pages/Metrics.jsx'))
const About = lazy(() => import('./pages/About.jsx'))

export const PAGES = [['home', 'Home'], ['run', 'Live run'], ['dashboard', 'Dashboard'], ['review', 'Review queue'], ['outbox', 'Outbox'], ['metrics', 'Metrics'], ['about', 'About']]
const ALIASES = { tasks: 'outbox', impact: 'dashboard' }          // old links keep working

export default function App() {
  const route = useRoute()
  const page = ALIASES[route.page] || route.page
  const { arg } = route
  const [tick, setTick] = useState(0)          // bumps after a run finishes or the demo is reset -> lists reload
  const bump = () => setTick((t) => t + 1)
  useEffect(() => { const l = PAGES.find(([k]) => k === page); document.title = `${l && page !== 'home' ? l[1] + ' · ' : ''}InvoicePilot` }, [page])
  return (
    <div className="min-h-screen overflow-x-clip">
      <a href="#main" onClick={(e) => { e.preventDefault(); document.getElementById('main')?.focus() }}
        className="sr-only focus:not-sr-only focus:absolute focus:left-4 focus:top-3 focus:z-50 focus:rounded focus:bg-paper focus:px-3 focus:py-2">Skip to content</a>
      <Header page={page} onReset={() => { bump(); if (page === 'run') go('run') }} />
      <main id="main" tabIndex={-1} className={`min-h-[85vh] outline-none ${page === 'home' ? '' : 'mx-auto max-w-[1440px] px-4 py-8 sm:px-6'}`}>
        <ErrorBoundary resetKey={page + arg}>
          <Suspense fallback={<Loading label="Loading the page…" />}>
            {page === 'home' && <Home />}
            {page === 'run' && <RunPage runId={arg} onDone={bump} />}
            {page === 'dashboard' && <Dashboard tick={tick} />}
            {page === 'review' && <Review tick={tick} />}
            {page === 'outbox' && <Outbox tick={tick} />}
            {page === 'metrics' && <Metrics />}
            {page === 'about' && <About />}
            {!PAGES.some(([k]) => k === page) && <Empty title="Page not found" hint="This address does not match a page." action={<a className="link" href="#/">Go home</a>} />}
          </Suspense>
        </ErrorBoundary>
      </main>
      <footer className="mt-16 border-t border-ink/15">
        <div className="mx-auto flex max-w-[1440px] flex-wrap items-center justify-between gap-3 px-4 py-6 text-xs text-ink-60 sm:px-6">
          <span><span className="font-serif text-sm text-ink">InvoicePilot</span> · the AI reads, the rules decide.</span>
          <span>Synthetic demo data · emails go only to a test inbox</span>
        </div>
      </footer>
    </div>
  )
}

function Header({ page, onReset }) {
  const [open, setOpen] = useState(false)
  const btn = useRef(null)
  const panel = useRef(null)
  useEffect(() => { setOpen(false) }, [page])
  useEffect(() => {
    if (!open) return
    const key = (e) => { if (e.key === 'Escape') { setOpen(false); btn.current?.focus() } }
    const click = (e) => { if (!panel.current?.contains(e.target) && !btn.current?.contains(e.target)) setOpen(false) }
    document.addEventListener('keydown', key); document.addEventListener('pointerdown', click)
    panel.current?.querySelector('a')?.focus()
    return () => { document.removeEventListener('keydown', key); document.removeEventListener('pointerdown', click) }
  }, [open])
  return (
    <header className="relative z-30 border-b border-ink/15">
      <div className="mx-auto flex max-w-[1440px] items-center gap-x-8 px-4 py-4 sm:px-6">
        <a href="#/" className="flex shrink-0 items-baseline gap-2" aria-label="InvoicePilot home">
          <span className="font-serif text-[1.45rem] font-[560] tracking-[-0.01em]">InvoicePilot</span>
          <span className="h-1.5 w-1.5 translate-y-[-3px] rounded-full bg-terracotta" aria-hidden />
        </a>
        {/* desktop: tabs */}
        <nav aria-label="Main" className="hidden min-w-0 gap-1 md:flex">
          {PAGES.map(([k, label]) => (
            <a key={k} href={`#/${k}`} aria-current={page === k ? 'page' : undefined}
              className={`whitespace-nowrap border-b px-2 py-1.5 text-[13.5px] transition-colors ${page === k ? 'border-ink text-ink' : 'border-transparent text-ink-60 hover:text-ink'}`}>{label}</a>
          ))}
        </nav>
        <div className="ml-auto hidden md:block"><ResetDemo onReset={onReset} /></div>
        {/* mobile: menu button */}
        <button ref={btn} type="button" onClick={() => setOpen((o) => !o)} aria-expanded={open} aria-controls="mobile-menu"
          className="btn btn-ghost ml-auto !px-3 !py-1.5 text-[13px] md:hidden">
          {open ? <X size={16} strokeWidth={1.5} aria-hidden /> : <Menu size={16} strokeWidth={1.5} aria-hidden />} Menu
        </button>
      </div>
      {open && (
        <div ref={panel} id="mobile-menu" className="absolute inset-x-0 top-full border-b border-ink/15 bg-ivory shadow-[0_18px_30px_-20px_rgba(30,28,25,.45)] md:hidden">
          <nav aria-label="Main" className="mx-auto max-w-[1440px] px-4 py-2">
            <ul>
              {PAGES.map(([k, label]) => (
                <li key={k} className="border-b border-ink/10">
                  <a href={`#/${k}`} aria-current={page === k ? 'page' : undefined} onClick={() => setOpen(false)}
                    className={`flex items-center justify-between py-3 text-[15px] ${page === k ? 'font-medium text-ink' : 'text-ink-70'}`}>
                    {label}{page === k && <span className="h-1.5 w-1.5 rounded-full bg-terracotta" aria-hidden />}
                  </a>
                </li>
              ))}
            </ul>
            <div className="py-3"><ResetDemo onReset={() => { setOpen(false); onReset() }} stacked /></div>
          </nav>
        </div>
      )}
    </header>
  )
}

function ResetDemo({ onReset, stacked }) {
  const a = useAction()
  const [confirm, setConfirm] = useState(false)
  useEffect(() => { if (a.result) { const t = setTimeout(a.clear, 4000); return () => clearTimeout(t) } }, [a.result]) // eslint-disable-line
  return (
    <div className={`flex items-center gap-2 text-[13px] ${stacked ? 'flex-wrap' : ''}`}>
      {a.result && <span role="status" className="text-sage-deep">Demo reset: clean snapshot restored.</span>}
      {a.error && <span role="alert" className="text-oxblood">Reset failed: {a.error.message}</span>}
      {confirm ? <>
        <span className={`text-ink-70 ${stacked ? 'w-full' : 'hidden xl:inline'}`}>Clear demo runs, payments, outbox and clock?</span>
        <button disabled={a.busy} onClick={async () => { setConfirm(false); if (await a.run(() => post('/api/demo/reset'))) onReset() }} className="btn btn-primary !px-3 !py-1.5 text-[13px]">Yes, reset</button>
        <button onClick={() => setConfirm(false)} className="btn btn-ghost !px-3 !py-1.5 text-[13px]">Cancel</button>
      </> : <button disabled={a.busy} onClick={() => setConfirm(true)} className="btn btn-ghost !px-3 !py-1.5 text-[13px]"><RotateCcw size={14} strokeWidth={1.5} aria-hidden />{a.busy ? 'Resetting…' : 'Reset demo'}</button>}
    </div>
  )
}
