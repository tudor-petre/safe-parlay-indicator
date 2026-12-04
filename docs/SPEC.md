# Spec — Safe Parlay Indicator v1

## Goal
Show, on one page, every NBA player prop currently listed on Polymarket where:
1. the player has hit **that exact line** in at least **15 consecutive games** (adjustable), and
2. the YES price (best ask) is **at or below 95¢** (adjustable),

ranked by **edge**, with enough context (streak comfort, injury status, optional filters) for the
user to pick legs himself.

Stats: points, rebounds, assists, threes (3PM). Points + rebounds + assists and other markets are
out of scope for v1, but keep the stat list in config so they can be added.

## Pipeline (each refresh)
1. **Props.** Fetch open NBA player-prop markets for one slate date (New York time) from
   **Polymarket US** (public market-data API, no key). **Default date = the next slate with games not
   yet started:** today if any of today's games hasn't tipped off, otherwise tomorrow. A date picker
   overrides it. If the chosen slate has no props listed yet (Polymarket lists them about a day
   ahead), the UI says so plainly and offers a button for the previous date. Markets of games that have already started are skipped (in-game prices aren't
   comparable to pre-game streaks). Order books (`/book`) are fetched only for legs that pass the
   filters (and for a leg that is opened), once per refresh, one call at a time honoring 429
   `Retry-After` (~11 calls per burst: right after a refresh, pricing can take 10–20 s).
   Normalize each to a `Prop`:
   `player_name, team, opponent, game_id, tip_off, stat (PTS|REB|AST|3PM), line (store the threshold as "value needed",
   i.e. >= 10 for "10+"; Polymarket US NBA props are all integer "N+" lines, field `line`), yes_best_ask,
   yes_best_bid, spread, market_url, rules_text, dnp_rule`. Size at each price comes only from
   `/book` (quantities are fractional, in 0.01 steps, and shown as such).
2. **Match** each prop to a Statz player (name + team; handle accents/suffixes like "Jr.", "Vidović").
   Unmatched props are listed in a collapsible "Unmatched" section, not silently dropped. Props
   where the player's team on Polymarket differs from his current team on Statz are flagged
   (trade, or a different player with the same name).
3. **Stats.** For each matched player (deduplicate), fetch the last 30 games' log once per refresh.
   Fetch injuries only for the teams playing in the fetched games (one call per team), and today's
   games/win probabilities and Statz projections once per refresh. Every Statz call lives in
   `sources/statz.py`, so a swap to `nba_api` touches only that file.
4. **Analytics** per prop (below).
5. **Filter + rank + render.**

## Per-prop metrics

Let the player's games, newest first, be `x_1..x_n` (n ≤ 30) for the prop's stat, and `T` the
value needed (e.g. 10 for "10+").

**Games played only.** DNP games don't break or extend a streak. Statz game logs already leave them
out (they are missing, not 0-minute rows); also skip any 0-minute row defensively. Show "DNPs in
window", counted from Statz's team game-by-game grid over the team's last 15 games. It is a display
column only: it does not feed streaks, probabilities, edge or filters.
Game logs are current-season only, so `n` = games played this season (max 30).

- **Streak length** `s`: number of consecutive most-recent games with `x_i >= T`. If `s == n == 30`,
  display "30+".
- **Window hit rate** `h/n`: games in the window with `x_i >= T`, over games played.

