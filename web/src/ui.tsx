import type { ReactNode } from 'react'
import { team } from './teams'

export function Card({ title, children, className = '', right }: { title?: ReactNode; children: ReactNode; className?: string; right?: ReactNode }) {
  return (
    <section className={`rounded-3xl bg-card ${className}`}>
      {title != null && (
        <div className="relative px-5 pt-5 pb-3">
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
          className={`relative flex-1 px-4 pt-4 pb-3.5 text-[15px] font-semibold transition-colors ${value === t.id ? 'text-accent' : 'text-tab hover:text-accent/80'}`}
        >
          {t.label}
          {value === t.id && <span className="absolute inset-x-0 -bottom-px h-1 rounded-t bg-accent" />}
        </button>
      ))}
    </div>
  )
}

/** Segmented pill control: dark track, the active segment a white pill with dark text. */
export function Pills<T extends string>({ options, value, onChange, className = '', compact = false }: { options: { id: T; label: ReactNode }[]; value: T; onChange: (v: T) => void; className?: string; compact?: boolean }) {
  return (
    <div className={`inline-flex rounded-full bg-well p-1 ${className}`}>
      {options.map((o) => (
        <button
          key={o.id}
          onClick={() => onChange(o.id)}
          className={`whitespace-nowrap rounded-full ${compact ? 'px-3' : 'px-4'} py-1.5 text-sm font-semibold transition-colors ${value === o.id ? 'bg-white text-black' : 'text-ink hover:bg-white/5'}`}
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
  if (p >= 10) return 'bg-r-blue text-white'
  if (p >= 5) return 'bg-r-teal text-white'
  if (p >= 2) return 'bg-r-green text-white'
  if (p >= 0) return 'bg-r-yellow text-white'
  if (p >= -3) return 'bg-r-orange text-white'
  return 'bg-r-red text-white'
}

export function EdgeBadge({ edge, big = false }: { edge: number | null; big?: boolean }) {
  const text = edge == null ? '—' : `${edge >= 0 ? '+' : '−'}${Math.abs(edge * 100).toFixed(1)}`
  return (
    <span className={`inline-flex items-center justify-center rounded-md font-bold tabular-nums ${edgeColor(edge)} ${big ? 'min-w-20 px-3 py-1.5 text-3xl' : 'min-w-12 px-1.5 py-1 text-sm'}`}>
      {text}
    </span>
  )
}

/** Hit/miss squares, oldest left -> newest right, joined like a form guide. */
export function HitSquares({ hits, size = 22 }: { hits: boolean[]; size?: number }) {
  const shown = [...hits].reverse()
  return (
    <span className="inline-flex gap-[3px] rounded-md bg-well p-[3px]">
      {shown.map((h, i) => (
        <span
          key={i}
          className={`inline-flex items-center justify-center rounded-[4px] font-bold text-black/75 ${h ? 'bg-hit' : 'bg-miss'}`}
          style={{ width: size, height: size, fontSize: Math.max(9, size * 0.55) }}
        >
          {h ? 'H' : 'M'}
        </span>
      ))}
      {Array.from({ length: Math.max(0, 10 - shown.length) }).map((_, i) => (
        <span key={`e${i}`} className="rounded-[4px] bg-line/60" style={{ width: size, height: size }} />
      ))}
    </span>
  )
}

const INJ: Record<string, string> = {
  Healthy: 'text-hit',
  Probable: 'text-r-green',
  Questionable: 'text-r-yellow',
  'Day-To-Day': 'text-r-yellow',
  Doubtful: 'text-r-orange',
  Out: 'text-r-red',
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
    mute: 'bg-white/5 text-mute',
    warn: 'bg-r-yellow/15 text-r-yellow',
    bad: 'bg-r-red/15 text-r-red',
    good: 'bg-hit/15 text-hit',
    accent: 'bg-accent/20 text-accent',
  }
  return <span className={`inline-flex items-center gap-1 rounded-full px-2.5 py-0.5 text-xs font-semibold ${tones[tone]}`}>{children}</span>
}

export function Button({ children, onClick, kind = 'ghost', disabled, title }: { children: ReactNode; onClick?: () => void; kind?: 'primary' | 'ghost'; disabled?: boolean; title?: string }) {
  const k = kind === 'primary' ? 'bg-accent text-white hover:bg-accent/90' : 'bg-well text-ink hover:bg-white/10'
  return (
    <button title={title} disabled={disabled} onClick={onClick} className={`inline-flex items-center gap-2 rounded-xl px-4 py-2 text-sm font-bold transition-colors disabled:opacity-40 ${k}`}>
      {children}
    </button>
  )
}
