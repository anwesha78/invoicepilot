// A field that has been "lifted" off the invoice: label + value on a small paper card.
export function FieldCard({ f, visible = true, style }) {
  return (
    <div style={{ opacity: visible ? 1 : 0, transform: `translateY(${visible ? 0 : 6}px)`, transition: 'opacity .5s ease, transform .5s ease', ...style }}
      className="w-[196px] rounded-md border border-ink-10 bg-paper px-3 py-2 shadow-[0_10px_24px_-12px_rgba(30,28,25,.35)]">
      <div className="flex items-center gap-1.5 text-[10px] font-semibold uppercase tracking-[.12em] text-ink-60">
        <span className="inline-block h-1.5 w-1.5 rounded-full bg-terracotta" aria-hidden />{f.label}
      </div>
      <div className="num mt-0.5 truncate text-[14px] text-ink">{f.value}</div>
    </div>
  )
}
