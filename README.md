# NBA Safe Parlay Indicator

A personal research tool for NBA player props on **Polymarket US**.

In plain terms: it finds players who have reached a stat line (for example, 4+ rebounds) in a long
run of recent games, checks what that bet costs right now on Polymarket US, and ranks those bets by
**edge**: how much more likely the bet looks to win than its price suggests.

It runs on your own computer and shows up in your web browser. It never places bets, never asks for
a login, password or key, and never builds parlays for you. You pick the legs yourself.

> **Research tool, not betting advice.** Streaks are not guarantees, and the edge estimate is
> unvalidated: nothing yet shows that a positive edge pays. Polymarket US is
> available only in some locations and to users above a minimum age; check that you're allowed to
> use it before trading anything you see here.

---

## Setting it up (no experience needed)

You only do this once, and it takes about 15 minutes. You'll copy and paste a few commands into a
program called the **terminal**. You don't need a GitHub account, and you don't need to know how
to code.

> Built and tested on a Mac. Windows steps are included below but haven't been tested yet.

### What you'll install

| What | What it is | Why the app needs it |
|---|---|---|
| **uv** | A small free tool that runs Python programs. It downloads the right version of Python by itself | Runs the part of the app that fetches and scores the data |
| **Node.js** (comes with **npm**) | A free tool that runs JavaScript programs | Builds the web page you look at |

You don't need to install Python separately; uv takes care of it.

### Step 1: Open the terminal

The terminal is a window where you type commands instead of clicking. For each command below:
paste it, press **Enter**, and wait until the text stops and you can type again.

- **Mac:** press **Cmd + Space**, type `Terminal`, press **Enter**.
- **Windows:** click **Start**, type `PowerShell`, open **Windows PowerShell**.

### Step 2: Install uv

Paste the line for your computer and press Enter:

- **Mac:**
  ```
  curl -LsSf https://astral.sh/uv/install.sh | sh
  ```
- **Windows:**
  ```
  powershell -ExecutionPolicy ByPass -c "irm https://astral.sh/uv/install.ps1 | iex"
  ```

When it finishes, **close the terminal window and open a new one** (the new window is what notices
uv). Check it worked:

```
uv --version
```

