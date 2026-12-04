# Safe Parlay Indicator

A personal research tool. It lists NBA player props on **Polymarket US** where the player has hit
that exact line in a long run of recent games, and ranks those single legs by edge: estimated
probability minus what the leg really costs (best ask + taker fee). It never places orders, never
uses a key and never builds combos; you pick the legs.

Research tool, not betting advice. Stats via Statz NBA; market data via Polymarket US public API.

## Run it

```
uv run python api.py     # builds the web UI if needed, then serves http://localhost:8000
uv run pytest            # 137 tests, no network
```

Needs Python 3.12 with [uv](https://docs.astral.sh/uv/) and Node 22 with npm. The first start runs
`npm install` and `npm run build` in `web/`; later starts rebuild only when `web/src` changed.
No API key: prices come from Polymarket US's public market-data API, stats from the free Statz NBA
MCP server (`https://statz.ai/nba/mcp`).

How it's built: `api.py` (FastAPI) serves JSON from the `spi` package and the built React app in
`web/` (Vite, TypeScript, Tailwind). Frontend work: `uv run python api.py --no-build` in one shell
and `npm --prefix web run dev` in another (Vite proxies `/api`).

- Data is fetched on page open, on **Refresh** and when you change the date (a refresh takes ~3 s;
  a slate of 12+ games adds a ~10 s wait for Polymarket's rate limit). Filters and the Advanced
  settings re-score that same fetch.
- The default date is the next slate with games not yet started. Props appear about a day ahead;
  an empty slate offers the previous date.
- After editing Python code (`api.py`, `src/spi/`), restart the server.
- Debug only: `SPI_DEBUG=polymarket_down,statz_down,started_game,out_player` forces those states
  (with a banner). `SPI_PICKS_PATH=/tmp/x.csv` points the pick log somewhere else.

## Layout

- **Featured** (left): the best leg on the slate by edge with current filters (never an Out player).
- **Games** (left): tip-off, teams, Statz projected score and win chance, day arrows. Click a game
  to show only its legs.
- **Board / Results / Skipped** tabs (right). Board has the All / PTS / REB / AST / 3PM pill, a
  collapsible Filters panel (min streak, max price, ranking, optional filters, Advanced) and the
  table below.

## Board columns

| Column | Meaning |
|---|---|
| Player, Team vs Opp, Stat, Line | The leg: player records **at least** `Line` (e.g. 4+) of PTS / REB / AST / 3PM |
| Ask | Raw YES best ask on Polymarket US (the max-price filter uses this) |
| Fill | Average price to buy your stake (default $20, set in Filters), walking the order book from the best ask. `*` = thin: the whole book is worth less than the stake |
| Fee | Taker fee per contract at the fill, θ·p·(1−p) per level, θ from your fee tier (default 0.11) |
| Edge adj (pp) | p_adj − (fill + fee), percentage points. Default ranking |
| Edge raw (pp) | p_raw − (fill + fee) |
| STR (streak) | Consecutive most recent games (played) at or above the line, shown as H21. "30+" = all 30 games Statz returns |
| Last 10 | His last 10 games played: green H = at or above the line, red M = below (oldest left) |
| Hits/Games | Games at or above the line / games played this season (max 30) |
| p adj % | Hit rate shrunk toward a skeptical prior: (h + k·m′)/(n + k), m′ = min(0.80, h/n), k = 10 |
| Comfort | 0–100: average margin over the streak in standard deviations, 100·min(avg/std, 2)/2. Display only |
| Injury | Statz injury report (Healthy = not listed). Out players are greyed and moved to the bottom |
| Flags | minutes (unstable minutes), B2B (team played the day before), blowout (a side ≥ 80% to win), proj<line (Statz projection < line + 1), injury, team? (Polymarket and Statz disagree on his team). `name?` = no data to tell |

Click a row for the **leg detail** page, which also shows:

| Item | Meaning |
|---|---|
| Price (YES) | Best ask, bid, fill for the stake, fee, cost (fill + fee), and a warning if thin or the book failed |
| Order depth | Live YES order book: contracts offered at each ask, and bids |
| Stat vs the line | Chart of (stat − line) per game played: green above the line, purple below |
| p raw | Hit rate over the active streak, so 100% for every streak leg |
| Min / avg margin | Worst and average (stat − line) over the streak |
| Near misses | Streak games within 2 (PTS) or 1 (others) of the line |
| DNPs (last 15) | Games he missed out of his team's last 15. Display only |
| Projection | Statz model projection for the stat, and its distance from the line |
| If he doesn't play | LFMP = settles at the last fair market price (≈ refund at the pre-news price) |
| Box score | Every game he played this season; the prop's column highlighted, hits green, misses red |
| LOG PICK | Saves the leg as it is now to the pick log |

**Results tab:** logged picks settle automatically on page load and on Refresh, from Statz box scores once the game is final:
hit / miss on the box score (an early exit counts), or **void (LFMP)** if he never took the court
(excluded from hit rate, P&L and calibration). It shows the record, P&L per $1 staked and
calibration by p_raw and p_adj. The log is `data/picks.csv` (gitignored).

**Skipped tab:** props with no Statz player match, Polymarket markets that couldn't be used (a
started game is one line), and any Statz call that failed.

## Known limitations

- **Edge is only as good as p.** p_adj is a simple shrinkage of the season hit rate. It ignores
  opponent, role changes and minutes. Use the calibration table on the Results tab to check it.
- **Streaks are current-season only** and capped at 30 games (Statz's limit).
- **DNP count covers only the team's last 15 games.** Statz's team grid shows no further back.
- **Players with fewer than 5 of their team's last 15 games** are matched through Statz search,
  which misses accents and nicknames; they may show up as unmatched.
- **Prices are a snapshot** from the refresh; the detail panel says if the ask has moved since.
- **Pricing at your stake is slow right after a refresh**: one order-book call per leg that passes
  the filters, and Polymarket allows about 11 calls per burst (10–20 s for ~10 legs; cached after).
- **Settlement can lag:** a pick stays pending until Statz has the box score, and a void needs the
  team grid to show the game, so games more than 15 team games back can't be voided.
- **Statz terms** don't mention the MCP endpoint and forbid "automated bots or scripts"; written
  confirmation from Statz is pending.
- Polymarket US rate-limits the public API at about 11 requests per burst (then a 10 s wait).

Docs: `docs/SPEC.md` (what and how), `docs/DATA_SOURCES.md` (verified facts about both sources),
`CLAUDE.md` (project rules).
