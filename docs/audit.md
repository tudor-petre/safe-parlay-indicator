# Project audit

Read-only audit of `main` at `1ea3028` (2026-12-08). PR #7 (min hit rate filter) is not merged and not covered.
No code was changed. Findings are ranked by how much they affect the decisions you make from the board.
Effort: **S** = under an hour, **M** = a few hours, **L** = a day or more.

Live numbers quoted below come from the 2026-12-08 slate (374 matched legs, 10 on the default board)
and from the logs in `data/`, read on 2026-12-07.

---

## High impact: can lead to a wrong bet or a lost record

### H1. Edge is measured against a model that never looks at the market
- **What:** `p_adj` comes only from the player's own season hit rate, shrunk toward a fixed prior
  (`m = 0.80`, `k = 10`, `src/spi/analytics.py:30-39`, `src/spi/config.py:9-10`). The ask carries
  information the model lacks: minutes, role, matchup, rest, late news. The board then ranks about 374 legs by
  `p_adj − cost` (`src/spi/board.py:178`). The top of that list is where the model disagrees most with the market,
  which is also where it is most likely to be wrong (winner's curse).
- **Example:** Nickeil Alexander-Walker REB 2+ is 22/22, so `p_adj = 30/32 = 0.9375`. The ask is 0.82, so the board
  shows edge +10.1 pp. The market prices him at about 82%; the model says nearly 94% from 22 games alone.
- **Why it matters:** every leg you pick from the board is chosen by this number. Nothing yet shows the
  gap is real edge rather than model error (see H2).
- **Fix:**
  - Treat the ask as a baseline. Show "market implies X%" next to `p_adj` on the board and in the leg detail.
  - Consider a blended estimate (for example shrinking `p_adj` toward the ask) as the ranking option.
  - Validate both against results (H2) before trusting either. Effort **M**.

### H2. Results can't tell you yet whether edge is real
> **Status (2026-12-08): obsolete in its current form.** The Results tab and logging were removed. Validating edge now needs a new record of outcomes, if you want one.

- **What:**
  - **Logged data so far:** 11 single picks (11 hits, mean `p_adj` 0.928, P&L +$0.94 on $10.06 staked)
    and 0 combos and 0 combo legs.
  - **Bucketing:** all 11 picks fall in the 90–95% bucket (`src/spi/picks.py:143-153`).
  - **No market comparison:** the calibration table compares `p_adj` to the actual hit rate, never to
    the price paid (`src/spi/combos.py:140-143`, `api.py:393-405`).
- **Why it matters:**
  - **Too few results to conclude anything:** 11/11 at p ≈ 0.93 happens 45% of the time by chance
    (0.93¹¹). The 95% confidence interval for the true hit rate runs from 71.5% to 100%.
  - **Samples needed:** to tell a 5 pp edge (for example 93% vs a 0.88 cost) from zero at 2 standard errors
    needs about 150 settled legs. The README's "50–100" (`README.md` Known limitations) is too few.
  - **Calibration isn't the right test:** calibration against `p_adj` alone can look perfect while every
    bet loses money. The question that matters is whether actual hit rate beats average cost.
- **Fix:**
  - **On the Results tab:** add, per bucket and overall, the mean cost (break-even), the actual hit rate
    with a 95% interval, and n.
  - **Scoring:** add a Brier score for `p_adj` vs the ask as a forecast, so you can see which one has
    predicted better.
  - **Labelling:** label results as "not enough data" below about 150 settled legs. Effort **S–M**.

### H3. Edge assumes the whole stake fills at the best ask
- **What:**
  - **Price used:** cost is `ask + fee` on the best ask (`src/spi/analytics.py:65-66`), with no account of
    depth. The order book is read only when you open a leg (`api.py:251-266`).
  - **Spread not on the board:** the spread is shown only in the leg detail (`web/src/detail.tsx:72`), not
    on the board, even though CLAUDE.md asks for it.
  - **Moved ask isn't re-priced:** when the detail page sees a different best ask, it warns
    (`web/src/detail.tsx:152-153`) but keeps showing the old cost and edge.
- **Why it matters:** a thin book means a $20 stake fills above the ask, and the board's edge is overstated.
  A leg with a wide spread looks identical to a tight one on the board.
- **Fix:**
  - **On the board:** show the spread, and the contracts available at the best ask, next to the price.
  - **In the leg detail:** recompute cost and edge at the current best ask, plus an
    average fill price for a stake you enter, from the order book already fetched. Effort **M**.

### H4. Settling can wipe out a combo you just logged
> **Status (2026-12-08): obsolete.** Combo logging and settlement were removed; nothing writes the CSVs any more.

- **What:**
  - **When settle runs:** `combos.settle_pending` runs on every page load and every Refresh
    (`web/src/App.tsx:33`, `:75`).
  - **How it saves:** it loads both CSVs, waits seconds for Statz, then writes both files back in full
    (`src/spi/combos.py:370-386`). It rewrites them whenever any pending leg has tipped off, because even a
    note change counts.
  - **No locking:** the endpoints run in parallel threads, and nothing in `combos.py` or `picks.py` locks the files.
- **Why it matters:** if you log a combo, or edit, delete or set an LFMP, during that window, the settle
  write overwrites it with the old file. The combo is gone, with no error. This is most likely on game
  nights, when you refresh and log in quick succession.
- **Fix:**
  - Put one module-level `threading.Lock` around every load-modify-save in `combos.py` and `picks.py`.
  - Better still, settle under the lock by re-loading the files after the Statz calls and applying only
    the leg updates. Effort **S**.

### H5. A played game can be settled as "void", which drops it from results
> **Status (2026-12-08): obsolete.** Statz settlement was removed; the tracker uses Polymarket's own market result.

- **What:** `picks._grid_says_dnp` (`src/spi/picks.py:106-111`) treats a player who isn't in the team grid
  at all as a DNP. A player drops out of the grid when he has fewer than 5 of the last 15 games. A void is
  final and is never re-checked.
- **Why it matters:** suppose Statz's team grid has the game but his game log hasn't caught up yet, as can
  happen for a bench or returning player. A hit or miss then becomes a void. Voids are left out of hit rate,
  P&L and calibration, so this quietly skews the very numbers H2 relies on.
- **Fix:**
  - Void only when the grid lists the player with a blank cell for that date, or when his log already
    has a later game.
  - Otherwise stay pending.
  - Add a test for the "not in grid, log lagging" case. Effort **S**.

---

## Medium impact: misleading on the board or in results

### M1. "Rank by Edge (raw)" ranks by price only
- **What:** `p_raw = 1.0` for every streak leg (`src/spi/analytics.py:67`), so `edge_raw = 1 − cost`
  (`:81`). The "Edge (raw)" ranking (`web/src/board.tsx:191`) just sorts legs cheapest first.
- **Why it matters:** it looks like a second opinion on value but carries no information about the player.
- **Fix:** remove it as a ranking option, or rename it "Cheapest first". Keep `edge_raw` as a display column if
  you like it. Effort **S**.

### M2. Prior and window aren't fitted to anything
- **What:**
  - **Fixed tuning:** `m = 0.80` and `k = 10` are the same for every stat, line and player
    (`src/spi/config.py:9-10`).
  - **Ceiling, not a pull:** `m' = min(m, h/n)` only ever lowers `p_adj`. A 15/15 streak gives
    `p_adj = 0.92` whatever the line or price.
  - **Narrow window:** current season only, at most 30 games, and no minutes or role adjustment
    (`src/spi/analytics.py:10-12`).
- **Why it matters:** the size of every edge depends on two numbers that were picked by hand.
- **Fix:** once about 150 legs have settled (H2), fit `k` and `m` to them by likelihood. Until then, show how
  edge changes with `k` (the Advanced panel already lets you vary it). Effort **M** (later **L** with a backtest).

### M3. Featured can be a leg with unknown injury status or a mismatched team
- **What:** Featured picks the top leg that isn't Out and has positive edge (`api.py:245`). It doesn't exclude
  `injury == "Unknown"` (the injury report didn't load) or `team_mismatch` legs, where the matched Statz player
  may be someone else. This selection logic also lives in `api.py`, against CLAUDE.md's "no filters in api.py".
- **Why it matters:** the leg the app puts in front of you first should be the most trustworthy one.
- **Fix:** move the Featured rule into `spi` (for example `board.featured(df)`) and skip Unknown and team-mismatch
  legs. Effort **S**.

### M4. Weak name matches still get a normal rank
- **What:** a "first-name prefix" match (`src/spi/matching.py:40-47`) or an "other team" match
  (`:65-67`) produces a normal board row. Only the `team?` flag text marks it.
- **Why it matters:** a wrong match scores the prop with another player's game log, which means a confident,
  wrong streak.
- **Fix:** rank `team_mismatch` rows last (as with Out), or hide them by default. Show `match_method` in the leg
  detail. Effort **S**.

### M5. The pre-bet checker trusts the browser's p and treats legs as independent
- **What:**
  - **Data source:** `/api/check` takes `p_adj` from the request body (`api.py:308-317`), unlike combo logging,
    which re-reads legs server-side (`api.py:292`).
  - **Independence:** `p_all` multiplies legs as if independent (`src/spi/combos.py:70-73`). Same-game legs get
    a warning only, and two legs on the same player aren't called out separately.
- **Why it matters:** two legs on the same player (PTS 10+ and AST 2+, for example) are strongly correlated, so
  P(all hit) and the fair multiplier are overstated. That makes a bad multiplier look fair.
- **Fix:** resolve checker legs server-side, as `_frozen` does. Add a separate "same player" warning and show
  P(all hit) as an upper bound when legs share a game. Effort **S**.

---

## Data integrity ("never fake data")

Mostly in good shape. Failed calls become `None`/"?", are listed under the Statz badge and are logged.
Injury is now Unknown rather than Healthy, and an unpublished slate is reported once in the header.
Remaining items:

| # | What | Where | Fix | Effort |
|---|---|---|---|---|
| D1 | **Fixed 2026-12-08.** Manual combo legs set injury `"unknown"` (lower case) when the report fails. The board uses `"Unknown"`, so the injury filter and the UI colour don't recognise it | `src/spi/combos.py:180` | Use the same `"Unknown"` constant as `board.UNKNOWN` | S |
| D2 | `says_at_least` accepts "more than N" / "over N" for an integer N, but `value_needed(N)` returns N, not N+1. Real markets use "N or more" today, so this is latent, but a wording change on Polymarket would silently overstate every hit count by one | `src/spi/sources/polymarket.py:35-43` | Return `N + 1` for integer lines on "more than/over" wording, or skip those markets. Add a test | S |
| D3 | The detail page renders a literal `0` when the order book has no asks (`asks.length && …`) | `web/src/detail.tsx:152` | `asks.length > 0 && …` | S |
| D4 | A board kept in memory (up to 6, `api.py:37`) can be used to log a leg long after refresh, at an ask that no longer exists. The logged `ask`/`edge` then describe a price you didn't get | `api.py:292-300` | Store `board.fetched_at` with the logged leg, and warn when it's older than a few minutes | S |

---

## Code health

| # | What | Where | Why it matters | Fix | Effort |
|---|---|---|---|---|---|
| C1 | Thin tests on key paths. Overall coverage is 88% (`pytest-cov`, 189 tests), but untested: the Statz fetch orchestration, manual leg resolution, and the void settlement-price lookup | `src/spi/board.py:126-148`, `src/spi/combos.py:212-248`, `:377-384` | The fetch glue decides which teams are queried and how failures map to `None`. A regression there produces wrong "?" or missing legs with no failing test | Fake-session tests for `_fetch_stats` (one team failing, search fallback) and for `resolve_manual_leg` | M |
| C2 | Logic in `api.py` against CLAUDE.md: Featured selection, the per-game hit test in leg detail, a fallback re-score in `_row` | `api.py:162-176`, `:245`, `:251-260` | Rules split across layers drift apart (see M3) | Move them into `board.py` / `filters.py` | M |
| C3 | Duplication: stat→field map repeated, and the exception-group unwrap copied three times | `api.py:255` vs `src/spi/analytics.py:7`; `src/spi/board.py:119`, `src/spi/picks.py:180`, `src/spi/combos.py:244` | Small drift risk | Import `STAT_FIELD`, and share one `err_text` helper | S |
| C4 | Dead code: `new_pick`, `append_pick` (single picks are history only) | `src/spi/picks.py:45-51`, `:84-90` | Noise, and suggests a feature that doesn't exist | Delete them with their tests | S |
| C5 | Log noise: `api.py` silences `httpx`, but Statz goes through `httpx2`, so every Statz request is logged (one INFO line per MCP call). The new failure warnings get buried | `api.py:442` | You can't spot failures in the server log | Also set `logging.getLogger("httpx2")` to WARNING | S |
| C6 | File sizes are fine: the largest files are `api.py` (448 lines) and `combos.py` (387). Nothing needs splitting yet | — | — | — | — |

---

## Frontend and design

| # | What | Where | Fix | Effort |
|---|---|---|---|---|
| F1 | Keyboard users can't open a leg: board rows are `<tr onClick>` with no focus or key handling | `web/src/board.tsx:300` | Make the player cell a `<button>`, or add `tabIndex={0}` plus Enter/Space handling | S |
| F2 | Information that exists only in hover tooltips: the Statz failure list (badge), the fee and cost breakdown, team names. They can't be reached by keyboard or on a phone, so on mobile Statz failures are invisible | `web/src/App.tsx:190`, `web/src/board.tsx:276-278,309`, `web/src/ui.tsx:60` | Reuse the existing flag popover (`ui.tsx:198-250`) for the Statz badge. Show cost in the leg detail (already there) | S–M |
| F3 | Font sizes aren't tokens: 7 hard-coded pixel sizes (13, 14, 15, 17, 22, 34, 44 px) across files, while colours and radii are all tokens | `web/src/*.tsx` (e.g. `board.tsx:28,135,283`, `detail.tsx:41,48`) | Add a small type scale to `@theme` in `index.css` and replace them | S–M |
| F4 | One stray colour: `#fff` fallback for team-badge text | `web/src/ui.tsx:62` | `var(--color-on-fill)` | S |
| F5 | Board readability: the price column shows ask only (H3). Spread and depth would add one compact cell, for example `0.82 · 3¢`. Otherwise the board is uncluttered (10 columns, flags collapsed into one icon) | `web/src/board.tsx:283-320` | With H3 | — |
| F6 | Mobile: the board table scrolls sideways (`overflow-x-auto`). I didn't re-check on a device. The latest mobile screenshots (`docs/screenshots/after/mobile-*.jpg`) predate the flags, hit-rate and unpublished-slate changes | `web/src/board.tsx:282` | Re-take screenshots, and consider a card layout under `md` | M |

---

## Ops and setup

| # | What | Where | Fix | Effort |
|---|---|---|---|---|
| O1 | **Fixed 2026-12-08.** The README describes a model that no longer exists: Fill and Stake columns, a stake-walked order book, "edge = p − (fill + fee)", "verified price" for Featured, a LOG PICK button, `data/picks.csv` as the log, "137 tests". The app uses ask + fee, logs combos to `combos.csv`/`combo_legs.csv`, and has 189 tests | `README.md:145-146,171,181,185,194,212,222,229,261,277` | Rewrite those sections for the current model | S–M |
| O2 | SPEC contradicts itself: "edge uses the fill + fee" / "after fills" vs `cost = ask + fee` | `docs/SPEC.md:77-81` | Make SPEC match the code (ask + fee) | S |
| O3 | Your only record of bets is the gitignored `data/*.csv`, with no backup (writes are atomic, which is good). Updating by ZIP relies on you copying `data/` by hand (README Step "Getting a newer version") | `.gitignore`, `README.md:133-135` | Keep a dated copy of `data/` on each settle (`data/backup/`), or document a Time Machine / cloud folder | S |
| O4 | Secrets are fine: `.env` is gitignored, `.env.example` has empty values, and no code reads a key. Nothing to do | `.gitignore`, `.env.example` | — | — |
| O5 | Statz terms: the README says written confirmation for automated use is still pending. If Statz says no, the app has no stats source | `README.md` "Statz terms" | Follow up. CLAUDE.md's fallback (`nba_api`) is the plan B | S (plus waiting) |
| O6 | `pytest-cov` isn't a dev dependency, so coverage (C1) can't be tracked | `pyproject.toml` | Add it to `[dependency-groups] dev` | S |

---

## Top 5 to do first

> **Update 2026-12-08:** items 1, 2 and 4 no longer apply after the Results/logging removal. Next up: H3, then M1 + M3, then H1.

1. **H4, fix the combo-log race** (S). It can delete a logged combo without telling you. Real data loss, one lock.
2. **H2, make Results answer "does edge pay?"** (S–M). Show hit rate vs mean cost with a 95% interval and n,
   plus a Brier score for `p_adj` vs the ask. Until then, treat every edge on the board as unproven. You need
   about 150 settled legs, not 11.
3. **H3, show the spread and depth on the board, and re-price at the current ask in the leg detail** (M). This
   stops thin or stale prices from inflating edge on the legs you actually bet.
4. **H5, stop voiding legs from a missing grid row** (S). This keeps hits and misses out of the void bucket, so
   the H2 numbers are trustworthy.
5. **M1 + M3, drop the "Edge (raw)" ranking, and keep Unknown-injury and team-mismatch legs out of
   Featured** (S each). These remove the two most misleading signals on the screen.

Next after those: **H1** (show the market-implied probability next to `p_adj`), then **O1/O2** (README and SPEC).