**Probability estimates — show both, user picks which drives ranking (default: adjusted):**
- **Raw (user's way):** the hit rate over the active streak. Every qualifying prop is on an active
  streak, so `p_raw = 1.0` (100%) and `edge_raw = 1 - cost`. Show the window hit rate `h/n` next to it.
- **Adjusted (Claude's way):** Beta-binomial over the whole window, shrunk toward a capped prior:
  `p_adj = (h + a) / (n + a + b)` with `a = k * m`, `b = k * (1 - m)`, and
  `m = min(m_config, h / n)`, so the prior can only pull `p_adj` down, never up.
  Defaults: `m_config = 0.80`, prior weight `k = 10` games (both in config). The prior is
  deliberately skeptical, because selecting players for being on a streak favors lucky runs.
  Examples: 15/15 → m = 0.80 → (15 + 8) / (15 + 10) = 0.92; 28/30 → m = 0.80 → (28 + 8) / (30 + 10)
  = 0.90; 9/22 → m = 9/22 → p_adj = 9/22 = 0.409 (the cap stops the prior inflating low hit rates).
  No games played (`n = 0`) → no `p_adj` and no `edge_adj`.
  Keep `k` and `m` in `config.py` and expose them in an "Advanced" expander in the UI.

**Stake fill:** a stake in dollars per leg (`config.STAKE`, default $20, editable in the UI). For each
leg that passes the filters, walk its YES ask book from the cheapest level, buying
`min(qty, (stake − spent) / price)` contracts at each price until the stake is spent:
`fill_price = spent / contracts`. A dust best ask (e.g. 0.01 contract at 0.82) barely moves the fill.
If the whole book is worth less than the stake, the leg is **thin**: priced at what it can fill, and
flagged "thin: $X of $stake". A book with no asks leaves the leg unpriced (no edge, ranked last); a book
that couldn't be fetched keeps best-ask numbers for reference, is flagged "price unverified" and ranks below
every priced leg. Featured shows the top leg that is not Out, has a verified price and a positive edge;
if none, "No positive-edge leg on this slate".

Order books are read in the background, one refresh at a time, best legs first (by edge at the quoted
ask), and the board shows each leg as soon as its book is read ("Pricing 6 / 10 legs"). Every /book
request has a 5 s timeout and at most 3 retries; a 429 pauses all requests for its Retry-After (capped
at 10 s). A pricing run is capped at 60 s, and a refresh nobody is watching any more (a newer refresh,
a closed tab) stops pricing after 4 s. Any book not read in time is "price unverified"; one bad leg
never holds up the board. Featured is picked once every leg is priced.
**Fee:** Polymarket US taker fee `theta * p * (1 - p)` per contract, charged per fill at each level's
price, on top of the stake; shown per contract (total fee / contracts) (docs.polymarket.us/fees).
`theta` comes from the user's fee tier in `config.py` (default: entry tier 1, `theta = 0.11`; tiers 2–4 =
0.10 / 0.09 / 0.0695, API traders 0.0695). Exchange rounding is per order to the nearest cent, so the
fee is shown unrounded. Contract amounts aren't rounded to the 0.01 step.
**Cost:** `cost = fill_price + fee` (per contract).

**Edge:** `edge = p - cost` for each estimate (`edge_raw`, `edge_adj`). Show in percentage points.
Default sort: `edge_adj` descending, after fills. The raw best ask stays its own column, and the
max-price filter applies to it alone (the price shown on Polymarket); edge uses the fill + fee. A
logged pick stores that cost.

**Streak comfort:**
- `min_in_streak` and `min_margin = min_in_streak - T`
- `avg_margin = mean(x_i - T)` over the streak
- `std` of `x_i` over the window
- `near_misses`: games in the streak with `x_i - T <= 1` (points: `<= 2`); configurable per stat
- `comfort_score` (0–100) `= 100 * min(avg_margin / std, 2) / 2`: average margin over the streak in
  window standard deviations, clipped to 0–2. With `std = 0`: 100 if `avg_margin > 0`, else 0.
  (Not `min_margin`: lines are whole-number ladders, so the streak's worst game often lands exactly
  on the line and a min-based score would almost always be 0.) A display aid, not used in edge.

**Context columns (always shown):**
- **Injury status** (from Statz injury report, fetched per team): Healthy (not listed) / Probable /
  Questionable / Day-To-Day / Doubtful / Out (show any other status verbatim),
  with the note in its own column and in the detail panel (the table has no per-cell hover).
  Always visible, never a toggle. Out → row greyed and moved to bottom.
- Settlement if player doesn't play (`dnp_rule`).
- Statz projection for the stat (PTS/REB/AST/3PM) and `projection - T`.

## Filters (toggles, default off unless noted; thresholds editable)
- **Min streak** slider (default 15), **max price** slider (default 0.95). Always on.
- **Stats** multiselect (PTS, REB, AST, 3PM).
- **Minutes stability:** hide if last-5 avg minutes < 0.85 × window avg minutes, or std of minutes > 6.
- **Back-to-back:** flag/hide players whose team played the day before the slate date (any game Statz
  lists for that date unless postponed/cancelled; Statz shows in-progress games as "scheduled").
- **Blowout risk:** flag/hide if either side's Statz win probability ≥ 80%.
- **Projection check:** hide if Statz projection < `T` + 1 (PTS/REB/AST/3PM).
- **Hide injury-listed players** (statuses editable, default Questionable / Day-To-Day / Doubtful / Out;
  the injury status column itself stays visible).
- **One leg per game** (display grouping only; does not build combos): highlight the best-edge leg
  per game, among the legs currently shown.

Every flag is computed and shown in the Flags column whether or not its filter is on; the toggle only
hides flagged legs. A flag that can't be computed (no Statz projection, schedule call failed) shows
as `name?` and never hides a leg.

## UI
- Header: last refreshed time (New York), **Refresh** button, source status pills
  (Polymarket ✓/✗, Statz ✓/✗) with error text if a source failed. Slate date picker (default above).
- Skipped markets in a collapsible "Skipped" section with their reasons; "game already started" rows
  are grouped into one line per game.
- Left column: **Featured** card (best non-Out leg on the slate by the ranking edge, current filters)
  and a **Games** card (tip-off or status, teams, Statz projected score and win %, day arrows);
  clicking a game filters the board to it.
- Right column: underline tabs **Board / Results / Skipped**. Board has a pill toggle
  All / PTS / REB / AST / 3PM, a collapsible **Filters** panel (always-on and optional filters,
  "Advanced": k, m, near-miss tolerances, fee tier) and a ranked table: rank, player + team badge
  (team vs opp, tip-off), leg, best ask, fill for the stake (* = thin), fee, edge (adj) as a coloured
  badge, edge (raw), streak (H21),
  last 10 games as hit/miss squares, hits/games, comfort, injury, flags. Out rows greyed at the bottom.
- Row click → **leg detail**: header (player, matchup, line, edge, tip-off, injury and note, DNP rule,
  market link, Log pick), price (best ask, bid, fill for the stake, fee, cost, thin or book warnings),
  order depth from `/book`, a chart of
  the stat minus the line per game, every leg number (p, edges, margins, near misses, DNPs, projection,
  std, team check), a box score of his games this season with the prop's column highlighted and hit
  cells green, and the market rules.
- Data loads on page open; a loading state while fetching; per-player errors don't break the page;
  a failed source shows its error in every card instead of "nothing passes the filters"

## Pick log (v1.1)
- **Log pick** (detail panel of the selected row; a table can't hold buttons) appends to
  `data/picks.csv` (gitignored): timestamp, prop and game id, the price actually paid
  (`cost = ask + fee`, plus ask and fee), p_raw, p_adj, both edges, comfort, streak, hits/games,
  flags, injury status, all as of that moment. The same market can't be logged twice.
- **Settlement** runs automatically on page load and on Refresh for every pending pick whose game has
  tipped off, from Statz:
  - game not final → pending;
  - player's log has the game → hit if stat ≥ line, else miss, on that box score (an early exit is a
    normal hit/miss); P&L per contract: hit `1 − cost`, miss `−cost`;
  - no log row and the team's game grid has the game with no minutes for him → **void (LFMP)**: he
    never took the court, the market settles at the last fair market price, P&L recorded as 0 (≈ refund
    at the pre-news price); voids are excluded from hit rate, P&L per $1 and calibration;
  - anything else (box score not in Statz yet, a Statz call failed) → stays pending; never guessed.
- **Results tab:** record (hit–miss, voids, pending), hit rate, staked, P&L and P&L per $1 staked
  (one contract per pick), and calibration buckets by both p_raw and p_adj (<80, 80–85, 85–90,
  90–95, 95–100 %): predicted vs actual hit rate and count per bucket.

## Out of scope
- Building or pricing combos. Placing trades. Storing any keys. Sports other than NBA.
