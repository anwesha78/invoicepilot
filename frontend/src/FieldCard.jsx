// A field that has been "lifted" off the invoice: label + value on a small paper card.
export const CARD_W = 196
export const CARD_H = 54

export function FieldCard({ f, visible = true, style, className = '', wrap = false }) {
  return (
    <div style={{ opacity: visible ? 1 : 0, transform: `translateY(${visible ? 0 : 6}px)`, transition: 'opacity .5s ease, transform .5s ease', ...style }}
      className={`rounded-md border border-ink-10 bg-paper px-3 py-2 shadow-[0_10px_24px_-12px_rgba(30,28,25,.35)] ${className || 'w-[196px]'}`}>
      <div className="flex items-center gap-1.5 text-[10px] font-semibold uppercase tracking-[.12em] text-ink-60">
        <span className="inline-block h-1.5 w-1.5 rounded-full bg-terracotta" aria-hidden />{f.label}
      </div>
      <div className={`num mt-0.5 text-[14px] text-ink ${wrap ? 'break-words leading-snug' : 'truncate'}`}>{f.value}</div>
    </div>
  )
}

// spread card centres so they keep at least `gap` apart, staying inside [lo, hi]; keeps order and stays close to targets
export function spread(targets, gap, lo, hi) {
  const ys = targets.map((t) => Math.min(hi, Math.max(lo, t)))
  for (let i = 1; i < ys.length; i++) ys[i] = Math.max(ys[i], ys[i - 1] + gap)
  if (ys.length && ys[ys.length - 1] > hi) {
    ys[ys.length - 1] = hi
    for (let i = ys.length - 2; i >= 0; i--) ys[i] = Math.min(ys[i], ys[i + 1] - gap)
  }
  return ys
}
