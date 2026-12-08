import type { ReactNode } from 'react'
import { useState } from 'react'
import type { Config, Game, Leg, Params } from './api'
import { etDateTime, etTime, price, shortDate } from './format'
import { team } from './teams'
import { flagExplanations } from './flags'
import { Card, CheaperBadge, EdgeBadge, FlagButton, FlagList, HitSquares, Injury, Pills, Streak, TeamBadge } from './ui'

// ---------- Featured ----------

export function Featured({ leg, p, onOpen, blocked, blockedIsError = true }: { leg: Leg | null; p: Params; onOpen: (l: Leg) => void; blocked?: ReactNode; blockedIsError?: boolean }) {
  const flags = leg ? flagExplanations(leg, p) : []
  return (
    <Card title="Featured">
      {!leg ? (
        <p className={`px-6 pb-8 pt-2 text-center text-sm ${blocked && blockedIsError ? 'text-bad' : 'text-mute'}`}>{blocked ?? 'No positive-edge leg on this slate'}</p>
      ) : (
        <div className="px-5 pb-5">
          <div className="mb-4 flex justify-center">
            <span className="rounded-tag bg-raised px-4 py-1.5 text-sm font-semibold">{etDateTime(leg.tip_off)}</span>
          </div>
          <button onClick={() => onOpen(leg)} className="press-row grid w-full grid-cols-[1fr_auto_1fr] items-center gap-2 text-center">
            <div className="flex flex-col items-center gap-1.5">
              <TeamBadge abbr={leg.team} size={56} />
              <span className="text-sm font-semibold">{team(leg.team).name}</span>
            </div>
            <div className="flex flex-col items-center gap-1">
              <span className="text-[34px] font-extrabold leading-none tracking-tight">
                {leg.stat} {leg.line}+
              </span>
              <span className="text-sm text-mute">{leg.player}</span>
            </div>
            <div className="flex flex-col items-center gap-1.5">
              <TeamBadge abbr={leg.opponent} size={56} />
              <span className="text-sm font-semibold text-mute">vs {team(leg.opponent).name}</span>
            </div>
          </button>
          <div className="mt-5 flex items-center justify-between">
            <span className="text-sm font-bold">Edge (adj)</span>
            <EdgeBadge edge={leg.edge_adj} />
          </div>
          <div className="mt-2 grid grid-cols-3 gap-2">
            <PriceBox label="Best ask" value={price(leg.ask)} highlight />
            <PriceBox label="Fee" value={price(leg.fee, 3)} />
            <PriceBox label="Cost" value={price(leg.cost, 3)} />
          </div>
          <div className="mt-4 flex items-center justify-between text-sm text-mute">
            <span>Streak <Streak l={leg} /></span>
            <span>{leg.hits}/{leg.games} games</span>
          </div>
          <div className="mt-2 flex justify-center"><HitSquares hits={leg.last10} size={22} /></div>
          <div className="mt-2 text-sm"><Injury status={leg.injury} note={leg.injury_note} /></div>
          {flags.length > 0 && <div className="mt-3 border-t border-line-soft pt-3 text-[13px]"><FlagList items={flags} /></div>}
        </div>
      )}
    </Card>
  )
}

function PriceBox({ label, value, highlight }: { label: string; value: string; highlight?: boolean }) {
  return (
    <div className={`flex flex-col items-center rounded-panel border px-2 py-1.5 ${highlight ? 'border-accent' : 'border-line'} bg-raised`}>
      <span className="text-xs text-mute">{label}</span>
      <span className="font-bold">{value}</span>
    </div>
  )
}

// ---------- Games ----------

