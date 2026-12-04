import { useEffect, useState } from 'react'
import { api, type BoxRow, type LegDetail, type Params } from './api'
import { etDateTime, price, qty, shortDate, signed } from './format'
import { team } from './teams'
import { Button, Card, EdgeBadge, HitSquares, Injury, Pills, Tabs, TeamBadge } from './ui'

const STAT_KEY = { PTS: 'pts', REB: 'reb', AST: 'ast', '3PM': 'fg3m' } as const

export function LegDetailView({ boardId, slug, p, onBack }: { boardId: string; slug: string; p: Params; onBack: () => void }) {
  const [d, setD] = useState<LegDetail | null>(null)
  const [err, setErr] = useState<string | null>(null)
  const [note, setNote] = useState<string | null>(null)
  const [range, setRange] = useState<'season' | 'last10'>('season')
  const [tab, setTab] = useState<'box' | 'rules'>('box')

  useEffect(() => {
    api.leg(boardId, slug, p).then(setD).catch((e) => setErr(String(e)))
  }, [boardId, slug, p])

  if (err) return <Card className="p-8 text-center text-r-red">Couldn't load this leg: {err} <div className="mt-4"><Button onClick={onBack}>← Back to board</Button></div></Card>
  if (!d) return <Card className="p-10 text-center text-mute">Loading leg…</Card>

  const l = d.leg
  const games = range === 'last10' ? d.games.slice(0, 10) : d.games
  const logPick = () => api.logPick(boardId, slug, p).then((r) => setNote(r.message)).catch((e) => setNote(`Couldn't log: ${e}`))

  return (
    <div className="space-y-4">
      {/* Header card, like a match header */}
      <Card className="relative px-6 pb-5 pt-6">
        <div className="absolute left-5 top-5"><Button onClick={onBack}>← Board</Button></div>
        <div className="absolute right-5 top-5 flex flex-col items-end gap-2">
          <Button kind="primary" onClick={logPick} title="Save this leg as it is now (price incl. fee, p, edges, flags, injury)">☆ LOG PICK</Button>
          {note && <span className="text-xs text-mute">{note}</span>}
        </div>
        <div className="mx-auto grid max-w-5xl grid-cols-[1fr_auto_1fr] items-center gap-6">
          <div className="flex items-center justify-end gap-4 text-right">
            <div>
              <div className="whitespace-nowrap text-[22px] font-bold leading-tight">{l.player}</div>
              <div className="text-sm text-mute">{team(l.team).name}</div>
            </div>
            <TeamBadge abbr={l.team} size={64} />
          </div>
          <div className="flex flex-col items-center">
            <div className="text-[44px] font-extrabold leading-none tracking-tight">{l.stat} {l.line}+</div>
            <div className="mt-2"><EdgeBadge edge={l.edge_adj} /></div>
            <div className="mt-1 text-xs text-mute">edge (adj), points</div>
          </div>
          <div className="flex items-center gap-4">
            <TeamBadge abbr={l.opponent} size={64} />
            <div>
              <div className="text-[22px] font-bold leading-tight">vs {team(l.opponent).name}</div>
              <div className="text-sm text-mute">{l.opponent}</div>
            </div>
          </div>
        </div>
        <div className="mt-5 flex flex-wrap items-center justify-center gap-x-6 gap-y-2 text-sm text-mute">
          <span>🗓 {etDateTime(l.tip_off)} ET</span>
          <span>Injury: <Injury status={l.injury} note={l.injury_note} />{l.injury_note ? <span className="ml-1 text-mute">— {l.injury_note.slice(0, 80)}</span> : null}</span>
          <span>If he doesn't play: <b className="text-ink">{l.dnp_rule === 'LFMP' ? 'last fair market price (LFMP)' : 'see rules'}</b></span>
          <a href={l.market_url} target="_blank" rel="noreferrer" className="font-semibold text-accent hover:underline">Open on Polymarket US ↗</a>
          {l.flag_text && <span className="rounded-tag bg-warn-bg px-2.5 py-0.5 text-xs font-semibold text-r-yellow">{l.flag_text}</span>}
        </div>
      </Card>

      <div className="grid gap-4 lg:grid-cols-[380px_minmax(0,1fr)]">
        <div className="space-y-4">
          <Card className="p-5">
            <div className="mb-3 flex items-center justify-between">
              <span className="font-bold">Price (YES)</span>
              <span className="text-xs text-mute">spread {price(l.spread)}</span>
            </div>
            <div className="grid grid-cols-2 gap-2">
              <Box label="Best ask" value={price(l.ask)} />
              <Box label="Bid" value={price(l.bid)} />
              <Box label={`Fill $${p.stake}`} value={l.book_error ? '?' : price(l.fill_price, 3)} hi />
              <Box label="Fee" value={price(l.fee, 3)} />
            </div>
            <div className="mt-2 flex items-center justify-between rounded-panel bg-raised px-3 py-2">
              <span className="text-sm text-mute">Cost per contract (fill + fee)</span>
              <span className="font-bold">{price(l.cost, 3)}</span>
            </div>
            {l.fill_contracts != null && !l.thin && (
              <p className="mt-2 text-xs text-mute">${p.stake} buys {l.fill_contracts.toFixed(2)} contracts at an average {price(l.fill_price, 4)}.</p>
            )}
            {l.thin && (
              <p className="mt-2 text-xs text-r-yellow">Thin: the whole ask book fills only ${(l.fillable ?? 0).toFixed(2)} of your ${p.stake}{l.fill_contracts ? ` (${l.fill_contracts.toFixed(2)} contracts at ${price(l.fill_price, 4)})` : ''}. Edge is at that price.</p>
            )}
            {l.book_error && <p className="mt-2 text-xs text-r-red">Order book unavailable ({l.book_error}): fee and edge use the quoted best ask.</p>}
          </Card>
          <Depth d={d} ask={l.ask} />
          <Card className="p-5">
            <div className="mb-2 flex items-center justify-between">
              <span className="font-bold">{l.stat} vs the line</span>
              <span className="text-xs text-mute">games played, oldest → newest</span>
            </div>
            <Momentum games={d.games} line={l.line} />
          </Card>
          <Card className="p-5">
            <div className="mb-3 font-bold">Leg numbers</div>
            <dl className="grid grid-cols-2 gap-x-4 gap-y-2 text-sm">
              <Stat k="p (adj)" v={l.p_adj == null ? '—' : `${(l.p_adj * 100).toFixed(1)}%`} />
              <Stat k="p (raw)" v={l.p_raw == null ? '—' : `${(l.p_raw * 100).toFixed(0)}%`} />
              <Stat k="Edge (raw)" v={l.edge_raw == null ? '—' : `${signed(l.edge_raw * 100)} pp`} />
              <Stat k="Streak" v={`H${l.streak_label}`} />
              <Stat k="Hits / games" v={`${l.hits}/${l.games}`} />
              <Stat k="Comfort" v={l.comfort == null ? '—' : l.comfort.toFixed(0)} />
              <Stat k="Min margin" v={l.min_margin == null ? '—' : String(l.min_margin)} />
              <Stat k="Avg margin" v={l.avg_margin == null ? '—' : l.avg_margin.toFixed(1)} />
              <Stat k="Near misses" v={String(l.near_misses)} />
              <Stat k="DNPs (last 15)" v={l.dnps_last15 == null ? '—' : String(l.dnps_last15)} />
              <Stat k="Projection" v={l.projection == null ? '—' : `${l.projection.toFixed(1)} (${signed(l.proj_margin)})`} />
              <Stat k="Std (window)" v={l.std == null ? '—' : l.std.toFixed(2)} />
            </dl>
            {l.team_mismatch && <p className="mt-3 text-xs text-r-yellow">Team check: Polymarket lists {l.team}, Statz has {l.statz_team}.</p>}
          </Card>
        </div>

        <Card className="min-w-0">
          <Tabs value={tab} onChange={setTab} tabs={[{ id: 'box', label: 'Box score' }, { id: 'rules', label: 'Market rules' }]} />
          {tab === 'box' ? (
            <>
              <div className="flex items-center justify-between px-5 pt-4">
                <Pills value={range} onChange={setRange} options={[{ id: 'season', label: `Season (${d.games.length})` }, { id: 'last10', label: 'Last 10' }]} />
                <HitSquares hits={l.last10} size={18} />
              </div>
              <BoxScore games={games} stat={l.stat} teamAbbr={l.team} />
            </>
          ) : (
            <p className="whitespace-pre-line px-6 py-5 text-sm leading-6 text-ink-soft">{d.rules_text}</p>
          )}
        </Card>
      </div>
    </div>
  )
}

