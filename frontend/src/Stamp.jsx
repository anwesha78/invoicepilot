import { motion, useReducedMotion } from 'framer-motion'

// Rubber stamp that lands on the invoice sheet when the decision is known. Decorative (the decision is also in text).
const LOOK = {
  APPROVED: { color: '#5B7B57', fill: 'rgba(91,123,87,.07)', border: 'solid' },
  PARTIAL: { color: '#B07F1C', fill: 'transparent', border: 'dashed' },
  HOLD: { color: '#C8962E', fill: 'rgba(200,150,46,.08)', border: 'solid' },
  REJECTED: { color: '#8C2D2D', fill: 'rgba(140,45,45,.06)', border: 'solid' },
  FROZEN: { color: '#8C2D2D', fill: 'rgba(140,45,45,.06)', border: 'double' },
  SPLIT: { color: '#4A453E', fill: 'transparent', border: 'solid' },
}
// uneven ink: a noise mask so the stamp never looks like a flat sticker
const INK_MASK = `url("data:image/svg+xml;utf8,<svg xmlns='http://www.w3.org/2000/svg' width='220' height='120'><filter id='f'><feTurbulence type='fractalNoise' baseFrequency='.85' numOctaves='2' seed='4'/><feColorMatrix values='0 0 0 0 0  0 0 0 0 0  0 0 0 0 0  0 0 0 -1.1 1.42'/></filter><rect width='100%' height='100%' filter='url(%23f)'/></svg>")`

export default function Stamp({ decision, freeze, sub }) {
  const reduce = useReducedMotion()
  if (!decision) return null
  const label = freeze ? 'FROZEN' : decision
  const L = LOOK[label] || LOOK.SPLIT
  return (
    <motion.div aria-hidden
      initial={reduce ? false : { scale: 2.4, opacity: 0, rotate: -22 }}
      animate={{ scale: 1, opacity: 0.92, rotate: -9 }}
      transition={{ type: 'spring', stiffness: 520, damping: 22, mass: 0.9, delay: 0.1 }}
      className="pointer-events-none select-none text-center"
      style={{ color: L.color, background: L.fill, border: `${L.border === 'double' ? 6 : 3}px ${L.border} ${L.color}`, borderRadius: 10, padding: '10px 22px 8px',
        WebkitMaskImage: INK_MASK, maskImage: INK_MASK, WebkitMaskSize: '220px 120px', maskSize: '220px 120px', mixBlendMode: 'multiply' }}>
      <div style={{ font: '700 34px/1 "JetBrains Mono", monospace', letterSpacing: '.16em' }}>{label}</div>
      {sub && <div style={{ font: '600 11px/1.2 "Inter Variable", sans-serif', letterSpacing: '.22em', marginTop: 6, textTransform: 'uppercase' }}>{sub}</div>}
    </motion.div>
  )
}
