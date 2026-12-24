import { lazy, Suspense, useEffect, useState } from 'react'
import { ArrowRight, BarChart3, Copy, FileSearch, Landmark, PackageCheck, Play, ScanText, Scale, Send, ShieldCheck } from 'lucide-react'
import { drawSampleInvoice, FIELDS } from './sampleInvoice.js'
import { CARD_H, CARD_W, FieldCard, spread } from './FieldCard.jsx'
import { go, pct, post, useAction, useApi } from './api.jsx'

const Hero3D = lazy(() => import('./Hero3D.jsx'))

const reducedMotion = () => window.matchMedia?.('(prefers-reduced-motion: reduce)').matches
function webgl() {
  try { const c = document.createElement('canvas'); return !!(c.getContext('webgl2') || c.getContext('webgl')) } catch { return false }
}

export default function Home() {
  return (
    <div>
      <Hero />
      <HowItWorks />
      <Cases />
      <Closing />
    </div>
  )
}

// ------------------------------------------------------------------ hero
// the measured false-approval result on the final, pre-registered test set (served from results/metrics.json, never typed)
function faTile(m) {
  const fa = m?.splits?.[m?.final]?.table1?.false_approvals
  if (!fa || fa.value !== 0 || !fa.wilson95) return ['Target', '0 false approvals', null]
  return ['Measured on the final test (v3)', '0 false approvals', `0 of ${fa.n_negatives} should-not-pay invoices · 95% upper bound ${pct(fa.wilson95[1])} (Wilson)`]
}

function Hero() {
  const m = useApi('/api/metrics')
  const [sheet, setSheet] = useState(null)
  const [want3d, setWant3d] = useState(false)
  const [ready3d, setReady3d] = useState(false)
  useEffect(() => {
    let alive = true
    drawSampleInvoice().then((s) => alive && setSheet(s))
    if (reducedMotion() || !webgl() || window.innerWidth < 1024) return () => { alive = false }
    // 3D is a progressive enhancement (a parallax that follows the pointer): load it on the first pointer move, scroll or
    // key press, when the browser is idle, so it never competes with the first paint
    const evs = ['pointermove', 'scroll', 'keydown', 'touchstart']
    let id = null
    const start = () => {
      evs.forEach((e) => window.removeEventListener(e, start))
      id = window.requestIdleCallback ? requestIdleCallback(() => alive && setWant3d(true), { timeout: 800 }) : setTimeout(() => alive && setWant3d(true), 200)
    }
    evs.forEach((e) => window.addEventListener(e, start, { passive: true, once: true }))
    return () => { alive = false; evs.forEach((e) => window.removeEventListener(e, start)); if (id !== null) (window.cancelIdleCallback ? cancelIdleCallback(id) : clearTimeout(id)) }
  }, [])
  return (
    <section aria-labelledby="hero-h" className="relative mx-auto grid max-w-[1240px] items-center gap-10 px-4 pb-16 pt-10 sm:px-6 xl:grid-cols-[1fr_1.05fr] xl:pt-16">
      <div className="relative z-10">
        <p className="eyebrow">Accounts payable · verified before payment</p>
        <h1 id="hero-h" className="mt-5 text-[2.35rem] font-[450] leading-[1.06] text-ink sm:text-[3.4rem] xl:text-[3.9rem]">
          Every invoice, read, checked and decided <span className="italic text-terracotta">before a rupee leaves.</span>
        </h1>
        <p className="mt-6 max-w-[34rem] text-[1.06rem] leading-relaxed text-ink-70">
          InvoicePilot reads a supplier invoice, checks every value against the page and your own records, and decides to pay,
          pay in part, hold or reject. Each decision names the rule behind it. The AI only reads; the rules decide.
        </p>
        <div className="mt-8 flex flex-wrap gap-3">
          <a href="#/run" className="btn btn-primary">Run a live demo <ArrowRight size={16} strokeWidth={1.75} aria-hidden /></a>
          <a href="#/metrics" className="btn btn-ghost"><BarChart3 size={16} strokeWidth={1.5} aria-hidden /> See the metrics</a>
        </div>
        <dl className="mt-12 grid max-w-[34rem] grid-cols-1 border-t border-ink sm:grid-cols-3 sm:pt-4">
          {[faTile(m.data), ['Every value', 'traced to the page'], ['Every decision', 'a named rule']].map(([k, v, sub]) => (
            <div key={v} className="border-b border-ink/10 py-3 sm:border-0 sm:py-0 sm:pr-3">
              <dt className="text-xs text-ink-60">{k}</dt><dd className="mt-1 font-serif text-[1.05rem] leading-snug">{v}</dd>
              {sub && <dd className="mt-1 text-[11.5px] leading-snug text-ink-60">{sub}</dd>}
            </div>
          ))}
        </dl>
      </div>

      {/* phones: the sheet alone at full width, the four fields as cards under it */}
      <div className="sm:hidden" aria-hidden>
        <div className="sheet relative overflow-hidden">
          {sheet ? <img src={sheet.url} alt="" className="block w-full" /> : <div className="aspect-[1024/1448] w-full bg-paper" />}
          {sheet && FIELDS.map((f) => <Box key={f.key} r={sheet.rects[f.key]} />)}
        </div>
        <div className="mt-4 grid grid-cols-2 gap-2.5">{FIELDS.map((f) => <FieldCard key={f.key} f={f} className="w-full" wrap />)}</div>
      </div>

      {/* tablets and up: tilted sheet, cards in the right margin tied to their source by leader lines */}
      <div className="relative hidden h-[560px] sm:block xl:h-[620px]" aria-hidden>
        <div className={`absolute inset-0 transition-opacity duration-700 ${ready3d ? 'opacity-0' : 'opacity-100'}`}>
          <StaticSheet sheet={sheet} />
        </div>
        {want3d && sheet && (
          <div className={`absolute inset-0 transition-opacity duration-700 ${ready3d ? 'opacity-100' : 'opacity-0'}`}>
            <Suspense fallback={null}><Hero3D sheet={sheet} onReady={() => setTimeout(() => setReady3d(true), 120)} /></Suspense>
          </div>
        )}
      </div>
      <p className="sr-only">Illustration: a sample invoice with its vendor, invoice number, purchase order and total picked out by the reader.</p>
    </section>
  )
}