export function Games({ games, known, blocked, blockedIsError = true, date, selected, onSelect, onShiftDate }: {
  games: Game[]; known: boolean; blocked?: string | null; blockedIsError?: boolean; date: string; selected: string | null
  onSelect: (key: string | null) => void; onShiftDate: (days: number) => void
}) {
  const now = Date.now()
  return (
    <Card title="Games">
      <div className="flex items-center justify-between gap-2 border-b border-line px-3 pb-4">
        <Pills
          compact
          options={[{ id: 'all', label: 'All' }, { id: 'one', label: selected ? selected.replace('-', ' @ ') : 'One game' }]}
          value={selected ? 'one' : 'all'}
          onChange={(v) => v === 'all' && onSelect(null)}
        />
        <div className="flex items-center gap-1.5">
          <ArrowButton dir="left" onClick={() => onShiftDate(-1)} title="Previous day" />
          <span className="w-12 text-center text-sm font-semibold">{shortDate(date)}</span>
          <ArrowButton dir="right" onClick={() => onShiftDate(1)} title="Next day" />
        </div>
      </div>
      {!known ? (
        <p className={`px-6 py-6 text-center text-sm ${blockedIsError ? 'text-bad' : 'text-mute'}`}>{blocked ? 'Schedule not loaded: ' + blocked.replace('No legs: ', '') : 'Statz schedule unavailable for this date (see Skipped → Statz errors).'}</p>
      ) : games.length === 0 ? (
        <p className="px-6 py-6 text-center text-sm text-mute">No games on this date.</p>
      ) : (
        <ul className="py-2">
          {games.map((g) => {
            const started = g.status === 'final' || (g.start_time != null && Date.parse(g.start_time) < now)
            const isSel = selected === g.key
            return (
              <li key={g.key}>
                <button
                  onClick={() => onSelect(isSel ? null : g.key)}
                  className={`press-row grid w-full grid-cols-[60px_minmax(0,1fr)_auto] items-center gap-3 px-4 py-3 text-left transition-colors ${isSel ? 'bg-selected' : 'hover:bg-row-hover'}`}
                >
                  <div className="text-center text-xs leading-5 text-mute">
                    <div>{g.start_time ? etTime(g.start_time) : '—'}</div>
                    <div className={g.status === 'final' ? '' : started ? 'text-miss' : ''}>
                      {g.status === 'final' ? 'FT' : started ? 'Started' : `${g.props} props`}
                    </div>
                  </div>
                  <div className="space-y-1.5">
                    <TeamRow abbr={g.away.abbr} />
                    <TeamRow abbr={g.home.abbr} at />
                  </div>
                  <div className="grid grid-cols-[auto_auto] items-center gap-x-3 gap-y-1.5 text-right">
                    <Proj v={g.away.projected_points} /> <Win v={g.away.win_probability} />
                    <Proj v={g.home.projected_points} /> <Win v={g.home.win_probability} />
                  </div>
                </button>
              </li>
            )
          })}
        </ul>
      )}
      <p className="border-t border-line px-5 py-3 text-xs text-mute">Statz projected score and win chance · click a game to filter the board</p>
    </Card>
  )
}

function TeamRow({ abbr, at }: { abbr: string; at?: boolean }) {
  return (
    <div className="flex items-center gap-2.5">
      <TeamBadge abbr={abbr} size={22} />
      <span className="truncate whitespace-nowrap text-[15px]">{at ? '@ ' : ''}{team(abbr).name}</span>
    </div>
  )
}
const Proj = ({ v }: { v: number | null }) => <span className="text-[15px] font-semibold">{v == null ? '—' : v.toFixed(1)}</span>
const Win = ({ v }: { v: number | null }) => (
  <span className={`min-w-12 rounded-chip px-1.5 py-0.5 text-center text-xs font-bold ${v != null && v >= 50 ? 'bg-good-bg text-good' : 'bg-subtle text-mute'}`}>
    {v == null ? '—' : `${v.toFixed(0)}%`}
  </span>
)

export function ArrowButton({ dir, onClick, title }: { dir: 'left' | 'right'; onClick: () => void; title: string }) {
  return (
    <button title={title} onClick={onClick} className="press flex h-9 w-8 shrink-0 items-center justify-center rounded-control bg-raised text-ink hover:bg-raised-hover">
      <svg width="14" height="14" viewBox="0 0 14 14" fill="none" stroke="currentColor" strokeWidth="2.2" strokeLinecap="round" strokeLinejoin="round">
        {dir === 'left' ? <path d="M9 2 4 7l5 5" /> : <path d="M5 2l5 5-5 5" />}
      </svg>
    </button>
  )
}

// ---------- Filters ----------

const HIDES: { id: string; label: string }[] = [
  { id: 'injury', label: 'Injury (him or a top-2 scorer out)' },
  { id: 'watch', label: 'Watchlist' },
  { id: 'matchup', label: 'Tough matchup (PTS)' },
  { id: 'cushion', label: 'Thin cushion' },
  { id: 'bench', label: 'Bench (low minutes)' },
  { id: 'minutes', label: 'Unstable minutes' },
  { id: 'b2b', label: 'Back-to-back' },
  { id: 'blowout', label: 'Blowout risk' },
  { id: 'projection', label: 'Projection below line' },
]

