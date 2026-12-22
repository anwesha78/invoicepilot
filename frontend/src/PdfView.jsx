import { useEffect, useRef, useState } from 'react'
import * as pdfjs from 'pdfjs-dist'
import workerUrl from 'pdfjs-dist/build/pdf.worker.min.mjs?url'
import { STAMP_SIZE } from './Stamp.jsx'

pdfjs.GlobalWorkerOptions.workerSrc = workerUrl

// Renders every page; `highlight` = {page (1-based, as the backend's provenance), bbox:[x0,y0,x1,y1] normalised 0..1, label}.
// `stamp` (a node) is placed on page 1 in the emptiest spot of the lower page: found from the rendered pixels, never over
// an extracted field (`avoid`: normalised boxes on page 1) and inside the part of the page that is visible without scrolling.
export default function PdfView({ url, highlight, waiting, stamp, avoid }) {
  const [doc, setDoc] = useState(null)
  const [err, setErr] = useState(null)
  useEffect(() => {
    setDoc(null); setErr(null)
    if (!url) return
    const t = pdfjs.getDocument(url)
    t.promise.then(setDoc).catch((e) => { if (e?.name !== 'AbortException') setErr(String(e.message || e)) })
    return () => t.destroy()
  }, [url])
  const fallback = (body) => <div className="relative p-10 text-center text-sm text-ink-60">{body}{stamp && <div className="mt-6 flex justify-center">{stamp}</div>}</div>
  if (!url) return fallback(waiting ? 'The document preview appears once the file has been read.' : 'No document to preview.')
  if (err) return fallback(<span role="alert" className="text-ink-70">Preview unavailable: {err.includes('404') || err.includes('Missing') ? 'this file could not be rendered (corrupt, password-protected or not a PDF).' : err}</span>)
  if (!doc) return <div role="status" className="p-10 text-center text-sm text-ink-60">Loading the document…</div>
  return (
    <div className="divide-y divide-ink/10">
      {Array.from({ length: doc.numPages }, (_, i) => (
        <Page key={i} doc={doc} n={i + 1} hl={highlight && highlight.page === i + 1 ? highlight : null} stamp={i === 0 ? stamp : null} avoid={i === 0 ? avoid : null} />
      ))}
    </div>
  )
}

// ink density of the rendered page on a coarse grid -> the stamp-sized box with the least ink, lower half preferred
function findSpot(canvas, avoid, sw, sh, maxY) {
  const G = 64, gw = G, gh = Math.round((G * canvas.height) / canvas.width)
  const small = document.createElement('canvas'); small.width = gw; small.height = gh
  const g = small.getContext('2d', { willReadFrequently: true })
  g.drawImage(canvas, 0, 0, gw, gh)
  let px
  try { px = g.getImageData(0, 0, gw, gh).data } catch { return null }
  const ink = new Float32Array((gw + 1) * (gh + 1))          // integral image
  for (let y = 0; y < gh; y++) for (let x = 0; x < gw; x++) {
    const i = (y * gw + x) * 4
    const lum = 0.299 * px[i] + 0.587 * px[i + 1] + 0.114 * px[i + 2]
    const v = lum < 235 ? (235 - lum) / 235 : 0
    ink[(y + 1) * (gw + 1) + x + 1] = v + ink[y * (gw + 1) + x + 1] + ink[(y + 1) * (gw + 1) + x] - ink[y * (gw + 1) + x]
  }
  const sum = (x0, y0, x1, y1) => {
    const a = (yy, xx) => ink[Math.max(0, Math.min(gh, yy)) * (gw + 1) + Math.max(0, Math.min(gw, xx))]
    return a(y1, x1) - a(y0, x1) - a(y1, x0) + a(y0, x0)
  }
  const m = 0.015
  const hits = (x, y) => (avoid || []).some(([a, b, c, d]) => x - m < c && x + sw + m > a && y - m < d && y + sh + m > b)
  let best = null
  const yTop = 0.42, yBot = Math.max(yTop, Math.min(0.96, maxY) - sh)
  for (let y = yTop; y <= yBot + 1e-6; y += 0.015) for (let x = 0.04; x <= 0.96 - sw + 1e-6; x += 0.02) {
    if (hits(x, y)) continue
    const s = sum(Math.floor(x * gw), Math.floor(y * gh), Math.ceil((x + sw) * gw), Math.ceil((y + sh) * gh)) / Math.max(1, sw * gw * sh * gh)
    const score = s - y * 0.004 - x * 0.002                  // ties: lower and further right
    if (!best || score < best.score) best = { x, y, score }
  }
  return best
}

function Page({ doc, n, hl, stamp, avoid }) {
  const canvas = useRef(null)
  const box = useRef(null)
  const [size, setSize] = useState(null)
  const [rendered, setRendered] = useState(0)
  const [spot, setSpot] = useState(null)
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
      task.promise.then(() => live && setRendered((r) => r + 1)).catch(() => {})       // cancelled renders reject; not an error
      setSize({ w: vp.width, h: vp.height })
    })
    return () => { live = false; if (task) task.cancel() }
  }, [doc, n])
  const avoidKey = JSON.stringify(avoid || [])
  useEffect(() => {
    if (!stamp || !rendered || !canvas.current) return
    const c = canvas.current
    const cw = c.clientWidth, ch = c.clientHeight
    if (!cw || !ch) return
    const scale = Math.max(0.55, Math.min(1, cw / 600))
    const sc = c.closest('[data-scroll]')
    const maxY = sc ? Math.min(1, sc.clientHeight / ch) : 1
    const s = findSpot(c, avoid, (STAMP_SIZE.w * scale) / cw, (STAMP_SIZE.h * scale) / ch, maxY)
    setSpot(s ? { ...s, scale } : { x: 0.5 - (STAMP_SIZE.w * scale) / cw / 2, y: Math.min(0.8, maxY - 0.12), scale })
  }, [stamp ? 1 : 0, rendered, avoidKey]) // eslint-disable-line
  useEffect(() => { if (hl && box.current) box.current.scrollIntoView({ behavior: 'smooth', block: 'center' }) }, [hl])
  return (
    <div className="relative bg-paper">
      <canvas ref={canvas} role="img" aria-label={`Page ${n} of the invoice`} />
      {hl && hl.bbox && size && (
        <div ref={box} data-hl className="pointer-events-none absolute rounded-[3px] border-2 border-terracotta bg-terracotta/15"
          style={{ left: `${hl.bbox[0] * 100 - 0.4}%`, top: `${hl.bbox[1] * 100 - 0.4}%`,
                   width: `${(hl.bbox[2] - hl.bbox[0]) * 100 + 0.8}%`, height: `${(hl.bbox[3] - hl.bbox[1]) * 100 + 0.8}%` }}>
          <span className="absolute -top-5 left-0 whitespace-nowrap rounded-[3px] bg-terracotta-deep px-1.5 py-px text-[10.5px] font-medium text-white">{hl.label}</span>
        </div>
      )}
      {stamp && spot && (
        <div className="pointer-events-none absolute z-10 flex items-center justify-center" style={{ left: `${spot.x * 100}%`, top: `${spot.y * 100}%`,
          width: STAMP_SIZE.w, height: STAMP_SIZE.h, transform: `scale(${spot.scale})`, transformOrigin: 'top left' }}>{stamp}</div>
      )}
      <div className="num absolute bottom-2 right-3 text-[10px] text-ink-60">p. {n}</div>
    </div>
  )
}
