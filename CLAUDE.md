# Safe Parlay Indicator

A personal web app that finds NBA player props on Polymarket where the player is on a long
hit streak at that exact line, then ranks those single legs by edge (estimated probability
minus price). It is a research tool, not a bettor: it never places orders and never builds
combos.

Full spec: `docs/SPEC.md`. Build order and prompts: `docs/PROMPTS.md`.
Verified facts about the data sources: `docs/DATA_SOURCES.md` (created in prompt 1; keep it current).

## Hard rules

- **No combo/parlay builder.** The board is a ranked list of single legs; the user builds combos himself.
  Allowed: a pre-bet checker that evaluates only the legs he ticked, and a log of combos he already placed.
  Never suggest, rank or auto-select combos.
- **Read-only.** Never place, cancel or sign orders, and never call trading or portfolio endpoints.
- **API key: prefer none.** Use the Polymarket US public REST market-data API
  (`https://gateway.polymarket.us`, no key). Only if a needed endpoint turns out to require auth,
  load `POLYMARKET_KEY_ID` / `POLYMARKET_SECRET_KEY` from `.env` (gitignored, never logged, never
  committed) and use them for market-data reads only. Don't use the WebSocket stream — it needs a key
  and the app refreshes on demand anyway.
- **Fresh data on every page load,** plus a Refresh button. Cache only within a single refresh
  (for example, a player's game log fetched once per refresh), never across page loads.
- **Never fake data.** If a source fails, show the error in the UI and leave the row out or mark it.
  Never fall back to made-up, cached-from-yesterday or sample numbers in the live app.
  Saved fixtures are for tests only.
- **Price = best ask for YES** (what it would actually cost to buy), not the mid or last trade.
  Show the spread too.
- **Injury status is always shown** and is not a toggle: through the injury flag (red, with the
  greyed Out row) on the board, its popover, and the leg detail, not a board column.

## Data sources (verify in prompt 1 before relying on these)

- **Stats: Statz NBA** (statz.ai). It's an MCP server, free, no account. Its tools include `get_player_game_log`
  (last 1–30 games: MIN, PTS, REB, AST, 3PM, ...), `get_player`, `get_player_stat_leaders`,
  `get_games` (schedule, projected score, win probability), `get_player_projections`
  (PTS/REB/AST/3PM), `get_injuries`, `search`. There is **no streak tool**: streaks are computed here
  from game logs. Game logs are capped at 30 games and cover the
  current season only; DNP games are missing from them (not 0-minute rows). A streak of 30 means "30+".
  The football server is `https://statz.ai/mcp`. The NBA server is `https://statz.ai/nba/mcp` (verified in prompt 0; `nba.statz.ai/mcp` also
  works, `statz.ai/mcp/nba` is a 404). The app calls it at runtime with
  the official MCP Python client. Check statz.ai's terms allow that. If Statz can't be called from
  code, fall back to `nba_api` (stats.nba.com) and record the decision in `docs/DATA_SOURCES.md`.
- **Prices: Polymarket US** (polymarket.us — the user's venue, decided). Docs: docs.polymarket.us.
  Use only its **public market-data API** (no key). Its authenticated API is for trading and is not
  used. Do NOT use polymarket.com's Gamma/CLOB APIs — that's a different venue with different
  markets, prices and rules.
- **Settlement when a player doesn't play (Polymarket US, confirmed in docs/DATA_SOURCES.md):** if the
  player never takes the court, the market settles at "last fair market price" (LFMP) — roughly the
  pre-news price, not a win or loss. A player who checks in and leaves early is settled on the stats
  he recorded (official game book), so an early exit usually loses. NBA props settle on the first
  official game book; later stat corrections don't count. Parse `dnp_rule` from each market's own
  rules text (`description`) and show it in the UI.

## Stack

- Python 3.12, managed with `uv`.
- Web UI: **FastAPI** backend (`api.py`, JSON only, serves the built frontend) + **React / Vite /
  TypeScript / Tailwind** frontend in `web/`. One command: `uv run python api.py` (builds `web/` when
  its sources changed, then serves http://localhost:8000). The API only serves what the spi package
  computes; never put formulas, filters or settlement logic in `api.py` or the frontend.
- Visual style: dark sports-stats look (rounded charcoal cards, indigo underline tabs, white-pill
  segmented controls, coloured rating badges, green/red result squares). No third-party names, logos,
  team logos or player photos: teams are abbreviations on team-coloured badges.
- `httpx` for HTTP, `mcp` (official Python SDK) for Statz, `pydantic` for data models,
  `pytest` for tests, `pandas` for tables. Node 22 + npm for `web/`.

## Layout

```
src/spi/
  sources/polymarket.py   # fetch + normalize NBA player props -> Prop
  sources/statz.py        # MCP client wrapper -> GameLog, Injury, Game, Projection
  matching.py             # map Polymarket player names/teams to Statz players
  analytics.py            # streaks, comfort metrics, probability estimates, edge
  filters.py              # optional filters (minutes, back-to-back, blowout, projection)
  board.py                # build_board(date): fetch + match + analytics -> table (the only I/O glue)
  picks.py                # leg settlement from Statz box scores + old single-pick log (data/picks.csv)
  combos.py               # combo checker math, combo log (data/combos.csv + combo_legs.csv), combo settlement
  models.py               # pydantic models
  config.py               # tunable constants (prior strength, thresholds, defaults)
api.py                    # FastAPI: board / legs / leg detail / picks / results JSON + serves web/dist
web/src/                  # React UI: App.tsx (layout, data flow), board.tsx, detail.tsx, results.tsx, ui.tsx
tests/                    # pytest, with saved JSON fixtures in tests/fixtures/
data/*.csv                # picks.csv (old single picks), combos.csv, combo_legs.csv; gitignored
```

## Conventions

- Pure functions in `analytics.py` and `filters.py` take plain data and return plain data. No I/O.
- Every formula in `analytics.py` gets a unit test with numbers worked out by hand.
- Run `uv run pytest` before saying a step is done. Show the user a screenshot or the
  terminal output of the app running at the end of each UI step.
- Small commits, one per prompt step, with clear messages.
- When the facts in `docs/DATA_SOURCES.md` turn out wrong, fix that file first, then the code.
- Frontend dev loop: `uv run python api.py --no-build` in one shell, `npm --prefix web run dev` in another
  (Vite proxies /api). Restart `api.py` after changing Python code.
- Debug only: `SPI_DEBUG=polymarket_down,statz_down,started_game,out_player uv run python api.py`
  forces failure states through the real code paths (`board.SIMULATIONS`), with a banner. Off by default;
  never used to fill in data.
