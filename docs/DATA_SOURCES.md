# Data sources — verified facts

Verified live on 2026-12-03 (prompt 1). Fixtures in `tests/fixtures/polymarket/` are real responses
from that day (the event is trimmed to a few markets), with the six players renamed to the invented
Statz names (names, headshot slugs and the player codes in market slugs). `tests/fixtures/statz/` is **synthetic**: the
same JSON structure and keys as real Statz responses, but invented players, box scores, final scores,
projections, win chances and injury notes (Statz's terms don't allow redistributing its data). Dates,
matchups, team abbreviations and game ids are kept so the fixtures line up with the Polymarket ones.
The Statz examples below are synthetic too. Generator: `scripts/synth_statz.py` (reads real responses
from `scripts/spike/out/`, which the spike script writes and git ignores). Spike scripts: `scripts/spike/` (gitignored).

---

## Polymarket US — public market-data API

- Base URL `https://gateway.polymarket.us`. **No key needed**: every call below worked
  unauthenticated. `api.polymarket.us` is the authenticated trading API; we never call it.
- Docs: https://docs.polymarket.us (index: `/llms.txt`; every page has a `.md` version).
- Rate limit: the docs only state limits for the authenticated Retail API (25 req/s per IP).
  **Measured on the gateway (2026-12-04): about 11 requests in a ~3 s burst, shared across endpoints,
  then `429` with `Retry-After: 10`** (seconds). So: honor `Retry-After` on every 429, and keep calls
  few. A refresh is 1 league call + 1 per game; a 12+ game slate will hit one 10 s wait. Per-market
  `/book` calls are only made for the one leg opened in the UI (its order depth), not for every row.

### Listing today's NBA player props (2 steps)

1. `GET /v2/leagues/nba/events?limit=50` → `{events: [...], league: {...}}`, upcoming games
   sorted by start time. **This listing only contains the moneyline market** for each event.
   Event fields used: `slug` (e.g. `nba-phi-atl-2026-12-04`, the date is the ET game date),
   `startTime` (UTC tip-off), `active`, `closed`. Filter to today's ET date (and tomorrow's if
   wanted) by `startTime` converted to America/New_York.
2. `GET /v1/events/slug/{event_slug}` → `{event: {...}}` with **all** markets of the game
   (~580 for a full slate game, ~2.8 MB). Player props are markets with
   `sportsMarketTypeV2 == "SPORTS_MARKET_TYPE_PROP"` and `sportsMarketType` in:

   | `sportsMarketType`              | slug token | our stat | `metadata.statLabel` |
   |---------------------------------|-----------|----------|----------------------|
   | `basketball_player_points`      | `pts`     | PTS      | `Pts`                |
   | `basketball_player_rebounds`    | `reb`     | REB      | `Reb`                |
   | `basketball_player_assists`     | `ast`     | AST      | `Ast`                |
   | `basketball_player_threes`      | `3pm`     | 3PM      | `3PM`                |

   Also present, out of scope for v1: `basketball_player_points_rebounds_assists`, `_steals`,
   `_blocks`, `_double_double`, `_triple_double`.

**Props are listed about a day ahead.** On 2026-12-03 the Dec 4 games had full prop ladders, while
Dec 6 games still had only the moneyline.

The `GET /v1/markets` filter (`sportsMarketTypes=SPORTS_MARKET_TYPE_PROP`, `gameId`) exists but
was not needed; the per-event call is simpler.

### How a prop market identifies itself

Example market (`event.markets[i]`), Dorian Pike 10+ points (player renamed, as in the fixture):

```json
{
  "slug": "astatc-nba-phi-atl-2026-12-04-pts-dorpik-gte10",
  "question": "Will Dorian Pike record at least 10 points in PHI 76ers vs. ATL Hawks?",
  "title": "Dorian Pike 10+ points",
  "sportsMarketType": "basketball_player_points",
  "line": 10,
  "metadata": {"lineLabel": "10+", "playerAbbreviation": "dorpik", "playerId": 1078,
               "playerName": "Dorian Pike", "statLabel": "Pts", "teamId": 25},
  "gameStartTime": "2026-12-05T00:00:00Z",
  "bestAskQuote": {"value": "0.9800", "currency": "USD"},
  "bestBidQuote": {"value": "0.8800", "currency": "USD"},
  "active": true, "closed": false, "status": "MARKET_STATUS_OPEN",
  "orderPriceMinTickSize": 0.01, "feeCoefficient": 0.11,
  "description": "<rules text, see below>",
  "marketSides": [{"description": "Yes", "long": true, "team": {"abbreviation": "atl", ...}}, {"description": "No", ...}]
}
```

