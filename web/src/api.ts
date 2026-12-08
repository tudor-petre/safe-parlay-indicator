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

export type CalRow = { bucket: string; picks: number; predicted: number | null; actual: number | null }
export type Pick = Record<string, string | number | null>

// --- combos: only legs the user ticked or typed in ---
export type ManualRef = { player: string; stat: Stat; line: number; date: string; statz_slug?: string | null }
export type LegRef = { board_id?: string; slug?: string; manual?: ManualRef }
/** What the checker and the combo panel show for one leg (a board Leg or a resolved manual leg). */
export type PanelLeg = {
  player: string; team: string; opponent: string; stat: string; line: number; tip_off: string; game_date?: string
  p_adj: number | null; p_raw: number | null; ask: number | null; edge_adj: number | null; injury: string; flag_text: string
}
export type Picked = { key: string; ref: LegRef; leg: PanelLeg }
export type Check = { p_all: number | null; fair_multiplier: number | null; ev_per_dollar: number | null; same_game: string[]; missing_p: number }
export type ComboLeg = {
  leg_no: number; source: 'board' | 'manual'; player: string; team: string; opponent: string; stat: string; line: number
  game_date: string; ask: number | null; cost: number | null; p_raw: number | null; p_adj: number | null; edge_adj: number | null
  streak: number | null; injury: string; flags: string; status: string; actual: number | null; minutes: number | null
  note: string; settlement_px: number | null; lfmp: number | null
}
export type Combo = {
  combo_id: string; placed_at: string; cost: number; multiplier: number; status: string; payout: number | null
  pnl: number | null; note: string; legs: ComboLeg[]; p_all: number | null; fair_multiplier: number | null; same_game: string[]
}
export type ComboSummary = { won: number; lost: number; lfmp: number; review: number; pending: number; cost: number; payout: number; pnl: number; roi: number | null }
export type Source = 'all' | 'combo' | 'single'
export type Results = {
  paths: { combos: string; legs: string; single: string }
  summary: ComboSummary | null
  combos: Combo[]
  calibration: { p_adj: CalRow[]; p_raw: CalRow[] }
  source: Source
  single: { summary: { hits: number; misses: number; voids: number; pending: number; hit_rate: number | null; staked: number; pnl: number; pnl_per_dollar: number | null }; picks: Pick[] } | null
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
  min_hit_rate: number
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

const post = { method: 'POST' }
const json = (method: string, body: unknown) => ({ method, headers: { 'content-type': 'application/json' }, body: JSON.stringify(body) })
export const api = {
  config: () => call<Config>('/api/config'),
  defaultDate: () => call<{ date: string; error: string | null }>('/api/default-date'),
  newBoard: (date: string) =>
    call<BoardSummary>('/api/boards', { method: 'POST', headers: { 'content-type': 'application/json' }, body: JSON.stringify({ date }) }),
  legs: (id: string, p: Params) => call<LegsResponse>(`/api/boards/${id}/legs?${query(p)}`),
  leg: (id: string, slug: string, p: Params) => call<LegDetail>(`/api/boards/${id}/legs/${slug}?${query(p)}`),
  settle: () => call<{ settled: number; errors: Record<string, string> }>('/api/settle', post),
  results: (source: Source = 'all') => call<Results>(`/api/results?source=${source}`),
  manualLeg: (m: ManualRef) => call<PanelLeg>('/api/manual-leg', json('POST', m)),
  check: (legs: PanelLeg[], multiplier: number | null) => call<Check>('/api/check', json('POST', { legs, multiplier })),
  logCombo: (legs: LegRef[], cost: number, multiplier: number, note: string, p: Params) =>
    call<{ combo_id: string; message: string }>(`/api/combos?${query(p)}`, json('POST', { legs, cost, multiplier, note })),
  editCombo: (id: string, patch: { cost?: number; multiplier?: number; note?: string }) => call<{ ok: boolean }>(`/api/combos/${id}`, json('PATCH', patch)),
  deleteCombo: (id: string) => call<{ ok: boolean }>(`/api/combos/${id}`, { method: 'DELETE' }),
  removeComboLeg: (id: string, legNo: number) => call<{ ok: boolean }>(`/api/combos/${id}/legs/${legNo}`, { method: 'DELETE' }),
  addComboLeg: (id: string, ref: LegRef, p: Params) => call<{ ok: boolean }>(`/api/combos/${id}/legs?${query(p)}`, json('POST', ref)),
  setLfmp: (id: string, legNo: number, lfmp: number | null) => call<{ ok: boolean }>(`/api/combos/${id}/legs/${legNo}/lfmp`, json('PUT', { lfmp })),
}
