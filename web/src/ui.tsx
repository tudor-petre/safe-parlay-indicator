import type { ReactNode } from 'react'
import type { Leg } from './api'
import { team } from './teams'

export function Card({ title, children, className = '', right }: { title?: ReactNode; children: ReactNode; className?: string; right?: ReactNode }) {
  return (
    <section className={`rounded-card border border-line-soft bg-card shadow-card ${className}`}>
      {title != null && (
        <div className="relative px-4 pt-4 pb-3">
          <h2 className="text-center text-[17px] font-bold">{title}</h2>
          {right && <div className="absolute right-4 top-4">{right}</div>}
        </div>
      )}
      {children}
    </section>
  )
}

/** Underline tabs: muted indigo labels, the active one brighter with a thick bar under it. */
export function Tabs<T extends string>({ tabs, value, onChange }: { tabs: { id: T; label: ReactNode }[]; value: T; onChange: (t: T) => void }) {
  return (
    <div className="flex border-b border-line">
      {tabs.map((t) => (
        <button
          key={t.id}
          onClick={() => onChange(t.id)}
          className={`press relative flex-1 px-4 py-3 text-[15px] font-semibold transition-colors ${value === t.id ? 'text-accent' : 'text-tab hover:text-accent'}`}
        >
          {t.label}
          {value === t.id && <span className="absolute inset-x-0 -bottom-px h-0.5 bg-accent" />}
        </button>
      ))}
    </div>
  )
}

/** Segmented pill control: dark track, the active segment a white pill with dark text. */
export function Pills<T extends string>({ options, value, onChange, className = '', compact = false }: { options: { id: T; label: ReactNode }[]; value: T; onChange: (v: T) => void; className?: string; compact?: boolean }) {
  return (
    <div className={`inline-flex rounded-pill bg-raised p-1 ${className}`}>
      {options.map((o) => (
        <button
          key={o.id}
          onClick={() => onChange(o.id)}
          className={`press whitespace-nowrap rounded-pill ${compact ? 'px-3' : 'px-4'} py-1.5 text-sm font-semibold transition-colors ${value === o.id ? 'bg-seg-on text-seg-on-ink' : 'text-ink hover:bg-raised-hover'}`}
        >
          {o.label}
        </button>
      ))}
    </div>
  )
}

export function TeamBadge({ abbr, size = 28 }: { abbr: string; size?: number }) {
  const t = team(abbr)
  return (
    <span
      title={`${abbr} ${t.name}`}
      className="inline-flex shrink-0 items-center justify-center rounded-full font-bold ring-1 ring-white/15"
      style={{ width: size, height: size, background: t.bg, color: t.fg ?? '#fff', fontSize: size * 0.34, letterSpacing: '-0.02em' }}
    >
      {abbr}
    </span>
  )
}

/** Edge in percentage points as a square rating-style badge, coloured by size. */
export function edgeColor(edge: number | null) {
  if (edge == null) return 'bg-line text-mute'
  const p = edge * 100
  if (p >= 10) return 'bg-r-blue text-on-fill'
  if (p >= 5) return 'bg-r-teal text-on-fill'
  if (p >= 2) return 'bg-r-green text-on-fill'
  if (p >= 0) return 'bg-r-yellow text-on-bright'
  if (p >= -3) return 'bg-r-orange text-on-bright'
  return 'bg-r-red text-on-fill'
}

export function EdgeBadge({ edge, big = false }: { edge: number | null; big?: boolean }) {
  const text = edge == null ? '—' : `${edge >= 0 ? '+' : '−'}${Math.abs(edge * 100).toFixed(1)}`
  return (
    <span className={`inline-flex items-center justify-center rounded-chip font-bold tabular-nums ${edgeColor(edge)} ${big ? 'min-w-20 px-3 py-1.5 text-3xl' : 'min-w-12 px-1.5 py-1 text-sm'}`}>
      {text}
    </span>
  )
}

