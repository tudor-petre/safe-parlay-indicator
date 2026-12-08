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
  statz_effects: Record<string, string>  // same keys: what each failure leaves out or "?" on the board
  prop_count: number
  matched: number
  games: Game[]
  games_known: boolean
  unpublished: string[]  // "projection" / "blowout": Statz hasn't published that data for this slate yet
  skipped: string[]
  skipped_count: number
  unmatched: { player: string; team: string; reason: string; props: number }[]
  simulations: Record<string, string>
  kalshi_counts: Record<string, number>  // how Polymarket legs matched Kalshi markets (empty if Kalshi failed)
  kalshi_skipped: number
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
  // Kalshi, same bet (display only, never in edge). kalshi_status: matched / no market / ? (Kalshi failed)
  kalshi_status: 'matched' | 'no market' | '?'; kalshi_ticker: string | null; kalshi_ask: number | null; kalshi_bid: number | null
  kalshi_fee: number | null; kalshi_cost: number | null; kalshi_dnp_rule: string | null
  cheaper_on: 'kalshi' | 'polymarket' | 'same' | null; kalshi_combo_ok: boolean | null
  // the same whole number of contracts bought with `stake` on each venue, each with its own fee rounding
  stake: number; stake_contracts: number | null; stake_polymarket: number | null; stake_kalshi: number | null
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
  flag_injury: boolean | null
  flag_watch: boolean
  flag_matchup: boolean | null
  flag_cushion: boolean | null
  flag_bench: boolean | null
  flag_minutes: boolean | null
  flag_b2b: boolean | null
  flag_blowout: boolean | null
  flag_projection: boolean | null
  watch_reason: string | null
  slate_unpublished: string[]  // flags Statz has no data for on the whole slate: said once in the header, not per leg
  opp_def_rank: number | null
  teammates_out: string[] | null
  avg_stat: number | null
  avg_minutes: number | null
  team_mismatch: boolean
  match_method: string
  dnp_rule: string
  market_url: string
  market_slug: string
  game_id: string
  last10: boolean[]
  best?: boolean
}

export type LegsResponse = { total_matched: number; passing: number; legs: Leg[]; featured: Leg | null }

export type BoxRow = { date: string; opponent: string; home: boolean; min: number; pts: number; reb: number; ast: number; fg3m: number; value: number; hit: boolean }
export type LegDetail = {
  leg: Leg
  games: BoxRow[]
  rules_text: string
  depth: { asks: [number, number][]; bids: [number, number][] } | null
  depth_error: string | null
}

// --- combos: only legs the user ticked or typed in ---
export type ManualRef = { player: string; stat: Stat; line: number; date: string; statz_slug?: string | null }
export type LegRef = { board_id?: string; slug?: string; manual?: ManualRef }
/** What the checker and the combo panel show for one leg (a board Leg or a resolved manual leg). */
export type PanelLeg = {
  player: string; team: string; opponent: string; stat: string; line: number; tip_off: string; game_date?: string
  p_adj: number | null; p_raw: number | null; ask: number | null; edge_adj: number | null; injury: string; flag_text: string
  game_id?: string; market_slug?: string | null  // what the tracker follows (manual legs: no market)
}
export type Picked = { key: string; ref: LegRef; leg: PanelLeg }
export type VenuePrice = { price: number | null; multiplier: number | null; missing: number }
export type Check = {
  p_all: number | null; fair_multiplier: number | null; ev_per_dollar: number | null; same_game: string[]; missing_p: number
  venues: { polymarket: VenuePrice; kalshi: VenuePrice }; kalshi_combo: 'supported' | 'not offered' | '?'
}
// --- live tracker (display only: a leg's status comes from its Polymarket result alone) ---
export type TrackLeg = { game_id: string; market_slug: string | null; player: string; team: string; opponent: string; stat: string; line: number; tip_off: string }
export type TrackedLeg = {
  player: string; team: string; stat: string; line: number; market_slug: string | null
  status: 'pending' | 'hit' | 'miss' | 'void' | 'no market'; value: number | null; progress: number | null; void_price: number | null
}
export type TrackedGame = {
  game_id: string; away: string; home: string; period: string; live_status: string | null; score: [number, number] | null
  final: boolean; stale: { error: string; age_s: number | null } | null; legs: TrackedLeg[]
}
export type Tracker = { status: string; games: TrackedGame[]; hit: number; legs: number; done: boolean }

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
  stake: number  // $ for the Polymarket vs Kalshi order comparison (display only)
  stat: 'All' | Stat
  rank_by: 'edge_adj' | 'edge_raw'
  hide: string[]
  mins_ratio: number
  mins_std: number
  blowout: number
  proj_margin: number
  cushion: number
  bench_min: number
  inj: string[]
  game: string | null
  best: boolean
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

const json = (method: string, body: unknown) => ({ method, headers: { 'content-type': 'application/json' }, body: JSON.stringify(body) })
export const api = {
  config: () => call<Config>('/api/config'),
  defaultDate: () => call<{ date: string; error: string | null }>('/api/default-date'),
  newBoard: (date: string) =>
    call<BoardSummary>('/api/boards', { method: 'POST', headers: { 'content-type': 'application/json' }, body: JSON.stringify({ date }) }),
  legs: (id: string, p: Params) => call<LegsResponse>(`/api/boards/${id}/legs?${query(p)}`),
  leg: (id: string, slug: string, p: Params) => call<LegDetail>(`/api/boards/${id}/legs/${slug}?${query(p)}`),
  manualLeg: (m: ManualRef) => call<PanelLeg>('/api/manual-leg', json('POST', m)),
  check: (legs: PanelLeg[], multiplier: number | null) => call<Check>('/api/check', json('POST', { legs, multiplier })),
  tracker: (legs: TrackLeg[]) => call<Tracker>('/api/tracker', json('POST', { legs })),
}