const Box = ({ r }) => {
  const [x0, y0, x1, y1] = r
  return <div className="absolute rounded-[3px] bg-terracotta/15 ring-1 ring-terracotta/60" style={{ left: `${x0 * 100}%`, top: `${y0 * 100}%`, width: `${(x1 - x0) * 100}%`, height: `${(y1 - y0) * 100}%` }} />
}

function StaticSheet({ sheet }) {
  const H = 480, W = Math.round((H * 1024) / 1448), GAP = 28
  const total = W + GAP + CARD_W
  const ys = sheet ? spread(FIELDS.map((f) => ((sheet.rects[f.key][1] + sheet.rects[f.key][3]) / 2) * H), CARD_H + 10, CARD_H / 2, H - CARD_H / 2) : []
  return (
    <div className="absolute left-1/2 top-1/2 -translate-x-1/2 -translate-y-1/2" style={{ width: total, height: H, perspective: '1600px' }}>
      <div className="relative h-full w-full" style={{ transform: 'rotateX(4deg) rotateY(-7deg) rotateZ(-1deg)', transformStyle: 'preserve-3d' }}>
        <div className="sheet absolute left-0 top-0 overflow-hidden" style={{ width: W, height: H }}>
          {sheet ? <img src={sheet.url} alt="" width={W} height={H} className="h-full w-full" /> : <div className="h-full w-full bg-paper" />}
          {sheet && FIELDS.map((f) => <Box key={f.key} r={sheet.rects[f.key]} />)}
        </div>
        {sheet && <>
          <svg className="pointer-events-none absolute left-0 top-0 overflow-visible" width={total} height={H} style={{ transform: 'translateZ(20px)' }}>
            {FIELDS.map((f, i) => {
              const [, y0, x1, y1] = sheet.rects[f.key]
              const fx = x1 * W + 5, fy = ((y0 + y1) / 2) * H, cy = ys[i]
              return (
                <g key={f.key}>
                  <circle cx={fx} cy={fy} r="2.5" fill="#C4572F" />
                  <path d={`M${fx},${fy} L${W + GAP * 0.45},${fy} L${W + GAP - 4},${cy}`} fill="none" stroke="#1E1C19" strokeOpacity=".45" strokeWidth="1" />
                </g>
              )
            })}
          </svg>
          {FIELDS.map((f, i) => (
            <div key={f.key} data-card className="absolute" style={{ left: W + GAP, top: ys[i] - CARD_H / 2, transform: 'translateZ(40px)' }}><FieldCard f={f} /></div>
          ))}
        </>}
      </div>
    </div>
  )
}