export function FilterPanel({ p, set, cfg }: { p: Params; set: (patch: Partial<Params>) => void; cfg: Config }) {
  const [open, setOpen] = useState(false)
  const [adv, setAdv] = useState(false)
  const toggleHide = (id: string) => set({ hide: p.hide.includes(id) ? p.hide.filter((h) => h !== id) : [...p.hide, id] })
  const active = p.hide.length + (p.best ? 1 : 0)
  return (
    <div className="mx-4 mt-4 rounded-panel border border-line">
      <button onClick={() => setOpen(!open)} className="press-row flex w-full items-center justify-between px-4 py-3 text-sm font-semibold">
        <span>
          Filters <span className="ml-2 font-normal text-mute">streak ≥ {p.min_streak} · ask ≤ {p.max_price.toFixed(2)}{active ? ` · ${active} optional on` : ''}</span>
        </span>
        <svg width="14" height="14" viewBox="0 0 14 14" className={`transition-transform duration-200 ease-[cubic-bezier(0.23,1,0.32,1)] ${open ? 'rotate-180' : ''}`} fill="none" stroke="currentColor" strokeWidth="2">
          <path d="m2 5 5 5 5-5" />
        </svg>
      </button>
      {open && (
        <div className="reveal grid gap-x-8 gap-y-4 border-t border-line px-4 py-4 text-sm md:grid-cols-2">
          <Slider label="Min streak (games)" value={p.min_streak} min={1} max={cfg.streak_cap} step={1} fmt={(v) => String(v)} onChange={(v) => set({ min_streak: v })} />
          <Slider label="Max price (ask)" value={p.max_price} min={0.5} max={0.99} step={0.01} fmt={(v) => v.toFixed(2)} onChange={(v) => set({ max_price: v })} />
          <Slider label="Stake for the Kalshi comparison" value={p.stake} min={1} max={200} step={1} fmt={(v) => `$${v}`} onChange={(v) => set({ stake: v })} />
          <div className="flex items-center gap-3">
            <span className="text-mute">Rank by</span>
            <Pills options={[{ id: 'edge_adj', label: 'Edge (adj)' }, { id: 'edge_raw', label: 'Edge (raw)' }]} value={p.rank_by} onChange={(v) => set({ rank_by: v })} />
          </div>
          <Toggle label="Highlight best leg per game (display only)" on={p.best} onChange={(v) => set({ best: v })} />
          <div className="md:col-span-2">
            <div className="mb-2 text-mute">Hide flagged legs (flags always show in the table; unknown “?” never hides)</div>
            <div className="flex flex-wrap gap-2">
              {HIDES.map((h) => (
                <button key={h.id} onClick={() => toggleHide(h.id)}
                  className={`press rounded-pill px-3 py-1.5 text-xs font-semibold ${p.hide.includes(h.id) ? 'bg-accent-fill text-on-fill' : 'bg-raised text-ink hover:bg-raised-hover'}`}>
                  {h.label}
                </button>
              ))}
            </div>
          </div>
          <Slider label="Minutes: last-5 avg below × window avg" value={p.mins_ratio} min={0.5} max={1} step={0.01} fmt={(v) => v.toFixed(2)} onChange={(v) => set({ mins_ratio: v })} />
          <Slider label="…or minutes std above" value={p.mins_std} min={0} max={20} step={0.5} fmt={(v) => v.toFixed(1)} onChange={(v) => set({ mins_std: v })} />
          <Slider label="Blowout: either side's win chance ≥" value={p.blowout} min={50} max={99} step={1} fmt={(v) => `${v}%`} onChange={(v) => set({ blowout: v })} />
          <Slider label="Thin cushion: window avg within % of line" value={p.cushion} min={0} max={0.5} step={0.01} fmt={(v) => `${Math.round(v * 100)}%`} onChange={(v) => set({ cushion: v })} />
          <Slider label="Bench: window avg minutes below" value={p.bench_min} min={10} max={36} step={1} fmt={(v) => String(v)} onChange={(v) => set({ bench_min: v })} />
          <Slider label="Projection below line +" value={p.proj_margin} min={0} max={10} step={0.5} fmt={(v) => v.toFixed(1)} onChange={(v) => set({ proj_margin: v })} />
          <div className="md:col-span-2">
            <div className="mb-2 text-mute">Injury statuses the injury filter hides</div>
            <div className="flex flex-wrap gap-2">
              {cfg.injury_statuses.map((s) => (
                <button key={s} onClick={() => set({ inj: p.inj.includes(s) ? p.inj.filter((x) => x !== s) : [...p.inj, s] })}
                  className={`press rounded-pill px-3 py-1.5 text-xs font-semibold ${p.inj.includes(s) ? 'bg-seg-on text-seg-on-ink' : 'bg-raised text-ink hover:bg-raised-hover'}`}>
                  {s}
                </button>
              ))}
            </div>
          </div>
          <div className="md:col-span-2">
            <button onClick={() => setAdv(!adv)} className="press text-xs font-semibold text-tab hover:text-accent">{adv ? '▾' : '▸'} Advanced</button>
            {adv && (
              <div className="reveal mt-3 grid gap-x-8 gap-y-4 md:grid-cols-2">
                <Slider label="Prior weight k (games)" value={p.k} min={0} max={50} step={1} fmt={(v) => String(v)} onChange={(v) => set({ k: v })} />
                <Slider label="Prior mean m (capped at his hit rate)" value={p.m} min={0.5} max={0.99} step={0.01} fmt={(v) => v.toFixed(2)} onChange={(v) => set({ m: v })} />
                <label className="flex items-center gap-3">
                  <span className="text-mute">Fee tier</span>
                  <select value={p.tier} onChange={(e) => set({ tier: e.target.value })} className="rounded-control bg-raised px-2 py-1.5">
                    {Object.entries(cfg.fee_tiers).map(([name, theta]) => <option key={name} value={name}>{name} · θ {theta}</option>)}
                  </select>
                </label>
                <div className="flex items-center gap-3">
                  <span className="text-mute">Near-miss tolerance</span>
                  {(['nm_pts', 'nm_reb', 'nm_ast', 'nm_3pm'] as const).map((key, i) => (
                    <label key={key} className="flex items-center gap-1">
                      <span className="text-xs text-mute">{cfg.stats[i]}</span>
                      <input type="number" min={0} max={10} value={p[key]} onChange={(e) => set({ [key]: Number(e.target.value) } as Partial<Params>)}
                        className="w-12 rounded-control bg-raised px-1.5 py-1 text-center" />
                    </label>
                  ))}
                </div>
              </div>
            )}
          </div>
        </div>
      )}
    </div>
  )
}

