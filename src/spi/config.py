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

# --- optional filters (SPEC.md "Filters"); toggles default off ---
MINUTES_RATIO = 0.85  # unstable if last-5 avg minutes < this x window avg
MINUTES_MAX_STD = 6.0  # ... or std of minutes over the window > this
BLOWOUT_WIN_PROB = 80.0  # percent; either side's Statz win probability
PROJECTION_MARGIN = 1.0  # hide if Statz projection < line + this
INJURY_STATUSES = ("Questionable", "Day-To-Day", "Doubtful", "Out")  # hidden by the injury filter

# --- execution ---
STAKE = 20.0  # dollars per leg: fee and edge use the average fill price for this stake (walks the ask book)

# Order-book pricing (Polymarket gateway: ~11 calls per burst, then 429 with Retry-After ~10 s)
BOOK_TIMEOUT = 5.0         # seconds per /book request (a healthy one answers in < 0.1 s)
BOOK_RETRIES = 3           # retries after a 429/5xx/timeout, then the leg is "price unverified"
MAX_RETRY_WAIT = 10.0      # cap on any single Retry-After / backoff wait
PRICING_DEADLINE = 60.0    # seconds per pricing run; books not read by then are "price unverified"
PRICING_ABANDON = 4.0      # stop pricing a refresh nobody has polled for this long (the UI polls every ~1.5 s)
