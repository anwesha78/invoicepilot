import { useEffect, useRef, useState } from 'react'
import * as pdfjs from 'pdfjs-dist'
import workerUrl from 'pdfjs-dist/build/pdf.worker.min.mjs?url'

pdfjs.GlobalWorkerOptions.workerSrc = workerUrl

// Renders every page; `highlight` = {page, bbox:[x0,y0,x1,y1] normalised 0..1, label}. Scrolls the highlighted box into view.
export default function PdfView({ url, highlight }) {
  const [doc, setDoc] = useState(null)
  const [err, setErr] = useState(null)
  useEffect(() => {
    setDoc(null); setErr(null)
    if (!url) return
    const t = pdfjs.getDocument(url)
    t.promise.then(setDoc).catch((e) => setErr(String(e.message || e)))
    return () => t.destroy()
  }, [url])
  if (!url) return <div className="p-6 text-sm text-slate-400">No document yet.</div>
  if (err) return <div className="p-6 text-sm text-slate-500">Preview unavailable ({err}).</div>
  if (!doc) return <div className="p-6 text-sm text-slate-400">Loading PDF…</div>
  return (
    <div className="space-y-3">
      {Array.from({ length: doc.numPages }, (_, i) => (
        <Page key={i} doc={doc} n={i + 1} hl={highlight && highlight.page === i ? highlight : null} />
      ))}
    </div>
  )
}

function Page({ doc, n, hl }) {
  const canvas = useRef(null)
  const box = useRef(null)
  const [size, setSize] = useState(null)
  useEffect(() => {
    let task
    doc.getPage(n).then((p) => {
      const width = canvas.current?.parentElement?.clientWidth || 600
      const v0 = p.getViewport({ scale: 1 })
      const vp = p.getViewport({ scale: (width / v0.width) * (window.devicePixelRatio || 1) })
      const c = canvas.current
      if (!c) return
      c.width = vp.width; c.height = vp.height
      c.style.width = '100%'
      task = p.render({ canvasContext: c.getContext('2d'), viewport: vp })
      setSize({ w: vp.width, h: vp.height })
    })
    return () => task && task.cancel()
  }, [doc, n])
  useEffect(() => { if (hl && box.current) box.current.scrollIntoView({ behavior: 'smooth', block: 'center' }) }, [hl])
  return (
    <div className="relative rounded border border-slate-200 bg-white shadow-sm">
      <canvas ref={canvas} />
      {hl && hl.bbox && size && (
        <div ref={box} className="pointer-events-none absolute rounded-sm border-2 border-fuchsia-600 bg-fuchsia-400/20"
          style={{ left: `${hl.bbox[0] * 100 - 0.4}%`, top: `${hl.bbox[1] * 100 - 0.4}%`,
                   width: `${(hl.bbox[2] - hl.bbox[0]) * 100 + 0.8}%`, height: `${(hl.bbox[3] - hl.bbox[1]) * 100 + 0.8}%` }}>
          <span className="absolute -top-5 left-0 whitespace-nowrap rounded bg-fuchsia-600 px-1 text-[10px] text-white">{hl.label}</span>
        </div>
      )}
      <div className="absolute right-2 top-2 rounded bg-slate-800/60 px-1.5 text-[10px] text-white">p{n}</div>
    </div>
  )
}