You should see a version number. If you see "command not found" or "not recognized", see
[If something goes wrong](#if-something-goes-wrong).

### Step 3: Install Node.js

1. Go to [nodejs.org](https://nodejs.org) and download the **LTS** version (22 or newer).
2. Open the downloaded file and click through the installer with the default options.
3. Close the terminal and open a new one, then check:
   ```
   node --version
   ```
   You should see `v22` or a higher number.

### Step 4: Download this project

1. At the top of this GitHub page, click the green **Code** button, then **Download ZIP**.
2. Unzip it: on a Mac, double-click the file; on Windows, right-click it and choose **Extract All**.
3. You'll get a folder called `safe-parlay-indicator-main`. Move it somewhere easy to find, such as
   your **Documents** folder.

(If you already use git: `git clone https://github.com/tudor-petre/safe-parlay-indicator.git`.)

### Step 5: Point the terminal at the folder

In the terminal, type `cd` followed by a space (don't press Enter yet). Then drag the
`safe-parlay-indicator-main` folder from your Finder or File Explorer window into the terminal
window. Its location gets filled in for you. Now press **Enter**.

If dragging doesn't work and the folder is in Documents, type this instead:

```
cd Documents/safe-parlay-indicator-main
```

### Step 6: Start the app

```
uv run python api.py
```

The **first time** takes a few minutes: it downloads Python and everything else the app needs and
builds the web page. Lots of text will scroll by; that's normal. When it stops scrolling, open your
web browser and go to:

**http://localhost:8000**

"localhost" means your own computer. Nothing is put on the internet, and nobody else can see it.

**Keep the terminal window open while you use the app.** Closing it turns the app off.

### Stopping it, and starting it next time

- **To stop:** click on the terminal window and press **Ctrl + C** (on Mac too), or close the window.
- **Next time:** open the terminal and repeat **Step 5** and **Step 6**. It starts much faster
  after the first time.

### If something goes wrong

| What you see | What to do |
|---|---|
| `command not found: uv` or `uv is not recognized` | Close the terminal and open a new one. If it still happens, redo Step 2 |
| `npm` or `node` not found | Redo Step 3, then open a new terminal |
| `can't open file 'api.py'` or `No such file` | The terminal isn't in the project folder. Redo Step 5 |
| `address already in use` or port 8000 is busy | The app is probably already running in another terminal window. Use that one, or close it and try again. On a Mac you can also run `lsof -ti :8000 \| xargs kill` |
| The page loads but the board is empty | Props usually appear about a day before the games. Use the date arrows to look at another day |
| A red "Polymarket ✗" or "Statz ✗" at the top | One of the data sources didn't answer. Wait a minute and press **Refresh** |

### Getting a newer version

Download the ZIP again (Step 4). The app no longer saves anything. If your old project folder has a
`data` folder (picks and combos logged by earlier versions), copy it somewhere safe before you delete
the old folder; the app no longer reads it.

---

## Key terms

| Term | Meaning |
|---|---|
| **Prop / leg** | A single bet on one player, e.g. "Player X scores 20 or more points" |
| **YES price / ask** | What one YES contract costs on Polymarket US, in dollars. A contract pays $1 if the prop hits. Price 0.90 = 90¢ to win $1 |
| **Fee** | Polymarket US's trading fee per contract |
| **Edge** | Estimated chance of winning minus the cost (best ask + fee). Positive = looks underpriced |
| **pp** | Percentage points. Edge of +3 pp means, e.g., 93% estimated chance vs a 90¢ cost |
| **Streak** | How many games in a row he's reached the line |
| **LFMP** | "Last fair market price": if a player doesn't play at all, Polymarket settles the bet at roughly the price before the news, close to a refund |

---

## Data sources (no accounts or keys)

| Source | Used for | Access |
|---|---|---|
| Polymarket US public market-data API | Props, best bid/ask, order books | Public, no key. Rate-limited to about 11 requests per burst, then a 10 s wait |
| Statz NBA MCP server (`https://statz.ai/nba/mcp`) | Game logs, injuries, games, win chances, projections | Free, no key |
| Kalshi public market-data API | The same props' prices, for comparison only (never in edge) | Public, no key |

**Kalshi terms:** Kalshi's Developer Agreement limits its API to helping a Kalshi member with their own
Kalshi trading, and bars sharing its data and "benchmarking or competitive purposes". Only use the Kalshi
comparison if you're a Kalshi member deciding your own trades there; you accept the risk to your account.

**Statz terms:** Statz's terms don't mention the MCP endpoint and forbid "automated bots or
scripts". Written confirmation from Statz is pending. If you run this tool, you are responsible
for using Statz within its terms.

### When data is fetched

- On page open, on **Refresh** and when you change the date. A refresh takes about 3 s; a slate of
  12+ games adds about 10 s for Polymarket's rate limit. Filters and Advanced settings re-score
  the same fetch.
- The order book is read only for a leg you open in the detail page.
- The **Tracker** tab asks the app every 20 s while games are on; the app calls Polymarket at most
  once a minute per game, whatever the number of open tabs.
- The default date is the next slate with games not yet started. Props appear about a day ahead;
  an empty slate offers the previous date.

## Using the app

### Layout

- **Featured** (left): the best leg on the slate by edge with current filters. Never an Out
  player, and only a leg with a positive edge.
- **Combo checker** (left): tick legs on the board (or add a leg you placed that isn't on it) to see
  P(all hit), the fair multiplier and EV for a multiplier you type. It never picks legs for you.
- **Games** (left): tip-off, teams, Statz projected score and win chance, day arrows. Click a game
  to show only its legs.
- **Board / Tracker / Skipped** tabs (right). Board has the All / PTS / REB / AST / 3PM pill, a
  collapsible Filters panel (min streak, max price, ranking, optional filters, Advanced)
  and the table below.

### Board columns

| Column | Meaning |
|---|---|
| Player, Team vs Opp, Stat, Line | The leg: player records **at least** `Line` (e.g. 4+) of PTS / REB / AST / 3PM |
| Ask | Raw YES best ask on Polymarket US (the max-price filter uses this) |
| Fee | Taker fee per contract at the best ask, θ·p·(1−p), θ from your fee tier (default 0.11) |
| Edge adj (pp) | p_adj − (best ask + fee), in percentage points. Default ranking |
| Edge raw (pp) | p_raw − (best ask + fee). p_raw is 100% for every streak leg, so this only reflects price |
| STR (streak) | Consecutive most recent games played at or above the line, shown as H21. "30+" = all 30 games Statz returns |
| Last 10 | Last 10 games played: green H = at or above the line, red M = below (oldest left) |
| Hits/Games | Games at or above the line / games played this season (max 30) |
| p adj % | Hit rate shrunk toward a skeptical prior: (h + k·m′)/(n + k), m′ = min(0.80, h/n), k = 10 |
| Cheaper | Which venue is cheaper for one contract, fees included (hover for both prices): **POLY** (blue), **KALSHI** (emerald outline), **SAME** (grey, under $0.001 apart), **?** (no Kalshi market, or Kalshi didn't load). Click the header to sort (Kalshi first, Polymarket first, back to edge order); `#` keeps the edge rank |
| Comfort | Now in the leg detail only: 0–100, average margin over the streak in standard deviations, 100·min(avg/std, 2)/2. Display only |
| Injury | Statz injury report (Healthy = not listed). Out players are greyed and moved to the bottom |
| Flags | minutes (unstable minutes), B2B (team played the day before), blowout (a side ≥ 80% to win), proj<line (Statz projection < line + 1), injury, team? (Polymarket and Statz disagree on his team). `name?` = no data to tell |

### Leg detail page

Click a row to open it.

| Item | Meaning |
|---|---|
| Price (YES) | Best ask, bid, spread, fee, cost (best ask + fee), and a note if the ask has moved since the refresh |
| vs Kalshi | One contract's price on each venue, ask + unrounded fee (Polymarket's is the cost per contract above), and a "Cheaper on …" or "Same price" (under $0.001 apart) tag. Edge still uses Polymarket only |
| Order depth | Live YES order book: contracts offered at each ask, and bids |
| Stat vs the line | Chart of (stat − line) per game played: green above the line, purple below |
| p raw | Hit rate over the active streak, so 100% for every streak leg |
| Min / avg margin | Worst and average (stat − line) over the streak |
| Near misses | Streak games within 2 (PTS) or 1 (others) of the line |
| DNPs (last 15) | Games he missed out of his team's last 15. Display only |
| Projection | Statz model projection for the stat, and its distance from the line |
| If he doesn't play | LFMP = settles at the last fair market price (≈ refund at the pre-news price) |
| Box score | Every game he played this season; the prop's column highlighted, hits green, misses red |

### Tracker and Skipped tabs

**Tracker:** follows the legs ticked in the combo checker through their games: each game with its
status (Not started / in game / Final), each leg with a progress bar. A leg stays grey until
Polymarket settles its market (about 1–2 h after the game), then turns green (hit) or red (miss);
"void · LFMP" if the player didn't play. The colours come only from Polymarket's result, never from
live stats. No live stats source is connected yet (Statz doesn't update during games and NBA.com isn't
allowed), so bars stay empty until a leg settles. Ticks survive Refresh and date changes, not a page
reload. Nothing is saved.

**Skipped:** props with no Statz player match, Polymarket markets that couldn't be used (a started
game is one line), and any Statz call that failed.

## Known limitations

- **Edge is only as good as p.** p_adj is a simple shrinkage of the season hit rate. It ignores
  opponent, role changes and minutes, and it never looks at the market price. Treat edges as unproven.
- **Streaks are current-season only** and capped at 30 games (Statz's limit).
- **DNP count covers only the team's last 15 games.** Statz's team grid shows no further back.
- **Players with fewer than 5 of their team's last 15 games** are matched through Statz search,
  which misses accents and nicknames; they may show up as unmatched.
- **Prices are a snapshot** from the refresh; the detail page says if the ask has moved since.
- **The tracker has no live numbers** until a live stats provider is connected; results arrive when
  Polymarket settles each market.
- **Local, single-user only.** The pick log is one CSV file and there is no login. Hosting it for
  several people would need per-user accounts, a database for picks, scheduled cached refreshes
  instead of one fetch per visitor, and Statz's permission.
- Not tested on very large slates beyond the Polymarket rate-limit handling above.

---

## For developers

Requirements: Python 3.12 with [uv](https://docs.astral.sh/uv/), and Node 22 with npm.

```
git clone https://github.com/tudor-petre/safe-parlay-indicator.git
cd safe-parlay-indicator
uv run python api.py      # then open http://localhost:8000
uv run pytest             # no network needed
```

The first start runs `npm install` and `npm run build` in `web/`; later starts rebuild only when
`web/src` changed.

`api.py` (FastAPI) serves JSON from the `spi` package (`src/spi/`) and the built React app in
`web/` (Vite, TypeScript, Tailwind).

- Frontend work: `uv run python api.py --no-build` in one shell and `npm --prefix web run dev` in
  another (Vite proxies `/api`).
- After editing Python code (`api.py`, `src/spi/`), restart the server.
- Test fixtures in `tests/fixtures/` are saved sample responses used only by the tests. The app
  never reads them; it always fetches live data.
- Debug only: `SPI_DEBUG=polymarket_down,statz_down,started_game,out_player` forces those states
  (with a banner).
- `data/*.csv` (logs from earlier versions) is gitignored and no longer read.

Docs: `docs/SPEC.md` (what and how), `docs/DATA_SOURCES.md` (verified facts about both sources),
`CLAUDE.md` (project rules).

## License

MIT. See `LICENSE`.