- **Lines are "N or more", always integers.** `line` is already the "value needed" (`>= line`).
  All 184 PTS/REB/AST/3PM props in the sampled game were integers; no `.5` "over" lines exist.
  Each player has a ladder per stat, e.g. REB 2, 4, 6, … 18 (step 2 for REB/AST; PTS in 5s).
- **Player:** `metadata.playerName` (plain name, e.g. "Dorian Pike"); `metadata.playerId` is a
  Polymarket id, not usable with Statz.
- **Player's team:** `marketSides[].team.abbreviation` (lowercase) — the team object on the side is
  the player's team (verified on the Dec 4 slate for ATL and PHI players). `metadata.teamId` is the
  same team's Polymarket id.
- **Opponent / game:** the other team of the event (`event.teams[]`, 2 entries) and `event.slug`.
  The event title is "AWAY vs. HOME" ("PHI 76ers vs. ATL Hawks" = PHI at ATL; league
  `ordering: "away"`), and the event slug is `nba-{away}-{home}-{date}`.
- **Team abbreviations differ from Statz/NBA** for 5 teams: Polymarket `gs, no, ny, pho, sa` =
  Statz `GSW, NOP, NYK, PHX, SAS`. Everything else is the same letters, lowercase.
- Market URL for the UI: not in the payload. The site's own NBA page links each game as
  **`https://polymarket.us/sports/nba/{event_slug}`** (props are listed on the game page; no
  per-market deep link found). `/event/{slug}` returns 200 for any slug, so it proves nothing.

### Price (best ask for YES)

- `GET /v1/markets/{market_slug}/bbo` → `marketData.bestAsk.value` = **YES best ask** (cost to buy
  YES), `bestBid.value` = YES best bid, `currentPx` = mid-ish display price (not used),
  `askShares`/`bidShares` = **total size on that whole side of the book, rounded** — NOT the size
  at the best price (verified 2026-12-04 on a PHI guard's AST 4+ market: `askShares` "60000" = 60,298.01 summed over 15
  ask levels, while the 0.82 best ask held 0.01; fixture: "15" = 7 + 8 over two levels). `askDepth` =
  number of levels. `lastTradePx` (often null), `sharesTraded`, `state`. Not used by the app. `longQuote` equals `bestAsk`; `shortQuote` (= 1 − bestBid) is the cost of NO.
- `GET /v1/markets/{market_slug}/book` → `marketData.bids[]` / `offers[]` with `px.value`, `qty`.
  This is the only source for size at a price. **Quantities are fractional** (`"0.0100"`; contracts
  trade in 0.01 steps): a best ask can be dust, e.g. 0.01 contract at 0.82 with the next level, the
  first whole contract, at 0.84. `bestAskQuote` / `bestAsk` report that dust level as the ask.
- **The event payload already carries `bestAskQuote` / `bestBidQuote`** for every market. Checked
  12 random props against `/bbo` a moment later: 12/12 identical. So one event call per game gives
  prices for all props; `/bbo` is only needed for a re-check. Prices are decimal strings.
- A missing `bestAskQuote` means nobody is selling YES: there's no price, so the row is left out
  (never fall back to the mid). Seen: 0/184 missing asks, 3/184 missing bids.
- Careful: `marketSides[].price` and `outcomePrices` are **not** ask prices (the YES side `price`
  is the bid, its `quote` is the ask). Use `bestAskQuote` / `bestAsk` only.
- **No size at the best ask in the listing** (checked again 2026-12-06): the event payload has only
  `bestAskQuote` / `bestBidQuote` values, and `/bbo` `askShares` is the whole side. So a dust best ask
  can't be flagged without a `/book` call per market; the app doesn't make those (no stake, no fills).
