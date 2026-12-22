import { lazy, Suspense, useEffect, useState } from 'react'
import { ArrowRight, BarChart3 } from 'lucide-react'
import { drawSampleInvoice, FIELDS } from './sampleInvoice.js'
import { FieldCard } from './FieldCard.jsx'

const Hero3D = lazy(() => import('./Hero3D.jsx'))

const reducedMotion = () => window.matchMedia?.('(prefers-reduced-motion: reduce)').matches
function webgl() {
  try { const c = document.createElement('canvas'); return !!(c.getContext('webgl2') || c.getContext('webgl')) } catch { return false }
}

export default function Home() {
  return (
    <div>
      <Hero />
    </div>
  )
}

function Hero() {
  const [sheet, setSheet] = useState(null)
  const [want3d, setWant3d] = useState(false)
  const [ready3d, setReady3d] = useState(false)
  useEffect(() => {
    let alive = true
    drawSampleInvoice().then((s) => alive && setSheet(s))
    if (reducedMotion() || !webgl() || window.innerWidth < 1024) return () => { alive = false }
    // 3D is a progressive enhancement: load it once the page is idle so it never delays first paint
    const start = () => alive && setWant3d(true)
    const id = window.requestIdleCallback ? requestIdleCallback(start, { timeout: 2500 }) : setTimeout(start, 1200)
    return () => { alive = false; window.cancelIdleCallback ? cancelIdleCallback(id) : clearTimeout(id) }
  }, [])
  return (
    <section aria-labelledby="hero-h" className="relative mx-auto grid max-w-[1240px] items-center gap-10 px-6 pb-16 pt-10 lg:grid-cols-[1fr_1.05fr] lg:pt-16">
      <div className="relative z-10">
        <p className="eyebrow">Accounts payable · verified before payment</p>
        <h1 id="hero-h" className="mt-5 text-[2.6rem] font-[450] leading-[1.06] text-ink sm:text-[3.4rem] lg:text-[3.9rem]">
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
        <dl className="mt-12 grid max-w-[34rem] grid-cols-3 border-t border-ink pt-4 text-sm">
          {[['Target', '0 false approvals'], ['Every value', 'traced to the page'], ['Every decision', 'a named rule']].map(([k, v]) => (
            <div key={k} className="pr-3"><dt className="text-xs text-ink-60">{k}</dt><dd className="mt-1 font-serif text-[1.05rem] leading-snug">{v}</dd></div>
          ))}
        </dl>
      </div>

      <div className="relative h-[360px] max-lg:overflow-x-clip sm:h-[560px] lg:h-[620px]" aria-hidden>
        {/* static sheet: the complete picture without 3D; fades out once the 3D scene is ready */}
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

function StaticSheet({ sheet }) {
  // same sheet, gently tilted with CSS; the four fields sit on cards in the margins, linked by hairlines
  const H = 480, W = Math.round((H * 1024) / 1448)
  return (
    <div className="absolute left-1/2 top-1/2 -translate-x-1/2 -translate-y-1/2 scale-[.6] sm:scale-100" style={{ width: W, height: H, perspective: '1600px' }}>
      <div className="sheet relative h-full w-full overflow-visible" style={{ transform: 'rotateX(6deg) rotateY(-10deg) rotateZ(-1.5deg)', transformStyle: 'preserve-3d' }}>
        {sheet ? <img src={sheet.url} alt="" width={W} height={H} className="h-full w-full rounded-[8px]" /> : <div className="h-full w-full rounded-[8px] bg-paper" />}
        {sheet && FIELDS.map((f) => {
          const [x0, y0, x1, y1] = sheet.rects[f.key]
          const cy = ((y0 + y1) / 2) * 100
          return (
            <div key={f.key}>
              <div className="absolute rounded-[3px] bg-terracotta/15 ring-1 ring-terracotta/60" style={{ left: `${x0 * 100}%`, top: `${y0 * 100}%`, width: `${(x1 - x0) * 100}%`, height: `${(y1 - y0) * 100}%` }} />
              <div className="absolute" style={{ top: `${cy}%`, [f.side === 'left' ? 'right' : 'left']: 'calc(100% - 64px)', transform: 'translateY(-50%) translateZ(40px)' }}>
                <FieldCard f={f} />
              </div>
            </div>
          )
        })}
      </div>
    </div>
  )
}
