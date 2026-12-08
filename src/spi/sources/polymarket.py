"""Polymarket US public market-data API (no key) -> NBA player props. See docs/DATA_SOURCES.md."""

import json
import logging
import math
import threading
import time
from datetime import date, datetime, timedelta, timezone
from zoneinfo import ZoneInfo

import httpx

from spi import config
from spi.config import STATS
from spi.models import MarketState, Prop, Skipped

GATEWAY = "https://gateway.polymarket.us"
ET = ZoneInfo("America/New_York")

MARKET_TYPE_TO_STAT = {
    "basketball_player_points": "PTS",
    "basketball_player_rebounds": "REB",
    "basketball_player_assists": "AST",
    "basketball_player_threes": "3PM",
}
# Polymarket abbreviations that differ from the NBA-standard ones Statz uses.
TEAM_FIX = {"GS": "GSW", "NO": "NOP", "NY": "NYK", "PHO": "PHX", "SA": "SAS"}
DNP_LFMP = ("must participate in the game by taking the court", "otherwise, the market will settle to the last fair market price")


def team_abbr(raw: str) -> str:
    up = raw.upper()
    return TEAM_FIX.get(up, up)


def value_needed(line: float) -> int:
    """'10+' -> 10, 'over 9.5' -> 10."""
    return int(line) if line == int(line) else math.ceil(line)


def says_at_least(desc: str, line: float) -> bool:
    """YES must mean at least/over the line: "records 10 or more points", or "more than 9.5"."""
    n = f"{line:g}"
    return any(w in desc for w in (f" {n} or more ", f"more than {n} ", f"over {n} "))


def _quote(q: dict | None) -> float | None:
    return float(q["value"]) if q and q.get("value") not in (None, "") else None


RETRIES = 3


def _wait(r: httpx.Response, attempt: int) -> float:
    """429: the server's Retry-After; 5xx or no usable Retry-After: exponential backoff. Both capped."""
    try:
        wait = float(r.headers["retry-after"]) if r.status_code == 429 else 2**attempt
    except (KeyError, ValueError):
        wait = 2**attempt
    return min(wait, config.MAX_RETRY_WAIT)


log = logging.getLogger("spi.polymarket")

# One rate-limit pause shared by every thread: after a 429 nobody calls the gateway until it has passed,
# so overlapping refreshes wait together instead of tripping the limit for each other.
_pause_lock = threading.Lock()
_pause_until = 0.0


def _respect_pause() -> None:
    left = _pause_until - time.monotonic()
    if left > 0:
        time.sleep(left)


def _pause(seconds: float) -> None:
    global _pause_until
    with _pause_lock:
        _pause_until = max(_pause_until, time.monotonic() + seconds)


def _get(client: httpx.Client, path: str, retries: int = RETRIES, **params) -> dict:
    """GET with a capped number of retries on 429/5xx/timeouts; raises once they're used up."""
    for attempt in range(retries + 1):
        _respect_pause()
        try:
            r = client.get(path, params=params)
        except httpx.TimeoutException:
            log.warning("%s timed out (attempt %d/%d)", path, attempt + 1, retries + 1)
            if attempt == retries:
                raise
            continue
        if r.status_code != 429 and r.status_code < 500:
            break
        wait = _wait(r, attempt)
        if r.status_code == 429:
            _pause(wait)  # every thread waits it out, including after our last try
        if attempt == retries:
            break
        log.warning("%s -> %d, waiting %.1fs (attempt %d/%d)", path, r.status_code, wait, attempt + 1, retries + 1)
        if r.status_code != 429:
            time.sleep(wait)
    r.raise_for_status()
    return r.json()


def select_event_slugs(league: dict, day: date) -> list[str]:
    """Slugs of open NBA games whose tip-off falls on `day` in New York time."""
    return [
        e["slug"]
        for e in league.get("events", [])
        if e.get("active") and not e.get("closed")
        and datetime.fromisoformat(e["startTime"]).astimezone(ET).date() == day
    ]


def next_slate(league: dict, now: datetime) -> date:
    """Today (New York) if any of today's games hasn't tipped off yet, otherwise tomorrow."""
    today = now.astimezone(ET).date()
    starts = [datetime.fromisoformat(e["startTime"]) for e in league.get("events", [])]
    return today if any(s.astimezone(ET).date() == today and s > now for s in starts) else today + timedelta(days=1)


def default_slate_date(now: datetime | None = None) -> date:
    """The app's default date: the next slate with games not yet started (one league call)."""
    with httpx.Client(base_url=GATEWAY, timeout=30) as c:
        return next_slate(_get(c, "/v2/leagues/nba/events", limit=50), now or datetime.now(timezone.utc))