- **Settled market price:** `/v1/markets/{slug}/bbo` → `marketData.settlementPx.value` after settlement
  (seen `"1.0000"` on a hit, 2026-12-04 Maxey AST 4+). Not yet seen on a void (LFMP) market, so it is
  only shown as a suggestion for a void leg's LFMP, never applied automatically.
- **Fees:** taker fee = `Θ × contracts × p × (1 − p)`. `feeCoefficient` on the market is 0.11
  (app tier 1, < $10k 30-day volume; API traders 0.0695). At p = 0.90 that is ~1.0¢ per contract,
  i.e. buying at 0.90 really costs ~0.91. Fees and rebates are rounded per order to the nearest
  $0.01 (banker's rounding). The app uses the user's tier from `config.py` (default tier 1, 0.11),
  not `feeCoefficient`, and edge = p − (ask + fee); see SPEC.md.

### Rules text and DNP settlement (quoted)

Every PTS/REB/AST/3PM prop's `description` has the same template (store it as `rules_text`):

> This market will settle to Yes if Dorian Pike records 10 or more points in the PHI 76ers vs ATL
> Hawks professional basketball game scheduled for December 4, 2026 at 7:00PM ET (as of the listing
> of the event's first instrument). Overtime is included if played. **The listed player must
> participate in the game by taking the court for any amount of playing time; otherwise, the market
> will settle to the last fair market price.** The market will settle based on the first official
> game book released after the conclusion of the game. For purposes of this market, stat
> corrections enforced after settlement will not count. If the game is delayed, postponed,
> suspended or otherwise rescheduled to a date and time not within 48 hours of the originally
> scheduled date and time, the market will settle to the last fair market price. Outcome sourced
> from the relevant governing body.

Stat wording per type: "points", "total rebounds", "assists", "three-point field goals made".

- **Doesn't play:** settles at **last fair market price** (LFMP). Sports FAQ: "If the player doesn't
  participate at all, the Contract settles at LFMP." LFMP doc: the price "reflects what the market
  was worth just before the event that triggered LFMP first became known", from the market's own
  trading and other platforms' prices. Trades after the news don't move it.
- **Leaves early:** the market text doesn't mention it; any court time counts as participating.
  Sports FAQ, "Player leaves the game early": "Stats accumulated up to that point count per the
  official box score. If the threshold was already crossed, the Contract settles at $1.00. If it
  can no longer be met, it settles at $0.00."
- **Stat corrections:** FAQ: "NBA player prop Contracts settle on the first official game book the
  NBA releases after the game concludes. Stat corrections the NBA makes after that game book is
  released do not affect settlement." (games on or after 2026-11-16.)
- **Combos** (docs.polymarket.us/faqs/combos-faqs, read 2026-12-06): payout = the full potential payout
  × the value of every leg: a leg that resolves your way = $1.00, against you = $0.00, a leg that cannot
  resolve (e.g. a player who doesn't play) = its last fair market price. A void leg is not removed and
  the combo is not refunded: one miss → $0; all others hit → payout × LFMP.
- `dnp_rule` to store per prop: parse the sentence "…must participate … otherwise, the market will
  settle to the last fair market price" → `"LFMP"`; anything else → keep the raw sentence and flag.

### Field mapping → `Prop` (SPEC.md)

| Prop field      | Source                                                                  |
|-----------------|-------------------------------------------------------------------------|
| `player_name`   | `market.metadata.playerName`                                            |
| `team`          | `market.marketSides[0].team.abbreviation` → upper, map gs/no/ny/pho/sa  |
| `opponent`      | the other of `event.teams[].abbreviation` (same mapping)                |
| `game_id`       | `event.slug` (also `event.gameId`, `event.sportradarGameId`)            |
| `tip_off`       | `market.gameStartTime` (UTC) = `event.startTime`                        |
| `stat`          | `market.sportsMarketType` (table above)                                 |
| `line`          | `market.line` (already "value needed", `>=`)                            |
| `yes_best_ask`  | `market.bestAskQuote.value` (or `/bbo` `bestAsk.value`)                 |
| `yes_best_bid`  | `market.bestBidQuote.value` (or `/bbo` `bestBid.value`); may be missing |
| `spread`        | ask − bid                                                               |
| liquidity       | not on `Prop`. Order depth per level comes from `/book` when a leg is opened (`/bbo` `askShares` is the whole side, not top of book) |
| `market_url`    | `https://polymarket.us/sports/nba/{event.slug}` (game page)             |
| `rules_text`    | `market.description`                                                    |
| `dnp_rule`      | parsed from `description` (see above)                                   |

---

## Statz NBA — MCP server

- URL **`https://statz.ai/nba/mcp`** (streamable HTTP, no auth). `https://nba.statz.ai/mcp` serves the
  same server; `https://statz.ai/mcp/nba` is a 404. Server name `statz-nba`, version 1.0.0.
- Python: official `mcp` SDK **2.3**. The API changed from 1.x examples:
  `from mcp.client.streamable_http import streamable_http_client`;
  `async with streamable_http_client(url) as (read, write):` (2-tuple, not 3);
  `ClientSession(read, write)`; `await s.initialize()`; `await s.call_tool(name, args)`.
  Result attributes are snake_case: `result.is_error`, `result.structured_content`,
  `result.content`; `initialize()` result has `.server_info`.
- **Every tool returns structured JSON** in `structured_content` (plus a text rendering in
  `content`). Use `structured_content`; never parse the text.
- Errors come back as `is_error=True`, `structured_content=None`, message in `content[0].text`,
  e.g. "No NBA player on Statz matches 'X'. Call search with part of the name to find the player's
  slug." (fixture `game_log_unknown_player.json`).
- Rate limits: none documented. Statz says it logs each tool call. Keep concurrency modest (≤ 5).
- Dates are New York time; `date` accepts `today`, `tomorrow`, `yesterday` or `YYYY-MM-DD`.
- Results are boards: `{title, subtitle, panels: [{key, rows: [...]}], note, link}`. The useful
  fields are extra keys on each row (below), not `name`/`detail`/`value`.

### Tools (input schemas in `tests/fixtures/statz/tools.json`)

| Tool | Args | Used for |
|------|------|----------|
| `search` | `query` | name → slug, team (`{players:[{name, slug, position, team}], teams:[]}`) |
| `get_player_game_log` | `player` (slug or name), `limit` 1–30 | game logs |
| `get_team_game_by_game` | `team`, `stat` (incl. `minutes`), `last` 5–15, `location` | DNP detection |
| `get_injuries` | `team` (optional) | injury status |
| `get_games` | `date`, `team` | schedule, projected score, win prob |
| `get_player_projections` | `date`, `stat` (points/rebounds/assists/threes/steals/blocks), `team`, `limit` 1–25 | projections |
| `get_player`, `get_team`, `get_standings`, `get_player_stat_leaders`, `get_team_stat_leaders`, `open_statz_nba` | — | not needed |

### `get_player_game_log` → `GameLog`

`structured_content.panels[0].rows[]`, newest first, one row per game **played**:

```json
{"date": "2026-12-01", "opponent": "MEM", "home": true, "result": "W 125-98",
 "min": 34, "pts": 12, "reb": 9, "ast": 7, "fg3m": 0, "stl": 0, "blk": 2, "tov": 0,
 "fgm": 2, "fga": 8, "ftm": 8, "fta": 8}
```

Mapping: PTS = `pts`, REB = `reb`, AST = `ast`, 3PM = `fg3m`, MIN = `min` (integer).
`subtitle` = "Philadelphia 76ers · 2026-27" (current team + season).

- **DNP games are missing, not 0 minutes.** One PHI player had 16 rows while PHI had played 23; his log skips
  PHI's 12/2 game, which shows as a blank in the team grid.
- **The log is current-season only.** `limit=30` returned 16, 18 and 20 rows for three players
  on 2026-12-03 — every game they played this season, nothing from 2025-26. So
  `n` = games played this season until a player passes 30, and a streak cannot run across seasons.
- Minutes look truncated rather than rounded: nba_api gave one player 28 and 34 where Statz gives
  27 and 33. Points/rebounds/assists/3PM matched.

### DNPs — `get_team_game_by_game(team, stat="minutes", last=15)`

`panels[0].columns[]` = the team's last ≤15 games (`date`, `sub` = opponent), and `rows[]` = one per
player with `cells[]` aligned to columns: `{"v": 35}` if he played, **`null` if he didn't**. Note:
"A blank is a game the player did not play. N players with fewer than 5 games not shown."
This is the only way to count "DNPs in window" and it covers the **last 15 team games at most**.

### `get_injuries` → `Injury`

- No `team` argument: only the **40 most serious** of all listed players (all "Out" in practice;
  note says "105 players are listed; these are the 40 most serious. Ask for one team to see all").
  **Call per team** (one call per team playing today).
- Row: `{"name", "slug", "team": "ATL", "status": "Out", "return_date": "2026-12-12",
  "note": "Injury/Illness - Left Foot Fracture. …", "updated": "…Z"}` (the note is free text).
  Example values are synthetic.
- Status values seen: `Out`, `Questionable`, `Day-To-Day`. Probable/Doubtful presumably exist too.
  A player not on his team's list = Healthy.

### `get_games(date)` → `Game`

`panels[0].rows[]`: `{"game_id": 7826, "date": "2026-12-04", "status": "scheduled",
"start_time": "2026-12-05T00:00:00Z", "away": {"abbr": "PHI", "name": …, "score": null,
"statz_projected_points": 110.4, "statz_win_probability": 47.6}, "home": {…}}` (synthetic values).
Win probability is in percent (0–100). Back-to-back = team appears in `get_games(<day before>)`.
- Finished games: `status: "final"`, scores filled, and **`start_time` and `kickoff` are null**
  (verified on 2026-12-02's 11 games). Games in progress still say `"scheduled"`.
- Settlement uses it: a pick is only settled once its game is `final`.

### `get_player_projections(date, stat, team, limit≤25)` → `Projection`

Row: `{"name", "slug", "team": "SAS", "opponent": "DAL", "statz_projected": {"pts": 26.4,
"reb": 11.8, "ast": 3.9, "fg3m": 1.7, "stl": 1.2, "blk": 2.9}}` (synthetic values). Every row carries **all** projected
stats, including **3PM** (`fg3m`). Limit is 25 per call, so call it per team (`team=XXX`,
`limit=25`) to cover every player on a team.

### Player matching (verified 2026-12-03, Dec 4 slate)

- Statz `search` does **not** fold accents (an accented spelling finds nothing, the plain spelling is found), and misses
  nicknames (a short first name for a longer one) and initials without dots ("PJ" for "P.J."). It does
  find names without a suffix ("X Jr." is found by "X").
- So `matching.py` matches against team rosters from `get_team_game_by_game` (one call per team,
  needed anyway for DNP counts), normalizing accents, punctuation and Jr./III suffixes, with a
  same-team first-name-prefix rule for nicknames; `search` is only the fallback.
- A player's **current team** comes from his game log's team badge (`badge` URL ends in `PHI.png`).
  Rosters only say who played for a team in its last 15 games.
- Statz accepts NBA abbreviations as `team` (`SAS`, `PHI`, …).
- Dec 4 result: 385/385 props, 18/18 players matched exactly, no team mismatches; whole Statz part
  (4 grids, 18 logs, 4 injury, 4 projection and 1 games call) took 2.4s at concurrency 8.

### Terms of use

statz.ai Terms (effective 11 March 2025, operator CricLabs Ltd., written for the cricket site)
say users agree **not** to "Use automated bots or scripts to access the Website" and are "not
permitted to export, scrape, or redistribute data from Statz.ai". They predate the MCP connectors
and don't mention them. The connectors page (https://statz.ai/ai) offers the MCP servers as free,
no-account endpoints for AI assistants. Calling the MCP endpoint from our own script is therefore
**not clearly allowed**. Recommendation: keep Statz (see below) and ask support@statz.ai to
confirm that personal, low-volume use of the MCP endpoint from a script is OK.

### Fallback: `nba_api` (stats.nba.com) — tested

- `playergamelog.PlayerGameLog(player_id, season="2026-27")` worked (16 rows for one player in 0.4s,
  same games and stats as Statz). DNPs are also missing there.
- `scoreboardv2.ScoreboardV2` failed (empty response → JSON error), and a direct curl to
  stats.nba.com timed out. stats.nba.com is known to block or stall non-browser clients.
- No injuries, projections or win probabilities.
- **Recommendation: Statz is the primary source** (all five data types, stable, structured, one
  session). `nba_api` is a game-log-only fallback if Statz says no.

---

## Live data (for the combo tracker) — checked 2026-12-07

- **Statz: no in-game data.** At 23:46 ET, 3¾–4¾ h after that night's four tip-offs (19:00–20:00 ET),
  `get_games(2026-12-07)` still listed every game as `scheduled` with `score: null`. Neither
  `get_team_game_by_game(TOR)` nor `get_player_game_log(immanuel-quickley)` had the game; TOR's latest was 12/2.
  Box scores arrive hours after the final whistle.
- **Polymarket US event state (public REST, no key)** — `GET /v1/events/slug/{slug}`:
  - `period`: `"NS"` before tip-off, `"FT"` after the game. In-game values not yet seen (check during a
    live game and record them here). `liveStartTime` / `liveEndTime` were `""` even after the game.
  - Per market: `status: "MARKET_STATUS_RESOLVED"` once settled, with `outcomePrices` `'["1","0"]'` (YES
    won) or `'["0","1"]'` (NO won); 735 of 735 resolved that way on CHA@TOR 2026-12-07. While a market is
    open, `outcomePrices` holds quotes (e.g. `'["0.8900","0.9900"]'`), so read it only when resolved.
    A void (LFMP) resolution hasn't been seen yet; the tracker treats any other resolved YES price as
    void at that price.
  - Timing: all of that night's markets were resolved by 04:37Z (`updatedAt`), about 1–2 h after the games ended.
  - No scores, clock or player stats in the REST payloads. Fixture:
    `tests/fixtures/polymarket/event_nba-cha-tor-2026-12-07_resolved_trimmed.json`.
- **NBA.com live feeds (`cdn.nba.com/static/json/liveData/...`, used by `nba_api`): not used.**
  The scoreboard answered **403** to a plain request from this app. Getting past it would mean
  imitating a browser on nba.com. NBA.com's terms also forbid using NBA statistics in connection
  with gambling, including legal gambling.
- **Candidates (not connected):**
  - **balldontlie GOAT:** $39.99/month per league ($383.90/year). Docs: `GET /v1/box_scores/live`,
    600 requests/min, `Authorization: <key>`, 7-day trial (card required). Terms (2026-10-20) allow
    personal use and "lawful sportsbook and wagering products". Live data "may be delayed by seconds,
    minutes, or longer" and must not be "the sole source" for settling a wager. That fits our rule:
    the tracker settles from Polymarket only.
  - **MySportsFeeds:** personal plan from about $5/month (currency unclear), Non-Live; near-real-time
    pricing not published.
  - **Goalserve:** live NBA box scores at $250/month (commercial).
  - Any of them plugs in behind `spi/sources/live.py` (`get_live_games`, `get_box_score`).

## Kalshi — public market data (price comparison only) — verified 2026-12-08

Display only: Kalshi prices never feed p, edge, filters or ranking (`spi/sources/kalshi.py`).

- **Base:** `https://api.elections.kalshi.com/trade-api/v2`, no key. The docs say "No authentication headers
  are required" for `GET /series/{t}`, `/markets?series_ticker=…&status=open`, `/events/{t}` and
  `/markets/{t}/orderbook` (the orderbook has bids only). No unauthenticated rate limit is published;
  back off on 429. `/markets` responses are cached by Kalshi "for a short time".
- **Series (one per stat):** `KXNBAPTS`, `KXNBAREB`, `KXNBAAST`, `KXNBA3PT`. On 12-08 these had 107 / 125 /
  106 / 130 open markets, every one with `strike_type: "greater"`. Excluded as different products:
  `…PROT` (protected), ladders, escalators, ranges and combined stats (PRA, PR, RA…).
- **Tickers:**
  - Event: `KXNBAPTS-26DEC08BOSATL` = series, YYMONDD, away + home (3-letter NBA codes).
  - Market: `KXNBAPTS-26DEC08BOSATL-ATLJDOE7-20`; the third part starts with the player's team.
- **Line:** title `"Jane Doe: 20+ points"` (invented example) (stat word: points / rebounds / assists / threes) and
  `floor_strike` 19.5, i.e. YES = 20 or more. The parser requires title N = floor_strike + 0.5 and skips
  anything else.
- **Prices:** `yes_ask_dollars`, `yes_bid_dollars`, `yes_ask_size_fp` (strings).
- **Rules (`rules_secondary`):** "If a player is inactive, or active but never takes the court, the market
  settles to a fair price." Stats are final at expiration, and **corrections before expiration count**,
  unlike Polymarket, which settles on the first official game book. Sources: ESPN / the NBA.
- **Fees (verified 2026-12-08 in Kalshi's "Fee Schedule for July 2026 – 7.7.26 Update", p. 2, "Trading Fees"):**
  - Taker: `fees = round up(M x 0.07 x C x P x (1-P))`. P is the price in dollars, C the number of contracts
    in the order, and M "the multiplier for each contract (default is 1 unless otherwise indicated)".
  - Rounding: "rounds up such that the fee + positionCost is rounded to a centicent". So per order, up to
    $0.0001, not to the cent.
  - Maker: `round up(M x 0.0175 x C x P x (1-P))`, with M "default is 0", so no maker fee unless the series
    says so. Charged only on orders that are matched.
  - These series: `fee_type: "quadratic"`, `fee_multiplier: 1`.
- **Price comparison (app):** the all-in price of **one contract** (C = 1) on each venue, i.e. what a $1
  payout costs, each with its own rounding:
  - Polymarket: ask + θ·p·(1−p), with the order's fee rounded to the nearest cent (banker's rounding, see Fees
    above). At C = 1 that rounding can be up to half a cent.
  - Kalshi: ask + 0.07·M·p·(1−p), with fee + cost rounded up to $0.0001.
  - "Same price" when the two are within $0.0051 (half a cent + a centicent).
- **Combos:**
  - Open collection `KXMVESPORTSMULTIGAMEEXTENDED-R`: "resolves to YES only if every associated market
    resolves to YES".
  - Its `associated_events` included the PTS/REB/AST/3PT events of the 12-07 and 12-08 games.
  - Combo prices come only from RFQ quotes, with an authenticated account. There is no public combo price,
    so the app shows an *implied* price (product of leg prices) and whether every leg's event is in the
    collection.
- **Matching (12-08 slate):** 388 of 499 Polymarket props matched exactly; 81 had a line not on Kalshi and
  30 had a player not on Kalshi. No near-miss names.
- **Terms: Kalshi Developer Agreement v1.1.**
  - §1: "Accessing or using Kalshi's API shall be considered a binding acceptance of this Agreement."
  - §3: "Use of Kalshi APIs is expressly limited to facilitating a members own trading on the Exchange; all
    other usages are disallowed and may result in account suspension."
  - §3.1: no "collecting, caching, aggregating, or storing data … except for purposes of facilitating your
    own trading on Kalshi", and no sharing with third parties without written authorization.
  - §3.5: no access "for any other benchmarking or competitive purposes".
  - §4.1.1: "You must be a Member of Kalshi's Exchange."
  - **Decision (2026-12-08):** the user is a Kalshi member and uses the comparison to decide his own Kalshi
    trades. He accepted the remaining §3.5 risk.
  - **Consequences:** Kalshi data is kept only within one refresh, never logged or shared, and no real
    Kalshi response is committed (tests use synthetic markets).

## Decisions (2026-12-03)

1. **Fees in edge: yes.** `edge = p − (best ask + fee)`, fee = `theta · ask · (1 − ask)`, theta from
   the user's fee tier in config (default entry tier, 0.11). Fee shown as its own column.
2. **DNPs in window** are counted over the last 15 team games only, and are a display column only.
3. **Stay on Statz**; the user is emailing support@statz.ai to confirm script use. Every Statz call
   stays inside `sources/statz.py` so a swap to `nba_api` only touches that file. Injuries are
   fetched only for teams playing today; each player's game log once per refresh.