const Box = ({ label, value, hi }: { label: string; value: string; hi?: boolean }) => (
  <div className={`flex items-center justify-between rounded-panel border px-3 py-2 ${hi ? 'border-accent' : 'border-line'} bg-raised`}>
    <span className="text-sm text-mute">{label}</span>
    <span className="font-bold">{value}</span>
  </div>
)
const Stat = ({ k, v }: { k: string; v: string }) => (
  <div className="flex justify-between border-b border-line-soft py-1"><dt className="text-mute">{k}</dt><dd className="font-semibold">{v}</dd></div>
)

function Depth({ d, ask }: { d: LegDetail; ask: number }) {
  return (
    <Card className="p-5">
      <div className="mb-3 flex items-center justify-between">
        <span className="font-bold">Order depth</span>
        <span className="text-xs text-mute">YES · contracts per price</span>
      </div>
      {d.depth_error ? (
        <p className="text-sm text-r-red">Order book unavailable: {d.depth_error}</p>
      ) : !d.depth ? null : (
        <>
          {d.depth.asks.length && Math.abs(d.depth.asks[0][0] - ask) > 1e-9 && (
            <p className="mb-2 text-xs text-r-yellow">The best ask is now {d.depth.asks[0][0].toFixed(2)} (board shows {ask.toFixed(2)} from this refresh).</p>
          )}
          <div className="grid grid-cols-2 gap-4">
            <Side title="Asks (buy YES)" rows={d.depth.asks} color="bg-depth-ask" />
            <Side title="Bids" rows={d.depth.bids} color="bg-depth-bid" />
          </div>
        </>
      )}
    </Card>
  )
}

