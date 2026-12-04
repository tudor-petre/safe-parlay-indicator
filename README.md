# Safe Parlay Indicator

A personal research tool for NBA player props on **Polymarket US**. It finds props where the
player has hit that exact line in a long run of recent games, then ranks those single legs by
**edge**: estimated probability minus what the leg really costs (fill price + taker fee).

It never places orders, never needs a key and never builds combos. You pick the legs.

> **Research tool, not betting advice.** Streaks are not guarantees, and the edge estimate is
> unvalidated until enough logged picks have settled (see the Results tab). Polymarket US is
> available only in some locations and to users above a minimum age; check that you're allowed to
> use it before trading anything you see here.

## Quick start

Requirements: Python 3.12 with [uv](https://docs.astral.sh/uv/), and Node 22 with npm.

```
git clone https://github.com/tudor-petre/safe-parlay-indicator.git
cd safe-parlay-indicator
uv run python api.py      # then open http://localhost:8000
```

The first start runs `npm install` and `npm run build` in `web/` for you; later starts rebuild
only when `web/src` changed. If port 8000 is busy: `lsof -ti :8000 | xargs kill`.

```
uv run pytest             # 137 tests, no network needed
```

### Data sources (no accounts or keys)

| Source | Used for | Access |
|---|---|---|
| Polymarket US public market-data API | Props, best bid/ask, order books | Public, no key. Rate-limited to about 11 requests per burst, then a 10 s wait |
| Statz NBA MCP server (`https://statz.ai/nba/mcp`) | Game logs, injuries, games, win chances, projections | Free, no key |

**Statz terms:** Statz's terms don't mention the MCP endpoint and forbid "automated bots or
scripts". Written confirmation from Statz is pending. If you run this tool, you are responsible
for using Statz within its terms.

## How it's built

`api.py` (FastAPI) serves JSON from the `spi` package (`src/spi/`) and the built React app in
`web/` (Vite, TypeScript, Tailwind).

- Frontend work: `uv run python api.py --no-build` in one shell and `npm --prefix web run dev` in
  another (Vite proxies `/api`).
- After editing Python code (`api.py`, `src/spi/`), restart the server.
- Test fixtures in `tests/fixtures/` are saved sample responses used only by the tests. The app
  never reads them; it always fetches live data.
- Debug only: `SPI_DEBUG=polymarket_down,statz_down,started_game,out_player` forces those states
  (with a banner). `SPI_PICKS_PATH=/tmp/x.csv` points the pick log somewhere else.

### When data is fetched

- On page open, on **Refresh** and when you change the date. A refresh takes about 3 s; a slate of
  12+ games adds about 10 s for Polymarket's rate limit. Filters and Advanced settings re-score
  the same fetch.
- Pricing at your stake needs one order-book call per leg that passes the filters, so the first
  pricing after a refresh takes 10–20 s for about 10 legs (cached after).
- The default date is the next slate with games not yet started. Props appear about a day ahead;
  an empty slate offers the previous date.

## Layout

- **Featured** (left): the best leg on the slate by edge with current filters. Never an Out
  player, and only a leg with a verified price and a positive edge.
- **Games** (left): tip-off, teams, Statz projected score and win chance, day arrows. Click a game
  to show only its legs.
- **Board / Results / Skipped** tabs (right). Board has the All / PTS / REB / AST / 3PM pill, a
  collapsible Filters panel (min streak, max price, stake, ranking, optional filters, Advanced)
  and the table below.

## Board columns

| Column | Meaning |
|---|---|
| Player, Team vs Opp, Stat, Line | The leg: player records **at least** `Line` (e.g. 4+) of PTS / REB / AST / 3PM |
| Ask | Raw YES best ask on Polymarket US (the max-price filter uses this) |
| Fill | Average price to buy your stake (default $20, set in Filters), walking the order book from the best ask. `*` = thin: the whole book is worth less than the stake. Legs whose book couldn't be read are marked price unverified and ranked last |
| Fee | Taker fee per contract at the fill, θ·p·(1−p) per level, θ from your fee tier (default 0.11) |
| Edge adj (pp) | p_adj − (fill + fee), in percentage points. Default ranking |
| Edge raw (pp) | p_raw − (fill + fee) |
| STR (streak) | Consecutive most recent games played at or above the line, shown as H21. "30+" = all 30 games Statz returns |
| Last 10 | Last 10 games played: green H = at or above the line, red M = below (oldest left) |
| Hits/Games | Games at or above the line / games played this season (max 30) |
| p adj % | Hit rate shrunk toward a skeptical prior: (h + k·m′)/(n + k), m′ = min(0.80, h/n), k = 10 |
| Comfort | 0–100: average margin over the streak in standard deviations, 100·min(avg/std, 2)/2. Display only |
| Injury | Statz injury report (Healthy = not listed). Out players are greyed and moved to the bottom |
| Flags | minutes (unstable minutes), B2B (team played the day before), blowout (a side ≥ 80% to win), proj<line (Statz projection < line + 1), injury, team? (Polymarket and Statz disagree on his team). `name?` = no data to tell |

Click a row for the **leg detail** page:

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

**Results tab:** logged picks settle automatically on page load and on Refresh, from Statz box
scores once the game is final: hit / miss on the box score (an early exit counts), or
**void (LFMP)** if he never took the court (excluded from hit rate, P&L and calibration). It shows
the record, P&L per $1 staked, and calibration by p_raw and p_adj. The log is `data/picks.csv`
(gitignored).

**Skipped tab:** props with no Statz player match, Polymarket markets that couldn't be used (a
started game is one line), and any Statz call that failed.

## Known limitations

- **Edge is only as good as p.** p_adj is a simple shrinkage of the season hit rate. It ignores
  opponent, role changes and minutes. Judge it on the Results tab's calibration table after 50–100
  settled picks, not before.
- **Streaks are current-season only** and capped at 30 games (Statz's limit).
- **DNP count covers only the team's last 15 games.** Statz's team grid shows no further back.
- **Players with fewer than 5 of their team's last 15 games** are matched through Statz search,
  which misses accents and nicknames; they may show up as unmatched.
- **Prices are a snapshot** from the refresh; the detail page says if the ask has moved since.
- **Settlement can lag:** a pick stays pending until Statz has the box score, and a void needs the
  team grid to show the game, so games more than 15 team games back can't be voided.
- **Local, single-user only.** The pick log is one CSV file and there is no login. Hosting it for
  several people would need per-user accounts, a database for picks, scheduled cached refreshes
  instead of one fetch per visitor, and Statz's permission.
- Not tested on very large slates beyond the Polymarket rate-limit handling above.

## Docs

`docs/SPEC.md` (what and how), `docs/DATA_SOURCES.md` (verified facts about both sources),
`CLAUDE.md` (project rules).

## License

MIT. See `LICENSE`.
