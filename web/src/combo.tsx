import { useEffect, useState } from 'react'
import { api, type Check, type ManualRef, type Picked, type Stat } from './api'
import { etDay, pct, price, signed } from './format'
import { Button, Card, Injury, TeamBadge } from './ui'

/** Pre-bet checker for exactly the legs the user ticked (plus manual legs); the Tracker tab follows the same legs live.
 *  Never suggests or picks legs; every number comes from /api/check. */
export function ComboPanel({ picked, onRemove, onAdd, onClear, date, stats }: {
  picked: Picked[]; onRemove: (key: string) => void; onAdd: (x: Picked) => void; onClear: () => void
  date: string; stats: Stat[]
}) {
  const [mult, setMult] = useState('')
  const [check, setCheck] = useState<Check | null>(null)
  const [checkErr, setCheckErr] = useState<string | null>(null)
  const [adding, setAdding] = useState(false)
  const m = Number(mult) > 1 ? Number(mult) : null

  useEffect(() => {
    if (picked.length < 2) { setCheck(null); return }
    const t = setTimeout(() => {
      api.check(picked.map((x) => x.leg), m).then((c) => { setCheck(c); setCheckErr(null) }).catch((e) => setCheckErr(String(e)))
    }, 300)  // debounce: typing the multiplier fires one check once input is idle for 300 ms
    return () => clearTimeout(t)
  }, [picked, m])

  return (
    <Card title="Combo checker" right={picked.length > 0 ? <button onClick={onClear} className="press text-xs font-semibold text-tab hover:text-accent">Clear</button> : undefined}>
      <div className="px-5 pb-5">
        {picked.length === 0 ? (
          <p className="text-center text-sm text-mute">Tick legs on the board, or add a leg you placed that isn't on it. Only the legs you pick are checked.</p>
        ) : (
          <ul className="divide-y divide-line-soft rounded-panel border border-line">
            {picked.map((x) => (
              <li key={x.key} className="flex items-center gap-2.5 px-3 py-2 text-sm">
                <TeamBadge abbr={x.leg.team} size={24} />
                <div className="min-w-0 flex-1 leading-tight">
                  <div className="truncate"><b>{x.leg.stat} {x.leg.line}+</b> <span className="text-ink-soft">{x.leg.player}</span></div>
                  <div className="truncate text-xs text-mute">
                    vs {x.leg.opponent} · {etDay(x.leg.tip_off)} · <Injury status={x.leg.injury} />
                    {x.ref.manual ? ' · manual' : ''}{x.leg.flag_text && !x.ref.manual ? ` · ${x.leg.flag_text}` : ''}
                  </div>
                </div>
                <div className="text-right text-xs leading-tight">
                  <div className="font-bold">{x.leg.p_adj == null ? 'p —' : `p ${pct(x.leg.p_adj)}`}</div>
                  <div className="text-mute">{x.leg.ask == null ? 'no price' : `ask ${price(x.leg.ask)}`}</div>
                </div>
                <button onClick={() => onRemove(x.key)} aria-label={`Remove ${x.leg.player} ${x.leg.stat} ${x.leg.line}+`}
                  className="press flex h-7 w-7 items-center justify-center rounded-control text-mute hover:bg-raised-hover hover:text-ink">×</button>
              </li>
            ))}
          </ul>
        )}

        <div className="mt-3">
          {adding
            ? <ManualLegForm date={date} stats={stats} onCancel={() => setAdding(false)} onResolved={(x) => { onAdd(x); setAdding(false) }} />
            : <button onClick={() => setAdding(true)} className="press text-sm font-semibold text-tab hover:text-accent">+ Add a manual leg</button>}
        </div>

        {picked.length > 0 && (
          <div className="mt-4 border-t border-line pt-4">
            <label className="flex items-center justify-between gap-3 text-sm">
              <span className="text-mute">Quoted multiplier</span>
              <input inputMode="decimal" value={mult} onChange={(e) => setMult(e.target.value)} placeholder="e.g. 2.35"
                className="w-24 rounded-control bg-raised px-2 py-1.5 text-right" />
            </label>
            {picked.length < 2 ? <p className="mt-3 text-xs text-mute">Pick at least 2 legs.</p> : checkErr ? <p className="mt-3 text-xs text-bad">{checkErr}</p> : check && (
              <>
                <div className="mt-3 grid grid-cols-3 gap-2">
                  <Stat label="P(all hit)" value={pct(check.p_all)} />
                  <Stat label="Fair mult." value={check.fair_multiplier == null ? '—' : `${check.fair_multiplier.toFixed(2)}x`} />
                  <Stat label="EV per $1" value={check.ev_per_dollar == null ? '—' : signed(check.ev_per_dollar, 3)}
                    tone={check.ev_per_dollar == null ? undefined : check.ev_per_dollar >= 0 ? 'good' : 'bad'} />
                </div>
                <p className="mt-2 text-xs text-mute">P = product of p (adj), legs treated as independent; EV = P × multiplier − 1.</p>
                {check.missing_p > 0 && <p className="mt-1 text-xs text-warn">{check.missing_p} leg{check.missing_p > 1 ? 's have' : ' has'} no p (manual leg after tip-off), so these numbers can't be computed.</p>}
                {check.same_game.length > 0 && (
                  <p className="mt-1 text-xs text-warn">Same game: {check.same_game.map((g) => g.split(':')[1].replace('-', ' / ')).join(', ')}. Those legs are correlated, so the fair multiplier is approximate.</p>
                )}
                <Venues c={check} n={picked.length} />
                <CopyPrompt picked={picked} />
              </>
            )}
          </div>
        )}
      </div>
    </Card>
  )
}

/** Implied combo price per $1 payout on each venue (product of each leg's one-contract all-in price) and Kalshi combo support. Display only. */
function Venues({ c, n }: { c: Check; n: number }) {
  const show = (v: Check['venues']['kalshi'], venue: string) => v.price != null
    ? `${price(v.price, 3)} (${v.multiplier?.toFixed(2)}x)`
    : v.missing === n ? '?' : `${v.missing} leg${v.missing > 1 ? 's' : ''} not on ${venue}`
  return (
    <div className="mt-3 rounded-panel bg-raised px-3 py-2 text-xs">
      <div className="mb-1 font-semibold text-ink-soft">Implied combo price per $1 payout <span className="font-normal text-mute">(product of each leg's ask + fee)</span></div>
      <div className="grid grid-cols-2 gap-x-3 tabular-nums">
        <span className="text-mute">Polymarket</span><span className="text-right">{show(c.venues.polymarket, 'Polymarket')}</span>
        <span className="text-mute">Kalshi</span><span className="text-right">{show(c.venues.kalshi, 'Kalshi')}</span>
        <span className="text-mute">Kalshi combo</span>
        <span className={`text-right ${c.kalshi_combo === 'supported' ? 'text-good' : c.kalshi_combo === 'not offered' ? 'text-warn' : 'text-mute'}`}>{c.kalshi_combo}</span>
      </div>
      <p className="mt-1 text-mute">Not a quote: each venue prices combos itself (Polymarket's multiplier, Kalshi's RFQ).</p>
    </div>
  )
}

/** Copies a prompt for a browser agent (Claude in Chrome) to put exactly these legs on one venue's combo slip and
 *  stop before any stake. Kalshi only when every leg matched a Kalshi market. The text is built server-side. */
function CopyPrompt({ picked }: { picked: Picked[] }) {
  const kalshiOk = picked.every((x) => (x.leg as { kalshi_status?: string }).kalshi_status === 'matched')
  const [venue, setVenue] = useState<'polymarket' | 'kalshi'>('polymarket')
  const [toast, setToast] = useState<string | null>(null)
  const v = venue === 'kalshi' && !kalshiOk ? 'polymarket' : venue
  const copy = () => api.browserPrompt(picked.map((x) => x.leg), v)
    .then((r) => navigator.clipboard.writeText(r.prompt)).then(() => setToast('Copied'))
    .catch((e) => setToast(String(e).replace(/^Error: /, '')))
    .finally(() => setTimeout(() => setToast(null), 2500))
  return (
    <div className="mt-3 flex flex-wrap items-center gap-2 text-xs">
      <select aria-label="Venue for the browser prompt" value={v} onChange={(e) => setVenue(e.target.value as 'polymarket' | 'kalshi')}
        className="rounded-control bg-raised px-2 py-1.5">
        <option value="polymarket">Polymarket</option>
        <option value="kalshi" disabled={!kalshiOk}>Kalshi{kalshiOk ? '' : ' (not every leg matched)'}</option>
      </select>
      <Button onClick={copy}>Copy browser prompt</Button>
      {toast && <span role="status" className={`fixed bottom-6 left-1/2 z-50 -translate-x-1/2 rounded-panel px-4 py-2 text-sm font-semibold shadow-card ${toast === 'Copied' ? 'bg-good-bg text-good' : 'bg-bad-bg text-bad'}`}>{toast}</span>}
    </div>
  )
}

function Stat({ label, value, tone }: { label: string; value: string; tone?: 'good' | 'bad' }) {
  return (
    <div className="rounded-panel bg-raised px-2 py-1.5 text-center">
      <div className="text-xs text-mute">{label}</div>
      <div className={`font-bold ${tone === 'good' ? 'text-good' : tone === 'bad' ? 'text-bad' : ''}`}>{value}</div>
    </div>
  )
}

/** Player, stat, line, date -> resolved in Statz by the server (player, his game, p if not started). */
export function ManualLegForm({ date, stats, onResolved, onCancel, submitLabel = 'Add leg' }: {
  date: string; stats: Stat[]; onResolved: (x: Picked) => void; onCancel: () => void; submitLabel?: string
}) {
  const [m, setM] = useState<ManualRef>({ player: '', stat: stats[0], line: 10, date })
  const [busy, setBusy] = useState(false)
  const [err, setErr] = useState<string | null>(null)
  const ambiguous = err?.includes('pick one')
  const submit = () => {
    if (!m.player.trim() || !(m.line >= 1)) { setErr('Enter a player and a line (N or more, at least 1).'); return }
    setBusy(true)
    const ref = { ...m, player: m.player.trim(), statz_slug: m.statz_slug?.trim() || null }
    api.manualLeg(ref)
      .then((leg) => onResolved({ key: `manual:${ref.player}:${ref.stat}:${ref.line}:${ref.date}`, ref: { manual: ref }, leg }))
      .catch((e) => setErr(String(e).replace(/^Error: /, '')))
      .finally(() => setBusy(false))
  }
  const field = 'rounded-control bg-raised px-2 py-1.5 text-sm'
  return (
    <form className="reveal grid gap-2 rounded-panel border border-line p-3" onSubmit={(e) => { e.preventDefault(); submit() }}>
      <input aria-label="Player" placeholder="Player name" value={m.player} onChange={(e) => setM({ ...m, player: e.target.value })} className={field} autoFocus />
      <div className="grid grid-cols-[1fr_72px_1fr] gap-2">
        <select aria-label="Stat" value={m.stat} onChange={(e) => setM({ ...m, stat: e.target.value as Stat })} className={field}>
          {stats.map((s) => <option key={s}>{s}</option>)}
        </select>
        <input aria-label="Line (N or more)" type="number" min={1} value={m.line} onChange={(e) => setM({ ...m, line: Number(e.target.value) })} className={`${field} text-right`} />
        <input aria-label="Game date" type="date" value={m.date} onChange={(e) => setM({ ...m, date: e.target.value })} className={`${field} [color-scheme:dark]`} />
      </div>
      {ambiguous && <input aria-label="Statz player id" placeholder="Statz id from the list below" value={m.statz_slug ?? ''} onChange={(e) => setM({ ...m, statz_slug: e.target.value })} className={field} />}
      {err && <p className="text-xs text-bad">{err}</p>}
      <p className="text-xs text-mute">Looked up in Statz. p comes from his game log only if the game hasn't started; there's no price, so no edge.</p>
      <div className="flex justify-end gap-2">
        <Button onClick={onCancel}>Cancel</Button>
        <button type="submit" disabled={busy} className="press rounded-control bg-accent-fill px-4 py-2 text-sm font-bold text-on-fill">{busy ? 'Looking up…' : submitLabel}</button>
      </div>
    </form>
  )
}