function Side({ title, rows, color }: { title: string; rows: [number, number][]; color: string }) {
  const max = Math.max(1, ...rows.map((r) => r[1]))
  return (
    <div>
      <div className="mb-1 text-xs text-mute">{title}</div>
      {rows.length === 0 ? <div className="text-sm text-mute">none</div> : rows.map(([px, size]) => (
        <div key={px} className="relative mb-1 flex justify-between overflow-hidden rounded-chip px-2 py-1 text-sm">
          <span className={`absolute inset-y-0 left-0 ${color}`} style={{ width: `${(size / max) * 100}%` }} />
          <span className="relative font-semibold">{px.toFixed(2)}</span>
          <span className={`relative ${size < 1 ? 'text-r-yellow' : 'text-mute'}`} title={size < 1 ? 'Less than one contract at this price' : undefined}>{qty(size)}</span>
        </div>
      ))}
    </div>
  )
}

/** stat − line per game as a two-tone area around the line: green above, purple below. */
function Momentum({ games, line }: { games: BoxRow[]; line: number }) {
  const g = [...games].reverse()
  if (g.length < 2) return <p className="text-sm text-mute">Not enough games.</p>
  const W = 340, H = 150, pad = 4
  const diffs = g.map((x) => x.value - line)
  const top = Math.max(1, ...diffs), bottom = Math.min(-1, ...diffs)
  const y = (v: number) => pad + ((top - v) / (top - bottom)) * (H - 2 * pad)
  const x = (i: number) => (i / (g.length - 1)) * W
  const y0 = y(0)
  const pts = diffs.map((v, i) => `${x(i).toFixed(1)},${y(v).toFixed(1)}`).join(' ')
  const area = `M0,${y0} L${pts.replaceAll(' ', ' L')} L${W},${y0} Z`
  return (
    <div>
      <div className="flex gap-2">
        <svg viewBox={`0 0 ${W} ${H}`} className="w-full" preserveAspectRatio="none" style={{ height: H }}>
          <defs>
            <clipPath id="above"><rect x="0" y="0" width={W} height={y0} /></clipPath>
            <clipPath id="below"><rect x="0" y={y0} width={W} height={H - y0} /></clipPath>
          </defs>
          <rect x="0" y="0" width={W} height={y0} style={{ fill: 'var(--color-chart-over-bg)' }} />
          <rect x="0" y={y0} width={W} height={H - y0} style={{ fill: 'var(--color-chart-under-bg)' }} />
          <path d={area} style={{ fill: 'var(--color-chart-over)' }} clipPath="url(#above)" />
          <path d={area} style={{ fill: 'var(--color-chart-under)' }} clipPath="url(#below)" />
          {g.map((_, i) => i > 0 && i % 5 === 0 && <line key={i} x1={x(i)} x2={x(i)} y1="0" y2={H} style={{ stroke: 'var(--color-page)' }} strokeWidth="2" />)}
          <line x1="0" x2={W} y1={y0} y2={y0} style={{ stroke: 'var(--color-mark)' }} strokeWidth="1.5" strokeDasharray="5 4" />
        </svg>
        <div className="flex w-10 flex-col justify-between text-right text-xs text-mute" style={{ height: H }}>
          <span>{line + top}</span>
          <span className="text-mark">{line}</span>
          <span>{line + bottom}</span>
        </div>
      </div>
      <div className="mt-1 flex justify-between pr-12 text-xs text-mute">
        <span>{shortDate(g[0].date)}</span>
        <span>{shortDate(g[g.length - 1].date)}</span>
      </div>
    </div>
  )
}