def parse_event(event: dict, now: datetime) -> tuple[list[Prop], list[Skipped]]:
    """Turn one /v1/events/slug/{slug} payload into Props. In-scope markets that fail go to Skipped."""
    props, skipped = [], []
    teams = {team_abbr(t["abbreviation"]) for t in event.get("teams", [])}
    for m in event.get("markets", []):
        stat = MARKET_TYPE_TO_STAT.get(m.get("sportsMarketType"))
        if stat not in STATS:
            continue  # other market types (spreads, PRA, steals, ...) are out of scope, not failures
        slug = m.get("slug", "?")

        def skip(reason: str):
            skipped.append(Skipped(slug=slug, reason=reason, game_id=event.get("slug")))

        desc = m.get("description") or ""
        name = (m.get("metadata") or {}).get("playerName")
        sides = m.get("marketSides") or []
        team = team_abbr(sides[0]["team"]["abbreviation"]) if sides and sides[0].get("team") else None
        tip_off = datetime.fromisoformat(m.get("gameStartTime") or event["startTime"]).astimezone(timezone.utc)
        ask = _quote(m.get("bestAskQuote"))
        bid = _quote(m.get("bestBidQuote"))

        if not m.get("active") or m.get("closed") or m.get("status") != "MARKET_STATUS_OPEN":
            skip(f"market not open ({m.get('status')})")
        elif tip_off <= now:
            skip("game already started: in-game prices aren't comparable to pre-game streaks")
        elif not name:
            skip("no metadata.playerName")
        elif team not in teams or len(teams) != 2:
            skip(f"player team {team!r} not one of the game's teams {sorted(teams)}")
        elif m.get("line") is None:
            skip("no line")
        elif not says_at_least(desc, float(m["line"])):
            skip("rules text doesn't say YES = at least/over the line")
        elif ask is None:
            skip("no YES ask (nobody selling)")
        else:
            props.append(Prop(
                player_name=name,
                team=team,
                opponent=next(iter(teams - {team})),
                game_id=event["slug"],
                tip_off=tip_off,
                stat=stat,
                line=value_needed(float(m["line"])),
                yes_best_ask=ask,
                yes_best_bid=bid,
                spread=round(ask - bid, 4) if bid is not None else None,
                market_slug=slug,
                market_url=f"https://polymarket.us/sports/nba/{event['slug']}",
                rules_text=desc,
                dnp_rule="LFMP" if all(p in desc for p in DNP_LFMP) else "UNKNOWN",
            ))
    return props, skipped


def fetch_nba_props(
    day: date, client: httpx.Client | None = None, now: datetime | None = None
) -> tuple[list[Prop], list[Skipped]]:
    """Open PTS/REB/AST/3PM props for NBA games on `day` (New York date).

    Raises if the game list can't be fetched; a single game that fails becomes a Skipped entry.
    """
    if client is None:
        with httpx.Client(base_url=GATEWAY, timeout=30) as c:
            return fetch_nba_props(day, c, now)
    slugs, offset = [], 0
    while True:  # league list is sorted by start time; page until past `day`
        page = _get(client, "/v2/leagues/nba/events", limit=50, offset=offset)
        events = page.get("events", [])
        slugs += select_event_slugs(page, day)
        if len(events) < 50 or datetime.fromisoformat(events[-1]["startTime"]).astimezone(ET).date() > day:
            break
        offset += 50

    now = now or datetime.now(timezone.utc)
    props, skipped = [], []
    for slug in slugs:
        try:
            event = _get(client, f"/v1/events/slug/{slug}")["event"]
        except (httpx.HTTPError, KeyError, ValueError) as e:
            skipped.append(Skipped(slug=slug, reason=f"game fetch failed: {e}", game_id=slug))
            continue
        p, s = parse_event(event, now)
        props += p
        skipped += s
    return props, skipped


def parse_book(payload: dict) -> dict[str, list[tuple[float, float]]]:
    """/v1/markets/{slug}/book -> YES order book levels: bids high->low, asks (offers) low->high, as (price, contracts)."""
    md = payload["marketData"]

    def levels(rows):
        return [(float(r["px"]["value"]), float(r["qty"])) for r in rows or []]

    return {"bids": sorted(levels(md.get("bids")), reverse=True), "asks": sorted(levels(md.get("offers")))}


def fetch_book(slug: str) -> dict[str, list[tuple[float, float]]]:
    """Order depth for one market (one call; the gateway allows ~11 per burst). Raises on failure."""
    with httpx.Client(base_url=GATEWAY, timeout=config.BOOK_TIMEOUT) as c:
        t = time.monotonic()
        try:
            return parse_book(_get(c, f"/v1/markets/{slug}/book", retries=config.BOOK_RETRIES))
        finally:
            log.info("book %s: %.2fs", slug, time.monotonic() - t)


def parse_event_state(event: dict) -> tuple[str, dict[str, MarketState]]:
    """/v1/events/slug/{slug} -> (period, {market slug: result}). Period is "NS" before tip-off, "FT" at the end
    (in-game values unverified). outcomePrices only means the result once the market is RESOLVED; while open
    it holds quotes. Resolved YES/NO = ["1","0"] hit, ["0","1"] miss, anything else = void at the YES price."""
    out = {}
    for m in event.get("markets", []):
        if m.get("status") != "MARKET_STATUS_RESOLVED":
            out[m.get("slug", "?")] = MarketState(status="open")
            continue
        yes = float(json.loads(m["outcomePrices"])[0])
        out[m["slug"]] = MarketState(status="hit") if yes == 1 else MarketState(status="miss") if yes == 0 \
            else MarketState(status="void", price=yes)
    return event.get("period") or "", out


def fetch_event_state(slug: str) -> tuple[str, dict[str, MarketState]]:
    """One game's period and market results (one call). Raises on failure."""
    with httpx.Client(base_url=GATEWAY, timeout=config.BOOK_TIMEOUT) as c:
        return parse_event_state(_get(c, f"/v1/events/slug/{slug}", retries=config.BOOK_RETRIES)["event"])