function Slider({ label, value, min, max, step, fmt, onChange }: { label: string; value: number; min: number; max: number; step: number; fmt: (v: number) => string; onChange: (v: number) => void }) {
  return (
    <label className="block">
      <div className="mb-1 flex justify-between"><span className="text-mute">{label}</span><span className="font-bold">{fmt(value)}</span></div>
      <input type="range" className="w-full" min={min} max={max} step={step} value={value} onChange={(e) => onChange(Number(e.target.value))} />
    </label>
  )
}

function Toggle({ label, on, onChange }: { label: string; on: boolean; onChange: (v: boolean) => void }) {
  return (
    <button onClick={() => onChange(!on)} className="press flex items-center gap-3 text-left">
      <span className={`relative h-5 w-9 rounded-pill transition-colors ${on ? 'bg-accent-fill' : 'bg-line'}`}>
        <span className={`knob absolute left-0.5 top-0.5 h-4 w-4 rounded-pill bg-seg-on ${on ? 'translate-x-4' : ''}`} />
      </span>
      <span>{label}</span>
    </button>
  )
}

// ---------- Board table ----------

/** What the edge was computed from, for the edge cells' tooltip: the best ask plus the fee. */
function costTip(l: Leg): string {
  return `ask ${price(l.ask)} + fee ${price(l.fee, 3)} = cost ${price(l.cost, 3)}`
}

// Cheaper column sort: a view order only (the # column keeps the edge rank; ties keep the edge order).
const CHEAPER_ORDER: Record<string, number> = { kalshi: 0, polymarket: 1, same: 2 }
const cheaperKey = (l: Leg) => CHEAPER_ORDER[l.cheaper_on ?? ''] ?? 3
type CheaperSort = 'off' | 'asc' | 'desc'

