import { useEffect, useRef, useState } from 'react'
import { useReducedMotion } from 'framer-motion'
import { FileUp, Play } from 'lucide-react'
import { Async, Badge, Empty, ErrorBox, go, post, useAction, useApi } from './api.jsx'
import RunView from './RunView.jsx'

export const DEMO_GROUPS = [
  ['Happy path', 'Clean invoices that should pay straight through.', (c) => c.scenario.startsWith('happy') || c.scenario.includes('recurring')],
  ['D1 · Duplicates', 'The same bill, sent again in another form.', (c) => c.scenario.startsWith('d1') && !c.scenario.includes('recurring')],
  ['D2 · Bank fraud', 'Money redirected to an account that is not on file.', (c) => c.scenario.startsWith('d2')],
  ['D3 · Over-billing', 'More billed than was ordered or received.', (c) => c.scenario.startsWith('d3')],
  ['D4 · Messy data', 'Hard-to-read files and missing values.', (c) => c.scenario.startsWith('d4')],
]
const ACCEPT = ['.pdf', '.png', '.jpg', '.jpeg', '.heic', '.heif', '.webp', '.tif', '.tiff']

export default function RunPage({ runId, onDone }) {
  const cases = useApi('/api/demo/cases')
  const [file, setFile] = useState(null)
  const [sender, setSender] = useState('')
  const [fileErr, setFileErr] = useState(null)
  const up = useAction()
  const cfg = useApi('/api/config')
  const status = useApi('/api/status')
  const lim = cfg.data?.public_mode ? cfg.data.upload_limits : null
  const maxMb = cfg.data?.upload_limits?.max_mb || 25
  const demo = useAction()
  const [pending, setPending] = useState(null)
  const runRef = useRef(null)
  const wantScroll = useRef(false)
  const reduce = useReducedMotion()

  // after a demo or upload starts, bring the run into view (instantly if the user prefers reduced motion)
  useEffect(() => {
    if (!runId || !(wantScroll.current || window.__scrollToRun)) return
    wantScroll.current = false; window.__scrollToRun = false
    requestAnimationFrame(() => runRef.current?.scrollIntoView({ behavior: reduce ? 'auto' : 'smooth', block: 'start' }))
  }, [runId, reduce])

  function pick(f) {
    setFileErr(null); setFile(null)
    if (!f) return
    if (!ACCEPT.some((x) => f.name.toLowerCase().endsWith(x))) return setFileErr('Choose a PDF or an image (PNG, JPG, HEIC, WebP or TIFF).')
    if (f.size > maxMb * 1024 * 1024) return setFileErr(`File is larger than ${maxMb} MB.${lim ? ' The demo invoices on the left still run.' : ''}`)
    setFile(f)
  }
  async function upload() {
    const r = await up.run(() => post('/api/process', { file, sender_email: sender.trim() }))
    if (r?.run_id) { wantScroll.current = true; go('run', r.run_id) }
  }
  async function runDemo(c) {
    setPending(c.case_id)
    const r = await demo.run(() => post(`/api/demo/run/${c.case_id}`))
    setPending(null)
    if (r?.run_id) { wantScroll.current = true; go('run', r.run_id) }
  }
  const list = cases.data || []
  const grouped = DEMO_GROUPS.map(([g, d, f]) => [g, d, list.filter(f)])
  const other = list.filter((c) => !DEMO_GROUPS.some(([, , f]) => f(c)))
  if (other.length) grouped.push(['Other', '', other])
  return (
    <div className="space-y-10">
      <header className="grid gap-8 lg:grid-cols-[minmax(0,1fr)_340px]">
        <section aria-labelledby="demo-h">
          <p className="eyebrow">Live run</p>
          <h1 id="demo-h" className="mt-2 text-[1.9rem] leading-tight sm:text-[2.1rem]">Pick an invoice and watch it get decided.</h1>
          <p className="mt-2 max-w-2xl text-sm text-ink-60">Sixteen demo invoices, each built to trip one defence, in every file format the reader handles. They are separate from the evaluation set.</p>
          {demo.error && <div className="mt-3"><ErrorBox error={demo.error} title="Could not start the demo" /></div>}
          <div className="mt-5">
            <Async q={cases} label="Loading demo cases…">{() => list.length === 0
              ? <Empty title="No demo invoices found" hint="This server has no demo files. Run the generator (make data) to create them." />
              : <div className="border-t border-ink">
                {grouped.filter(([, , cs]) => cs.length).map(([g, d, cs]) => (
                  <div key={g} className="grid gap-3 border-b border-ink/10 py-3.5 md:grid-cols-[170px_1fr]">
                    <div><h2 className="font-sans text-[13px] font-semibold text-ink">{g}</h2><p className="mt-0.5 text-xs text-ink-60">{d}</p></div>
                    <ul className="grid gap-2 sm:grid-cols-2 xl:grid-cols-3">
                      {cs.map((c) => (
                        <li key={c.case_id}>
                          <button disabled={!!pending} onClick={() => runDemo(c)} aria-label={`Run demo: ${c.title}, ${c.format_label}. Expected ${c.expected}.`}
                            className={`group flex h-full w-full items-start gap-2.5 rounded-[7px] border bg-paper px-3 py-2.5 text-left transition hover:-translate-y-px hover:border-ink hover:shadow-[0_6px_14px_-10px_rgba(30,28,25,.5)] disabled:opacity-50 motion-reduce:hover:translate-y-0 ${c.case_id === pending ? 'border-ink' : 'border-ink-10'}`}>
                            <Play size={13} strokeWidth={1.75} className="mt-[3px] shrink-0 text-terracotta-deep" aria-hidden />
                            <span className="min-w-0 flex-1">
                              <span className="block text-[13.5px] font-medium leading-snug text-ink">{pending === c.case_id ? 'Starting…' : c.title}</span>
                              <span className="mt-1 flex flex-wrap items-center gap-x-2 gap-y-1 text-[11.5px] text-ink-60">
                                <span>{c.format_label}</span><span aria-hidden>·</span><span>expect</span><Badge d={c.expected} small />
                              </span>
                            </span>
                          </button>
                        </li>
                      ))}
                    </ul>
                  </div>
                ))}
              </div>}
            </Async>
          </div>
        </section>
        <section aria-labelledby="up-h" className="card self-start p-5">
          <h2 id="up-h" className="flex items-center gap-2 text-lg"><FileUp size={18} strokeWidth={1.5} aria-hidden /> Your own invoice</h2>
          <label className="mt-3 block text-[13px] text-ink-70">PDF, scan or phone photo (PNG, JPG, HEIC), up to {maxMb} MB
            <input type="file" accept={ACCEPT.join(',')} onChange={(e) => pick(e.target.files[0])} className="mt-1.5 block w-full text-[13px] file:mr-3 file:rounded-[6px] file:border file:border-ink file:bg-transparent file:px-3 file:py-1.5 file:text-[13px] file:text-ink hover:file:bg-ink hover:file:text-ivory" />
          </label>
          {fileErr && <div role="alert" className="mt-1 text-[13px] text-oxblood">{fileErr}</div>}
          <label className="mt-3 block text-[13px] text-ink-70">Sender email <span className="text-ink-60">(optional; for the look-alike domain check)</span>
            <input type="email" value={sender} onChange={(e) => setSender(e.target.value)} placeholder="accounts@vendor.com" className="mt-1.5 w-full rounded-[6px] border border-ink-20 bg-paper px-2.5 py-1.5 text-[13px] placeholder:text-ink-60" />
          </label>
          <button onClick={upload} disabled={!file || up.busy} className="btn btn-primary mt-4 w-full justify-center">{up.busy ? 'Uploading…' : 'Read and decide'}</button>
          {up.error && <div className="mt-3"><ErrorBox error={up.error} title={/limit/i.test(up.error.message || '') ? 'Upload limit reached' : 'Upload failed'} /></div>}
          {lim && <p className="mt-3 text-xs text-ink-60">Public demo: up to {lim.per_ip_per_hour} live uploads per visitor per hour and {lim.per_day} per day in all, because they use free-tier model quota. The demo invoices replay recorded answers and are not limited.</p>}
          {status.data && (!status.data.text_pdfs || !status.data.scans) && (
            <p role="status" className="mt-3 border-l-2 border-amber-600 bg-amber-50 px-3 py-2 text-xs text-ink">
              <strong>Model availability:</strong> {status.data.message} The demo invoices still replay recorded answers.
            </p>)}
          {cfg.data?.reader_mode === 'cloud' && <p className="mt-3 text-xs text-ink-60">Hosted demo: scans and photos are read by two vision models (Gemini and Groq qwen) instead of OCR plus vision; the evaluated numbers come from the OCR plus vision configuration. If either reader is unavailable, the invoice is held, never approved.</p>}
          <p className="mt-3 text-xs text-ink-60">Uploads are read by live models (free tier), so a run takes from about 10 s for a text PDF to a minute or more for a scan.</p>
        </section>
      </header>
      <div ref={runRef} id="run" className="scroll-mt-4">
        {runId ? <RunView key={runId} runId={runId} onDone={onDone} />
          : <Empty title="No invoice selected yet" hint="Press a demo invoice or upload your own. The run streams here stage by stage, then shows the decision, the rule behind it and the work done." />}
      </div>
    </div>
  )
}
