import { useEffect, useRef, useState } from 'react'
import * as pdfjs from 'pdfjs-dist'
import workerUrl from 'pdfjs-dist/build/pdf.worker.min.mjs?url'

pdfjs.GlobalWorkerOptions.workerSrc = workerUrl

// Renders every page; `highlight` = {page (1-based, as the backend's provenance), bbox:[x0,y0,x1,y1] normalised 0..1, label}.
export default function PdfView({ url, highlight, waiting }) {
  const [doc, setDoc] = useState(null)
  const [err, setErr] = useState(null)
  useEffect(() => {
    setDoc(null); setErr(null)
    if (!url) return
    const t = pdfjs.getDocument(url)
    t.promise.then(setDoc).catch((e) => { if (e?.name !== 'AbortException') setErr(String(e.message || e)) })
    return () => t.destroy()
  }, [url])
  if (!url) return <div className="p-10 text-center text-sm text-ink-60">{waiting ? 'The document preview appears once the file has been read.' : 'No document to preview.'}</div>
  if (err) return <div role="alert" className="p-10 text-center text-sm text-ink-70">Preview unavailable: {err.includes('404') || err.includes('Missing') ? 'this file could not be rendered (corrupt, password-protected or not a PDF).' : err}</div>
  if (!doc) return <div role="status" className="p-10 text-center text-sm text-ink-60">Loading the document…</div>
  return (
    <div className="divide-y divide-ink/10">
      {Array.from({ length: doc.numPages }, (_, i) => (
        <Page key={i} doc={doc} n={i + 1} hl={highlight && highlight.page === i + 1 ? highlight : null} />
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
    let live = true
    doc.getPage(n).then((p) => {
      if (!live) return
      const width = canvas.current?.parentElement?.clientWidth || 600
      const v0 = p.getViewport({ scale: 1 })
      const vp = p.getViewport({ scale: (width / v0.width) * (window.devicePixelRatio || 1) })
      const c = canvas.current
      if (!c) return
      c.width = vp.width; c.height = vp.height
      c.style.width = '100%'
      task = p.render({ canvasContext: c.getContext('2d'), viewport: vp })
      task.promise.catch(() => {})       // cancelled renders reject; not an error
      setSize({ w: vp.width, h: vp.height })
    })
    return () => { live = false; if (task) task.cancel() }
  }, [doc, n])
  useEffect(() => { if (hl && box.current) box.current.scrollIntoView({ behavior: 'smooth', block: 'center' }) }, [hl])
  return (
    <div className="relative bg-paper">
      <canvas ref={canvas} role="img" aria-label={`Page ${n} of the invoice`} />
      {hl && hl.bbox && size && (
        <div ref={box} data-hl className="pointer-events-none absolute rounded-[3px] border-2 border-terracotta bg-terracotta/15"
          style={{ left: `${hl.bbox[0] * 100 - 0.4}%`, top: `${hl.bbox[1] * 100 - 0.4}%`,
                   width: `${(hl.bbox[2] - hl.bbox[0]) * 100 + 0.8}%`, height: `${(hl.bbox[3] - hl.bbox[1]) * 100 + 0.8}%` }}>
          <span className="num absolute -top-5 left-0 whitespace-nowrap rounded-[3px] bg-terracotta-deep px-1.5 text-[10px] text-white">{hl.label}</span>
        </div>
      )}
      <div className="num absolute bottom-2 right-3 text-[10px] text-ink-60">p. {n}</div>
    </div>
  )
}
