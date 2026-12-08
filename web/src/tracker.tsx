import { useEffect, useState } from 'react'
import { api, type Picked, type TrackedGame, type TrackedLeg, type Tracker } from './api'
import { Chip, TeamBadge } from './ui'

const POLL_MS = 20_000  // the server's cache decides how often Polymarket is actually called

/** The legs ticked in the combo checker, followed through their games. Display only: a leg turns green or
 *  red only when its Polymarket market resolves; live stats (none wired in yet) would only move the bars. */
export function TrackerTab({ picked }: { picked: Picked[] }) {
  const [data, setData] = useState<Tracker | null>(null)
  const [err, setErr] = useState<string | null>(null)
  const legs = picked.map((x) => ({
    game_id: x.leg.game_id ?? '', market_slug: x.leg.market_slug || null, player: x.leg.player, team: x.leg.team,
    opponent: x.leg.opponent, stat: x.leg.stat, line: x.leg.line, tip_off: x.leg.tip_off,
  }))
  const key = picked.map((x) => x.key).join('|')

  useEffect(() => {
    setData(null)
    if (!legs.length) return
    let stop = false
    let timer: ReturnType<typeof setTimeout>
    const load = () => api.tracker(legs)
      .then((d) => { if (stop) return; setData(d); setErr(null); if (!d.done) timer = setTimeout(load, POLL_MS) })
      .catch((e) => { if (stop) return; setErr(String(e)); timer = setTimeout(load, POLL_MS) })
    load()
    return () => { stop = true; clearTimeout(timer) }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [key])

  if (!legs.length) return <p className="p-10 text-center text-mute">Tick legs on the board, or add a manual leg in the combo checker, to follow them here.</p>
  if (!data) return <p className={`p-10 text-center ${err ? 'text-bad' : 'text-mute'}`}>{err ?? 'Loading…'}</p>
  return (
    <div className="space-y-4 px-5 py-5">
      <div className="flex flex-wrap items-center justify-between gap-3 rounded-panel bg-raised px-4 py-3">
        <div>
          <div className="text-xs text-mute">Combo · {data.legs} leg{data.legs === 1 ? '' : 's'}</div>
          <div className="text-lg font-bold">{data.hit} of {data.legs} hit</div>
        </div>
        <Chip tone={TONE[data.status] ?? 'mute'}>{data.status}</Chip>
      </div>
      {err && <p className="text-xs text-bad">Couldn't update: {err} (showing the last result)</p>}
      {data.games.map((g) => <Game key={g.game_id} g={g} />)}
      <p className="text-xs text-mute">
        Green or red only when Polymarket settles the market (about 1–2 h after the game), never from live stats.
        No live stats source is connected yet, so bars stay empty until then. Updates every 20 s while games are on.
      </p>
    </div>
  )
}

const TONE: Record<string, 'good' | 'bad' | 'accent' | 'mute' | 'warn'> = {
  won: 'good', lost: 'bad', live: 'accent', 'not started': 'mute', 'settles at LFMP': 'mute', "can't resolve (manual leg)": 'warn',
}

function periodLabel(g: TrackedGame): string {
  if (g.live_status) return g.live_status
  return g.period === 'FT' ? 'Final' : g.period === 'NS' ? 'Not started' : g.period || '—'
}

function Game({ g }: { g: TrackedGame }) {
  return (
    <section>
      <div className="mb-2 flex items-center justify-between gap-3 text-sm">
        <span className="inline-flex items-center gap-2 font-semibold">
          <TeamBadge abbr={g.away} size={22} /> {g.away} @ {g.home} <TeamBadge abbr={g.home} size={22} />
        </span>
        <span className="inline-flex items-center gap-2 text-mute">
          {periodLabel(g)}
          {g.score && <span className="rounded-chip bg-raised px-1.5 font-semibold tabular-nums text-ink">{g.score[0]}–{g.score[1]}</span>}
        </span>
      </div>
      {g.stale && (
        <p className="mb-2 text-xs text-warn">Stale{g.stale.age_s != null ? ` · ${Math.round(g.stale.age_s / 60)} min old` : ''}: {g.stale.error}</p>
      )}
      <ul className="space-y-2">{g.legs.map((l) => <LegRow key={`${l.market_slug ?? l.player}-${l.stat}-${l.line}`} l={l} />)}</ul>
    </section>
  )
}

const FILL: Record<TrackedLeg['status'], string> = { hit: 'bg-hit', miss: 'bg-miss', pending: 'bg-mute', void: 'bg-mute', 'no market': 'bg-mute' }

function LegRow({ l }: { l: TrackedLeg }) {
  const pct = l.progress == null ? 0 : Math.round(l.progress * 100)
  const right = l.status === 'hit' ? '100%' : l.status === 'miss' ? '0%'
    : l.status === 'void' ? `void · LFMP ${l.void_price?.toFixed(2) ?? '?'}` : l.status === 'no market' ? 'no market'
    : l.progress == null ? 'pending' : `${pct}%`
  const dot = l.status === 'hit' ? 'bg-hit text-on-bright' : l.status === 'miss' ? 'bg-miss text-on-bright' : 'bg-subtle text-mute'
  return (
    <li className="flex gap-3 rounded-panel border border-line-soft bg-raised px-3 py-2.5">
      <span aria-hidden className={`mt-0.5 flex h-5 w-5 shrink-0 items-center justify-center rounded-full text-xs font-bold ${dot}`}>
        {l.status === 'hit' ? '✓' : l.status === 'miss' ? '✕' : ''}
      </span>
      <div className="min-w-0 flex-1">
        <div className="flex items-baseline justify-between gap-2 text-sm">
          <span className="truncate"><TeamBadge abbr={l.team} size={18} /> <span className="ml-1">{l.player} {l.line}+ {l.stat}</span></span>
          <span className={`shrink-0 text-xs font-semibold ${l.status === 'hit' ? 'text-good' : l.status === 'miss' ? 'text-bad' : 'text-mute'}`}>{right}</span>
        </div>
        <div className="relative mt-2.5 h-1.5 rounded-pill bg-line" role="progressbar" aria-valuemin={0} aria-valuemax={l.line}
          aria-valuenow={l.value ?? undefined} aria-label={`${l.player} ${l.stat}: ${l.value ?? 'unknown'} of ${l.line}, ${l.status}`}>
          <div className={`h-full rounded-pill ${FILL[l.status]}`} style={{ width: `${pct}%` }} />
          <span className={`absolute top-1/2 flex h-5 min-w-5 -translate-x-1/2 -translate-y-1/2 items-center justify-center rounded-pill px-1 text-[11px] font-bold tabular-nums ${l.status === 'hit' || l.status === 'miss' ? `${FILL[l.status]} text-on-bright` : 'bg-subtle text-ink-soft ring-1 ring-line'}`}
            style={{ left: `${Math.min(Math.max(pct, 4), 96)}%` }}>{l.value ?? '—'}</span>
        </div>
        <div className="mt-1 flex justify-between text-[11px] text-mute"><span>0</span><span>{l.line}</span></div>
      </div>
    </li>
  )
}