export function BoardTable({ legs, p, rankBy, onOpen, ticked, tickKey, onTick }: { legs: Leg[]; p: Params; rankBy: string; onOpen: (l: Leg) => void; ticked: Set<string>; tickKey: (l: Leg) => string; onTick: (l: Leg) => void }) {
  const [sort, setSort] = useState<CheaperSort>('off')
  const ranked = legs.map((l, i) => ({ l, rank: i + 1 }))
  const rows = sort === 'off' ? ranked
    : [...ranked].sort((a, b) => (cheaperKey(a.l) - cheaperKey(b.l)) * (sort === 'asc' ? 1 : -1) || a.rank - b.rank)
  const nextSort: Record<CheaperSort, CheaperSort> = { off: 'asc', asc: 'desc', desc: 'off' }
  return (
    <div className="overflow-x-auto px-1.5 pb-3">
      <table className="w-full text-[14px] whitespace-nowrap">
        <thead>
          <tr className="text-left text-[13px] text-mute">
            <th className="w-8 px-1.5 py-3 font-normal"><span className="sr-only">Pick for combo</span></th>
            <th className="w-10 px-1.5 py-3 text-center font-normal">#</th>
            <th className="px-1.5 font-normal">Player</th>
            <th className="px-1.5 font-normal">Leg</th>
            <th className="px-1.5 text-center font-normal">Flags</th>
            <th className="px-1.5 text-right font-normal" title="Raw best ask">Ask</th>
            <th className={`px-1.5 text-center font-normal ${rankBy === 'edge_adj' ? 'text-accent' : ''}`}>Edge (adj)</th>
            <th className="px-1.5 text-center font-normal">STR</th>
            <th className="px-1.5 text-center font-normal">Last 10</th>
            <th className="px-1.5 text-center font-normal" aria-sort={sort === 'off' ? 'none' : sort === 'asc' ? 'ascending' : 'descending'}>
              <button onClick={() => setSort(nextSort[sort])} className={`press inline-flex items-center gap-1 ${sort !== 'off' ? 'text-accent' : 'hover:text-ink'}`}
                title={`Cheaper venue for your $${p.stake} stake, fees included. Click to sort: Kalshi first, Polymarket first, then back to edge order.`}>
                Cheaper <span aria-hidden>{sort === 'asc' ? '▲' : sort === 'desc' ? '▼' : '↕'}</span>
              </button>
            </th>
          </tr>
        </thead>
        <tbody>
          {rows.map(({ l, rank }) => (
            <tr key={l.market_slug} onClick={() => onOpen(l)}
              className={`press-row border-t border-line-soft hover:bg-row-hover ${l.injury === 'Out' ? 'text-mute grayscale' : ''} ${l.best ? 'bg-row-best' : ''}`}>
              <td className={`px-1.5 py-3 text-center ${l.safer ? 'row-safer' : ''}`} onClick={(e) => e.stopPropagation()}>
                <input type="checkbox" checked={ticked.has(tickKey(l))} onChange={() => onTick(l)}
                  aria-label={`Pick ${l.player} ${l.stat} ${l.line}+ for the combo checker`} className="h-4 w-4 cursor-pointer accent-accent-fill" />
              </td>
              <td className="px-1.5 text-center font-semibold">{rank}</td>
              <td className="px-1.5">
                <div className="flex items-center gap-2.5">
                  <TeamBadge abbr={l.team} size={30} />
                  <div className="leading-tight">
                    <div className="text-[15px]">{l.best ? '★ ' : ''}{l.player}</div>
                    <div className="text-xs text-mute">{l.team} vs {l.opponent} · {etTime(l.tip_off)}</div>
                  </div>
                </div>
              </td>
              <td className="px-1.5 font-semibold whitespace-nowrap">{l.stat} {l.line}+</td>
              <td className="px-1.5"><div className="flex justify-center"><FlagButton leg={l} p={p} /></div></td>
              <td className="px-1.5 text-right text-mute">{price(l.ask)}</td>
              <td className="px-1.5 text-center" title={costTip(l)}><EdgeBadge edge={l.edge_adj} /></td>
              <td className="px-1.5 text-center font-semibold"><Streak l={l} /></td>
              <td className="px-1.5 text-center"><HitSquares hits={l.last10} size={13} /></td>
              <td className="px-1.5 text-center"><CheaperBadge on={l.cheaper_on} /></td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  )
}

