import { motion, useReducedMotion } from 'framer-motion'

// Rubber stamp that lands on the invoice sheet when the decision is known. Decorative (the decision is also in text),
// but the subtitle must stay readable: it is printed in a deeper tone of the stamp colour and is not ink-masked.
const LOOK = {
  APPROVED: { color: '#5B7B57', text: '#4A6847', sub: '#3F5A3C', fill: 'rgba(91,123,87,.07)', border: 'solid' },
  PARTIAL: { color: '#C8962E', text: '#9A7019', sub: '#7A5810', fill: 'rgba(255,255,255,.55)', border: 'dashed' },
  HOLD: { color: '#C8962E', text: '#9A7019', sub: '#7A5810', fill: 'rgba(200,150,46,.08)', border: 'solid' },
  REJECTED: { color: '#8C2D2D', text: '#8C2D2D', sub: '#7A2424', fill: 'rgba(140,45,45,.06)', border: 'solid' },
  FROZEN: { color: '#8C2D2D', text: '#8C2D2D', sub: '#7A2424', fill: 'rgba(140,45,45,.06)', border: 'double' },
  SPLIT: { color: '#4A453E', text: '#4A453E', sub: '#4A453E', fill: 'transparent', border: 'solid' },
}
// uneven ink: a noise mask so the stamp never looks like a flat sticker
const INK_MASK = `url("data:image/svg+xml;utf8,<svg xmlns='http://www.w3.org/2000/svg' width='220' height='120'><filter id='f'><feTurbulence type='fractalNoise' baseFrequency='.85' numOctaves='2' seed='4'/><feColorMatrix values='0 0 0 0 0  0 0 0 0 0  0 0 0 0 0  0 0 0 -1.1 1.42'/></filter><rect width='100%' height='100%' filter='url(%23f)'/></svg>")`
const mask = { WebkitMaskImage: INK_MASK, maskImage: INK_MASK, WebkitMaskSize: '220px 120px', maskSize: '220px 120px' }

export const STAMP_SIZE = { w: 250, h: 96 }       // px at scale 1 (rotation included), used by the placement search

export default function Stamp({ decision, freeze, sub }) {
  const reduce = useReducedMotion()
  if (!decision) return null
  const label = freeze ? 'FROZEN' : decision
  const L = LOOK[label] || LOOK.SPLIT
  return (
    <motion.div aria-hidden data-stamp
      initial={reduce ? false : { scale: 2.4, opacity: 0, rotate: -18 }}
      animate={{ scale: 1, opacity: 1, rotate: -6 }}
      transition={{ type: 'spring', stiffness: 520, damping: 22, mass: 0.9, delay: 0.1 }}
      className="pointer-events-none relative select-none text-center"
      style={{ padding: '12px 22px 10px', mixBlendMode: 'multiply', minWidth: 196 }}>
      <div className="absolute inset-0" style={{ ...mask, background: L.fill, border: `${L.border === 'double' ? 6 : 3}px ${L.border} ${L.color}`, borderRadius: 10 }} />
      <div style={{ ...mask, color: L.text, font: '700 34px/1 "JetBrains Mono", monospace', letterSpacing: '.14em', position: 'relative' }}>{label}</div>
      {sub && <div style={{ color: L.sub, font: '650 13px/1.2 "Inter Variable", sans-serif', letterSpacing: '.02em', marginTop: 7, position: 'relative', whiteSpace: 'nowrap' }}>{sub}</div>}
    </motion.div>
  )
}