// ------------------------------------------------------------------ how it works
const STEPS = [
  [ScanText, 'Read', 'Text PDFs are read from their text layer; scans and photos are straightened and read twice, by OCR plus a language model and by a vision model.', 'Two independent readers'],
  [FileSearch, 'Prove', 'Every value must be found on the page and add up: line amounts, subtotal, tax and total are rebuilt. Missing values are filled only from your own records, and labelled.', 'Grounded on the page'],
  [Scale, 'Decide', 'Seven intake checks and twenty-eight rules across four defences decide: approve, pay in part, hold or reject. No model ever decides whether to pay.', 'Rules, not prompts'],
  [Send, 'Act', 'A payment record on the verified account, the ledger entry, emails to the vendor or controller, call-back tasks, and watches that release held money on their own.', 'Work done, not just flagged'],
]

function HowItWorks() {
  return (
    <section aria-labelledby="how-h" className="border-y border-ink/15 bg-paper/50">
      <div className="mx-auto max-w-[1240px] px-4 py-16 sm:px-6">
        <p className="eyebrow">How it works</p>
        <h2 id="how-h" className="mt-3 max-w-2xl text-[2rem] leading-tight sm:text-[2.4rem]">Four steps, for every invoice.</h2>
        <ol className="mt-10 grid border-t border-ink md:grid-cols-2 xl:grid-cols-4">
          {STEPS.map(([Icon, t, d, tag], i) => (
            <li key={t} className="border-b border-ink/10 py-6 md:pr-8 xl:border-b-0">
              <div className="flex items-center gap-3">
                <span className="num text-sm text-terracotta-deep">{String(i + 1).padStart(2, '0')}</span>
                <Icon size={20} strokeWidth={1.25} aria-hidden />
              </div>
              <h3 className="mt-4 text-[1.5rem]">{t}</h3>
              <p className="mt-2 text-[14.5px] leading-relaxed text-ink-70">{d}</p>
              <p className="mt-4 text-xs font-semibold uppercase tracking-[.12em] text-ink-60">{tag}</p>
            </li>
          ))}
        </ol>
      </div>
    </section>
  )
}

// ------------------------------------------------------------------ the four real-world cases
const CASES = [
  { d: 'D1', icon: Copy, title: 'The same bill, twice', demo: 'demo-003-d1-rescan', demoTitle: 'Re-scan of a paid invoice',
    story: 'A paid invoice comes back as a re-scan, with a new number, or with a shifted date. Money paid twice rarely comes back.',
    checks: 'File and page fingerprints, normalised invoice numbers, content fingerprints, near-matches and the in-flight queue.' },
  { d: 'D2', icon: Landmark, title: 'The new bank account', demo: 'demo-008-d2-pressure-plus-change', demoTitle: 'Urgent new bank account',
    story: 'A real vendor’s invoice asks for payment to a new account, often with urgency. This is the classic business email compromise.',
    fact: ['About $3.0 B', 'lost to business email compromise in 2025, per the FBI’s IC3 report.', 'https://securityweek.com/fbi-cybercrime-losses-neared-21-billion-in-2025'],
    checks: 'Account, IFSC and SWIFT against the verified master, holder name, sender domain, pressure wording and account reuse.' },
  { d: 'D3', icon: PackageCheck, title: 'More than was delivered', demo: 'demo-010-d3-qty-over-received', demoTitle: 'Billed more than received',
    story: 'Ten units billed, eight received; a unit price quietly raised; a fee nobody agreed. Each is small, and they add up.',
    checks: 'A line-by-line 3-way match of invoice, purchase order and goods receipt, within 2% or ₹500, whichever is lower.' },
  { d: 'D4', icon: ShieldCheck, title: 'The messy file', demo: 'demo-014-d4-no-po-unique', demoTitle: 'No PO, unique match',
    story: 'A phone photo, a rotated scan, a missing PO number, a total that cannot be read. Real inboxes are full of them.',
    checks: 'Image repair, two readers that must agree, grounding on the page, arithmetic rebuild and fills only from trusted data.' },
]