function BoxScore({ games, stat, teamAbbr }: { games: BoxRow[]; stat: keyof typeof STAT_KEY; teamAbbr: string }) {
  const cols: { key: keyof BoxRow; label: string; stat?: keyof typeof STAT_KEY }[] = [
    { key: 'min', label: 'MIN' }, { key: 'pts', label: 'PTS', stat: 'PTS' }, { key: 'reb', label: 'REB', stat: 'REB' },
    { key: 'ast', label: 'AST', stat: 'AST' }, { key: 'fg3m', label: '3PM', stat: '3PM' },
  ]
  return (
    <div className="overflow-x-auto pb-3 pt-2">
      <table className="w-full text-[15px] whitespace-nowrap">
        <thead>
          <tr className="text-[13px] text-tab">
            <th className="w-2" />
            <th className="px-3 py-3 text-left font-semibold">Date</th>
            <th className="px-3 text-left font-semibold">Opponent</th>
            {cols.map((c) => (
              <th key={c.key} className={`relative px-3 text-center font-semibold ${c.stat === stat ? 'text-accent' : ''}`}>
                {c.label}
                {c.stat === stat && <span className="absolute inset-x-1 bottom-0 h-0.5 rounded-chip bg-accent" />}
              </th>
            ))}
          </tr>
        </thead>
        <tbody>
          {games.map((g) => (
            <tr key={g.date} className="border-t border-line-soft">
              <td className="p-0"><span className="block h-12 w-1" style={{ background: team(teamAbbr).bg }} /></td>
              <td className="px-3">{shortDate(g.date)}</td>
              <td className="px-3">
                <span className="inline-flex items-center gap-2"><span className="text-mute">{g.home ? 'vs' : '@'}</span><TeamBadge abbr={g.opponent} size={24} />{g.opponent}</span>
              </td>
              {cols.map((c) => (
                <td key={c.key} className={`px-3 text-center ${c.stat === stat ? 'bg-col-hi' : ''}`}>
                  {c.stat === stat ? (
                    <span className={`inline-block min-w-9 rounded-chip px-1.5 py-0.5 font-bold text-on-fill ${g.hit ? 'bg-hit' : 'bg-miss'}`}>{g[c.key] as number}</span>
                  ) : c.key === 'min' ? `${g.min}'` : (g[c.key] as number)}
                </td>
              ))}
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  )
}
