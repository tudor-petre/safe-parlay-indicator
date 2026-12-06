// Typed client for api.py. Every number shown in the UI comes from these responses; nothing is computed
// or invented client-side beyond formatting.

export type Stat = 'PTS' | 'REB' | 'AST' | '3PM'
export type TeamLine = { abbr: string; projected_points: number | null; win_probability: number | null }

export type Game = {
  key: string
  away: TeamLine
  home: TeamLine
  status: string
  start_time: string | null
  props: number
}

export type BoardSummary = {
  id: string
  date: string
  fetched_at: string
  sources: Record<string, string | null>
  statz_errors: Record<string, string>
  prop_count: number
  matched: number
  games: Game[]
  games_known: boolean
  skipped: string[]
  skipped_count: number
  unmatched: { player: string; team: string; reason: string; props: number }[]
  simulations: Record<string, string>
}

export type Leg = {
  player: string
  team: string
  opponent: string
  statz_team: string
  tip_off: string
  stat: Stat
  line: number
  ask: number
  bid: number | null
  spread: number | null
  fee: number
  cost: number
  edge_adj: number | null
  edge_raw: number | null
  p_adj: number | null
  p_raw: number | null
  streak: number
  streak_label: string
  safer: boolean
  hits: number
  games: number
  hit_rate: number | null
  comfort: number | null
  min_margin: number | null
  avg_margin: number | null
  near_misses: number
  std: number | null
  dnps_last15: number | null
  injury: string
  injury_note: string
  projection: number | null
  proj_margin: number | null
  flag_text: string
  team_mismatch: boolean
  match_method: string
  dnp_rule: string
  market_url: string
  market_slug: string
  game_id: string
  last10: boolean[]
  best?: boolean
  fill_price: number | null  // average price to buy the stake, walking the ask book
  fill_contracts: number | null
  fillable: number | null  // dollars the book can fill (< stake when thin)
  thin: boolean
  book_error: string | null
}

export type LegsResponse = { total_matched: number; passing: number; legs: Leg[]; featured: Leg | null; pricing: { done: number; total: number } }

export type BoxRow = { date: string; opponent: string; home: boolean; min: number; pts: number; reb: number; ast: number; fg3m: number; value: number; hit: boolean }
export type LegDetail = {
  leg: Leg
  games: BoxRow[]
  rules_text: string
  depth: { asks: [number, number][]; bids: [number, number][] } | null
  depth_error: string | null
}

export type CalRow = { bucket: string; picks: number; predicted: number | null; actual: number | null }
export type Pick = Record<string, string | number | null>
export type Results = {
  path: string
  summary: { hits: number; misses: number; voids: number; pending: number; hit_rate: number | null; staked: number; pnl: number; pnl_per_dollar: number | null } | null
  calibration: { p_adj: CalRow[]; p_raw: CalRow[] } | null
  picks: Pick[]
}

export type Params = {
  k: number
  m: number
  tier: string
  nm_pts: number
  nm_reb: number
  nm_ast: number
  nm_3pm: number
  min_streak: number
  max_price: number
  stat: 'All' | Stat
  rank_by: 'edge_adj' | 'edge_raw'
  hide: string[]
  mins_ratio: number
  mins_std: number
  blowout: number
  proj_margin: number
  inj: string[]
  game: string | null
  best: boolean
  stake: number
}

export type Config = {
  stats: Stat[]
  fee_tiers: Record<string, number>
  defaults: Params
  injury_statuses: string[]
  streak_cap: number
  safer_streak: number
  simulations: Record<string, string>
}

async function call<T>(path: string, init?: RequestInit): Promise<T> {
  const r = await fetch(path, init)
  if (!r.ok) {
    let msg = `${r.status} ${r.statusText}`
    try {
      const body = await r.json()
      if (body?.detail) msg = typeof body.detail === 'string' ? body.detail : JSON.stringify(body.detail)
    } catch { /* not JSON */ }
    throw new Error(msg)
  }
  return r.json() as Promise<T>
}

function query(p: Params): string {
  const q = new URLSearchParams()
  for (const [k, v] of Object.entries(p)) {
    if (v === null || v === undefined) continue
    if (Array.isArray(v)) {
      if (k === 'inj' && v.length === 0) q.append('inj', '')  // empty list = hide no statuses
      v.forEach((x) => q.append(k, String(x)))
    } else q.set(k, String(v))
  }
  return q.toString()
}

const post = { method: 'POST' }
export const api = {
  config: () => call<Config>('/api/config'),
  defaultDate: () => call<{ date: string; error: string | null }>('/api/default-date'),
  newBoard: (date: string) =>
    call<BoardSummary>('/api/boards', { method: 'POST', headers: { 'content-type': 'application/json' }, body: JSON.stringify({ date }) }),
  // the server answers within ~1 s with the legs priced so far; the timeout surfaces a request that never returns
  legs: (id: string, p: Params) => call<LegsResponse>(`/api/boards/${id}/legs?${query(p)}`, { signal: AbortSignal.timeout(30_000) }),
  leg: (id: string, slug: string, p: Params) => call<LegDetail>(`/api/boards/${id}/legs/${slug}?${query(p)}`),
  logPick: (id: string, slug: string, p: Params) =>
    call<{ logged: boolean; message: string }>(`/api/boards/${id}/legs/${slug}/pick?${query(p)}`, post),
  settle: () => call<{ settled: number; errors: Record<string, string> }>('/api/settle', post),
  results: () => call<Results>('/api/results'),
}