/** Hit/miss squares, oldest left -> newest right, joined like a form guide. */
export function HitSquares({ hits, size = 22 }: { hits: boolean[]; size?: number }) {
  const shown = [...hits].reverse()
  return (
    <span className="inline-flex gap-[3px] rounded-chip bg-raised p-[3px]">
      {shown.map((h, i) => (
        <span
          key={i}
          className={`inline-flex items-center justify-center rounded-chip font-bold text-on-bright ${h ? 'bg-hit' : 'bg-miss'}`}
          style={{ width: size, height: size, fontSize: Math.max(9, size * 0.55) }}
        >
          {h ? 'H' : 'M'}
        </span>
      ))}
      {Array.from({ length: Math.max(0, 10 - shown.length) }).map((_, i) => (
        <span key={`e${i}`} className="rounded-chip bg-line-soft" style={{ width: size, height: size }} />
      ))}
    </span>
  )
}

const INJ: Record<string, string> = {
  Healthy: 'text-good',
  Probable: 'text-ok',
  Questionable: 'text-warn',
  'Day-To-Day': 'text-warn',
  Doubtful: 'text-caution',
  Out: 'text-bad',
}

export function Injury({ status, note }: { status: string; note?: string }) {
  return (
    <span title={note || status} className={`text-sm font-semibold ${INJ[status] ?? 'text-ink'}`}>
      {status}
    </span>
  )
}

export function Chip({ children, tone = 'mute' }: { children: ReactNode; tone?: 'mute' | 'warn' | 'bad' | 'good' | 'accent' }) {
  const tones = {
    mute: 'bg-subtle text-mute',
    warn: 'bg-warn-bg text-warn',
    bad: 'bg-bad-bg text-bad',
    good: 'bg-good-bg text-good',
    accent: 'bg-accent-bg text-accent',
  }
  return <span className={`inline-flex items-center gap-1 rounded-tag px-2.5 py-0.5 text-xs font-semibold ${tones[tone]}`}>{children}</span>
}

/** primary: pushable 3D button (face on a darker edge) for main actions; ghost: flat secondary button.
 *  busy: shows the button held down (pressed) while its action runs. */
export function Button({ children, onClick, kind = 'ghost', disabled, busy = false, title }: { children: ReactNode; onClick?: () => void; kind?: 'primary' | 'ghost'; disabled?: boolean; busy?: boolean; title?: string }) {
  if (kind === 'primary')
    return (
      <button title={title} disabled={disabled || busy} aria-busy={busy} onClick={onClick} className="btn-push">
        <span className="btn-push-edge" aria-hidden />
        <span className="btn-push-face">{children}</span>
      </button>
    )
  return (
    <button title={title} disabled={disabled || busy} aria-busy={busy} onClick={onClick}
      className="press inline-flex items-center gap-2 rounded-control bg-raised px-4 py-2 text-sm font-bold text-ink hover:bg-raised-hover">
      {children}
    </button>
  )
}

/** One-line pricing progress with a small spinner: "Pricing 6 / 10 legs" (or "Pricing legs…" before the first count). */
export function PricingProgress({ pricing, label }: { pricing?: { done: number; total: number } | null; label?: string }) {
  return (
    <span role="status" className="inline-flex items-center gap-2 text-sm text-mute">
      <span className="spinner" aria-hidden />
      {label ?? (pricing?.total ? `Pricing ${pricing.done} / ${pricing.total} legs` : 'Pricing legs…')}
    </span>
  )
}

/** Streak cell; safer legs (streak >= config.SAFER_STREAK, flag computed in spi) get a cyan chip. Display only. */
export function Streak({ l }: { l: Leg }) {
  return l.safer
    ? <span title="Safer: long hit streak at this exact line (config.SAFER_STREAK). Display only, the ranking is unchanged." className="rounded-chip bg-safer-bg px-1.5 py-0.5 font-bold text-safer">H{l.streak_label}</span>
    : <b className="text-ink">H{l.streak_label}</b>
}
