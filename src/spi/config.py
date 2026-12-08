"""Tunable constants."""

STATS = ("PTS", "REB", "AST", "3PM")  # stats in scope; sources map their own names onto these
STATZ_URL = "https://statz.ai/nba/mcp"
STATZ_CONCURRENCY = 8  # parallel Statz calls per refresh; Statz documents no rate limit
GAME_LOG_LIMIT = 30  # Statz max

# --- analytics (SPEC.md "Per-prop metrics") ---
PRIOR_MEAN = 0.80  # m: skeptical prior hit rate for p_adj
PRIOR_WEIGHT = 10  # k: prior strength, in games
NEAR_MISS = {"PTS": 2, "REB": 1, "AST": 1, "3PM": 1}  # a streak game with x - T <= this is a near miss
SAFER_STREAK = 20  # legs whose streak at this exact line is >= this are highlighted "safer" (visual only, never ranks)
STREAK_CAP = 30  # Statz returns at most 30 games, so a full 30/30 streak displays as "30+"

# Polymarket US taker fee coefficient (theta) by tier, docs.polymarket.us/fees
FEE_TIERS = {
    "Tier 1 (< $10k 30-day volume)": 0.11,
    "Tier 2 ($10k-$50k)": 0.10,
    "Tier 3 ($50k-$250k)": 0.09,
    "Tier 4 (>= $250k)": 0.0695,
    "API trader": 0.0695,
}
FEE_TIER = "Tier 1 (< $10k 30-day volume)"  # the user's tier

# --- UI defaults (SPEC.md "Filters") ---
MIN_STREAK = 15
MAX_PRICE = 0.95  # applies to the ask alone
MIN_HIT_RATE = 0.50  # hide legs whose hits/games (the H/G behind p) is below this; display only

# --- optional filters (SPEC.md "Filters"); toggles default off ---
MINUTES_RATIO = 0.85  # unstable if last-5 avg minutes < this x window avg
MINUTES_MAX_STD = 6.0  # ... or std of minutes over the window > this
BLOWOUT_WIN_PROB = 80.0  # percent; either side's Statz win probability
PROJECTION_MARGIN = 1.0  # hide if Statz projection < line + this
INJURY_STATUSES = ("Questionable", "Day-To-Day", "Doubtful", "Out")  # hidden by the injury filter
MATCHUP_TOP_N = 5  # tough matchup: opponent in the top N for fewest points allowed (PTS legs only: Statz ranks nothing else allowed)
TEAMMATE_TOP_N = 2  # injury: a teammate in the team's top N for points per game (Statz has no usage rate) is Out
LEADERS_MIN_GAMES = 5  # games a teammate needs to count among those leaders
CUSHION_PCT = 0.10  # thin cushion: window average below line x (1 + this)
BENCH_MINUTES = 24.0  # bench (low minutes): window average minutes below this

# Watchlist: (player name as Polymarket lists him, stat or "all", reason shown in the flag popover). Display only.
WATCHLIST = [
    ("Josh Giddey", "all", "busted parlays"),
    ("Bam Adebayo", "all", "busted parlays"),
    ("Domantas Sabonis", "all", "busted parlays"),
    ("Kevin Durant", "REB", "busted rebound legs"),
    ("Immanuel Quickley", "all", "busted parlays"),
    ("Yaxel Lendeborg", "all", "busted parlays"),
]

# Order book for the leg opened in the detail panel (Polymarket gateway: ~11 calls per burst, then 429 with Retry-After ~10 s)
BOOK_TIMEOUT = 5.0         # seconds per /book request (a healthy one answers in < 0.1 s)
BOOK_RETRIES = 3           # retries after a 429/5xx/timeout, then the depth panel shows the error
MAX_RETRY_WAIT = 10.0      # cap on any single Retry-After / backoff wait
