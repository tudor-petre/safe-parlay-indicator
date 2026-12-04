# Claude Code prompts — run in order

Paste one prompt per step. Wait for it to finish, check the result, then go to the next.
Each prompt is written to stand alone; Claude Code also reads `CLAUDE.md` and `docs/SPEC.md`.
Tip: start each step with Plan Mode (Shift+Tab) and approve the plan before it writes code.

---

## 0 — Setup check

```
Read CLAUDE.md and docs/SPEC.md. Don't write app code yet.
1. Set up the project with uv (Python 3.12): pyproject.toml with httpx, mcp, pydantic, pandas,
   streamlit, pytest, plus the src/spi package layout from CLAUDE.md with empty modules.
   Init git and make the first commit.
2. Check the Statz NBA MCP server is reachable from .mcp.json (run /mcp). If the URL in .mcp.json
   is wrong, find the right one (statz.ai's site, its /ai page) and fix .mcp.json.
3. Confirm you can reach the Polymarket US public market-data API (https://gateway.polymarket.us,
   see docs.polymarket.us) with one unauthenticated request. If it's refused, tell me and I'll put
   my key in .env (see .env.example); use it for reads only.
Summarize what's set up and anything that failed.
```

## 1 — Data source spike (no app code)

```
Goal: verify every data assumption before building. Write findings to docs/DATA_SOURCES.md.
Do not write app code in this step; small throwaway scripts in scripts/spike/ are fine.

Polymarket US (not polymarket.com):
- Find from docs.polymarket.us how to list today's open NBA player-prop markets with the public
  (no-key) market-data API. Identify how a market says which player, stat, line and game it is.
- Get the order book or best bid/ask for YES on one prop.
- Pull the rules text of a points, rebounds, assists and threes prop. Quote exactly what happens
  if the player doesn't play and if he leaves early.
- Save 3–5 real responses to tests/fixtures/polymarket/.

Statz NBA:
- Call it from Python with the official mcp client (streamable HTTP). List its tools and their
  input schemas.
- Call get_player_game_log (limit 30) for 2 players, get_injuries, get_games for today,
  get_player_projections. Check whether results come back as structured JSON or only text, and
  how DNP games appear (0 minutes? missing?).
- Check statz.ai's terms for programmatic use. If calling it from code isn't workable or allowed,
  test nba_api as a fallback and say which you recommend.
- Save responses to tests/fixtures/statz/.

In DATA_SOURCES.md: endpoints, request examples, field mappings to the Prop and GameLog models in
SPEC.md, rate limits, DNP settlement rule (quoted), anything that contradicts CLAUDE.md or SPEC.md.
Then update CLAUDE.md/SPEC.md where they were wrong and tell me what changed.
```

## 2 — Polymarket client

```
Build src/spi/sources/polymarket.py per docs/DATA_SOURCES.md and the Prop model in SPEC.md.
- fetch_nba_props(date) -> list[Prop], covering PTS, REB, AST, 3PM. Normalize lines to
  "value needed" (10+ -> 10, over 9.5 -> 10).
- Price = YES best ask; also bid and spread. Include market_url, rules_text, dnp_rule.
- Markets it can't parse go into a returned list of skipped items with a reason, never silently dropped.
- Tests in tests/test_polymarket.py using the saved fixtures (no network in tests).
Run pytest, then run it live once for today and print a summary table (count by stat, 5 sample rows).
```

## 3 — Statz client + player matching

```
Build src/spi/sources/statz.py (MCP client wrapper) and src/spi/matching.py.
- get_game_log(player, limit=30), get_injuries(), get_games(date), get_projections(date).
  One MCP session per refresh; dedupe players; run player fetches concurrently with a sensible
  limit; per-player errors are returned, not raised.
- Mark DNP games (0 minutes) per DATA_SOURCES.md.
- matching.py: map each Prop to a Statz player by name + team. Handle accents (Vidović), suffixes
  (Jr., III), nicknames. Return unmatched props with the reason.
- Tests with fixtures, including tricky names.
Run pytest, then run live: fetch today's props, match them, and print match rate + any unmatched.
```

## 4 — Analytics engine

```
Build src/spi/analytics.py and src/spi/config.py exactly per the "Per-prop metrics" section of
docs/SPEC.md: streak length (DNPs skipped, "30+" cap), window hit rate, p_raw, p_adj (Beta prior,
k and m from config), edge_raw, edge_adj, min_margin, avg_margin, std, near_misses, comfort_score.
Pure functions, no I/O.
Tests in tests/test_analytics.py with hand-worked numbers, including: 15/15 -> p_adj 0.92;
28/30 -> 0.90; a DNP in the middle of a streak; streak broken by exactly T-1; a 30/30 streak.
Then wire it end to end in a function build_board(date) -> DataFrame and print today's top 15 by edge_adj.
```

## 5 — UI

```
Build app.py (Streamlit) per the "UI" section of docs/SPEC.md.
- Loads fresh data on page open and on the Refresh button (no caching across loads).
- Header: last refreshed time (New York), source status with error messages.
- Sidebar: min streak slider (default 15), max price slider (default 0.95), stat multiselect,
  "rank by" (edge_adj / edge_raw), Advanced expander for k, m, near-miss tolerances.
- Table with the columns in SPEC.md; injury status always visible; Out rows greyed at the bottom.
- Row select -> detail panel: last-30-games bar chart with the line, minutes chart, rules text.
- Unmatched/skipped props in a collapsible section.
Run it, open it, and show me a screenshot. Fix anything that looks broken before finishing.
```

## 6 — Optional filters

```
Build src/spi/filters.py and add toggles to the sidebar per the "Filters" section of docs/SPEC.md:
minutes stability, back-to-back, blowout risk (Statz win probability >= 80%), projection check,
hide questionable/doubtful/out (the injury column stays visible regardless), and best-leg-per-game
highlight (display only — no combos). Each filter: toggle + editable threshold, and a Flags column
showing which flags apply even when the filter is off. Tests for each filter. Screenshot when done.
```

## 7 — Pick log + calibration

```
Add the pick log per "Pick log" in docs/SPEC.md: a "Log pick" action per row writing to
data/picks.csv (gitignored), and a Results tab that settles logged picks from Statz game logs after
games finish (respect the venue's DNP rule from DATA_SOURCES.md) and shows calibration buckets and
P&L per $1. Tests for settlement logic including DNP and early-exit cases.
```

## 8 — Review

```
Review the whole project against CLAUDE.md and docs/SPEC.md. Check:
- No combo builder, no order placement, no keys stored anywhere.
- Price used everywhere is YES best ask.
- Every formula matches SPEC.md and has a test.
- A failing source shows an error instead of fake data.
Run the full test suite and the app once more. List anything that doesn't match the spec and fix it.
Then write a short README.md: how to run, what each column means, known limitations.
```