function Cases() {
  const m = useApi('/api/metrics')
  const act = useAction()
  const [busy, setBusy] = useState(null)
  const t2 = m.data?.splits?.[m.data?.final]?.table2
  async function run(c) {
    setBusy(c.demo)
    const r = await act.run(() => post(`/api/demo/run/${c.demo}`))
    setBusy(null)
    if (r?.run_id) { window.__scrollToRun = true; go('run', r.run_id) }
  }
  return (
    <section aria-labelledby="cases-h" className="mx-auto max-w-[1240px] px-4 py-16 sm:px-6">
      <p className="eyebrow">Four defences</p>
      <h2 id="cases-h" className="mt-3 max-w-3xl text-[2rem] leading-tight sm:text-[2.4rem]">Four ways money leaves when it shouldn’t, and the check for each.</h2>
      <p className="mt-3 max-w-2xl text-[15px] text-ink-70">Measured numbers come from test v3, the final pre-registered test set; the Metrics page has v1, v2 and v3 in full, with every miss and false approval.</p>
      {act.error && <p role="alert" className="mt-4 text-sm text-oxblood">Could not start the demo: {act.error.message}</p>}
      <div className="mt-10 grid gap-6 md:grid-cols-2">
        {CASES.map((c) => {
          const r = t2?.[c.d]
          const Icon = c.icon
          return (
            <article key={c.d} className="card flex flex-col p-6">
              <div className="flex items-center gap-3">
                <span className="num rounded-[4px] border border-ink-20 px-1.5 py-px text-[11px] font-semibold text-ink-70">{c.d}</span>
                <Icon size={18} strokeWidth={1.25} aria-hidden />
              </div>
              <h3 className="mt-4 text-[1.55rem] leading-tight">{c.title}</h3>
              <p className="mt-2 text-[14.5px] leading-relaxed text-ink-70">{c.story}</p>
              {c.fact && <p className="mt-4 border-l-2 border-terracotta pl-3 text-sm text-ink-70"><span className="num font-semibold text-ink">{c.fact[0]}</span> {c.fact[1]}{' '}
                <a className="link text-xs" href={c.fact[2]} target="_blank" rel="noreferrer">Source</a></p>}
              <dl className="mt-5 grid grid-cols-2 gap-4 border-t border-ink pt-3 text-sm">
                <div><dt className="text-xs text-ink-60">Stopped on the final test (v3)</dt><dd className="num mt-1 text-[1.25rem]">{r?.new ? `${r.new.held_correctly.k} of ${r.new.held_correctly.n}` : m.loading ? '…' : '–'}</dd><dd className="text-xs text-ink-60">{r?.new ? 'cases that must not be paid in full' : 'not measured yet'}</dd></div>
                <div><dt className="text-xs text-ink-60">Genuine look-alikes paid</dt><dd className="num mt-1 text-[1.25rem]">{r && r.hard_negatives ? pct(r.hard_negative_pass, 0) : m.loading ? '…' : '–'}</dd><dd className="text-xs text-ink-60">{r?.hard_negatives ? `of ${r.hard_negatives} that should pay` : ''}</dd></div>
              </dl>
              <p className="mt-4 text-[13px] leading-relaxed text-ink-60"><span className="font-medium text-ink-70">Checks:</span> {c.checks}</p>
              <div className="mt-auto pt-5">
                <button onClick={() => run(c)} disabled={!!busy} className="btn btn-ghost !py-1.5 text-[13px]"><Play size={13} strokeWidth={1.75} aria-hidden /> {busy === c.demo ? 'Starting…' : `Try “${c.demoTitle}”`}</button>
              </div>
            </article>
          )
        })}
      </div>
    </section>
  )
}

function Closing() {
  return (
    <section aria-labelledby="close-h" className="border-t border-ink/15">
      <div className="mx-auto flex max-w-[1240px] flex-wrap items-end justify-between gap-6 px-4 py-14 sm:px-6">
        <div className="max-w-2xl">
          <h2 id="close-h" className="text-[1.9rem] leading-tight">Watch one invoice go through all of it.</h2>
          <p className="mt-2 text-[15px] text-ink-70">Sixteen demo invoices, one per trap, in every file format. Each run shows the page, the checks as they tick, the stamp and the work done.</p>
        </div>
        <div className="flex flex-wrap gap-3">
          <a href="#/run" className="btn btn-primary">Run a live demo <ArrowRight size={16} strokeWidth={1.75} aria-hidden /></a>
          <a href="#/about" className="btn btn-ghost">How it thinks</a>
        </div>
      </div>
    </section>
  )
}
