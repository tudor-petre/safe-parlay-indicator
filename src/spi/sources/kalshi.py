"""Kalshi public market-data API (no key) -> NBA player props, for price comparison only. See
docs/DATA_SOURCES.md "Kalshi".

Display only: Kalshi prices never feed p, edge, filters or ranking. Kalshi's Developer Agreement limits API
use to facilitating a member's own Kalshi trading (the user is a member, decided 2026-12-08): data is kept
only within one refresh, never logged or shared, and no real Kalshi response is committed (tests use
synthetic fixtures).
"""

import re
from datetime import date, datetime

import httpx

from spi import config
from spi.models import KalshiProp, Skipped
from spi.sources.polymarket import _get

BASE = "https://api.elections.kalshi.com/trade-api/v2"
SERIES = {"KXNBAPTS": "PTS", "KXNBAREB": "REB", "KXNBAAST": "AST", "KXNBA3PT": "3PM"}
STAT_WORD = {"PTS": "points", "REB": "rebounds", "AST": "assists", "3PM": "threes"}
COMBO_COLLECTION = "KXMVESPORTSMULTIGAMEEXTENDED-R"  # multi-game combos: YES only if every leg is YES
DNP_FAIR = "settles to a fair price"
_TITLE = re.compile(r"^(?P<name>[^:]+): (?P<n>\d+)\+ (?P<word>\w+)$")
_EVENT = re.compile(r"^(?P<yy>\d\d)(?P<mon>[A-Z]{3})(?P<dd>\d\d)(?P<teams>[A-Z]{6})$")


def _price(x) -> float | None:
    return float(x) if x not in (None, "") else None


def event_game(event_ticker: str) -> tuple[date, str, str] | None:
    """KXNBAPTS-26DEC08BOSATL -> (2026-12-08, "BOS", "ATL") = (date, away, home); None if not that shape."""
    parts = event_ticker.split("-")
    m = _EVENT.match(parts[1]) if len(parts) == 2 else None
    if not m:
        return None
    day = datetime.strptime(f"{m['yy']}{m['mon'].title()}{m['dd']}", "%y%b%d").date()
    return day, m["teams"][:3], m["teams"][3:]


def parse_market(m: dict, stat: str, fee_multiplier: float) -> KalshiProp | Skipped:
    """One /markets row -> a KalshiProp, or Skipped with the reason. Never guesses a line, player or team."""
    ticker = m.get("ticker", "?")

    def skip(reason: str) -> Skipped:
        return Skipped(slug=ticker, reason=reason, game_id=m.get("event_ticker"))

    game = event_game(m.get("event_ticker", ""))
    t = _TITLE.match(m.get("title", ""))
    ask = _price(m.get("yes_ask_dollars"))
    if game is None:
        return skip(f"event ticker {m.get('event_ticker')!r} isn't <date><away><home>")
    if m.get("strike_type") != "greater":
        return skip(f"strike_type {m.get('strike_type')!r}, not 'greater'")
    if not t or t["word"] != STAT_WORD[stat]:
        return skip(f"title {m.get('title')!r} isn't '<player>: N+ {STAT_WORD[stat]}'")
    line = int(t["n"])
    if m.get("floor_strike") is None or float(m["floor_strike"]) + 0.5 != line:
        return skip(f"title says {line}+ but floor_strike is {m.get('floor_strike')}")
    day, away, home = game
    segs = ticker.split("-")
    team = next((x for x in (away, home) if len(segs) == 4 and segs[2].startswith(x)), None)
    if team is None:
        return skip("player's team in the ticker isn't one of the game's teams")
    if ask is None or not 0 < ask < 1:
        return skip("no YES ask")
    return KalshiProp(
        ticker=ticker, event_ticker=m["event_ticker"], player_name=t["name"].strip(), team=team,
        opponent=home if team == away else away, game_date=day, stat=stat, line=line, yes_ask=ask,
        yes_bid=_price(m.get("yes_bid_dollars")), ask_size=_price(m.get("yes_ask_size_fp")),
        fee_multiplier=fee_multiplier, dnp_rule="fair price" if DNP_FAIR in (m.get("rules_secondary") or "") else "UNKNOWN")


def fetch_nba_props(day: date, client: httpx.Client | None = None) -> tuple[list[KalshiProp], list[Skipped]]:
    """Open PTS/REB/AST/3PM props on Kalshi for games on `day`. Raises if a series can't be read."""
    if client is None:
        with httpx.Client(base_url=BASE, timeout=config.BOOK_TIMEOUT) as c:
            return fetch_nba_props(day, c)
    props, skipped = [], []
    for series, stat in SERIES.items():
        mult = float(_get(client, f"/series/{series}")["series"].get("fee_multiplier") or 1)
        cursor = None
        while True:
            page = _get(client, "/markets", series_ticker=series, status="open", limit=1000, **({"cursor": cursor} if cursor else {}))
            for m in page.get("markets", []):
                game = event_game(m.get("event_ticker", ""))
                if game and game[0] != day:
                    continue  # another slate
                out = parse_market(m, stat, mult)
                (props if isinstance(out, KalshiProp) else skipped).append(out)
            cursor = page.get("cursor")
            if not cursor:
                break
    return props, skipped


def fetch_combo_events(client: httpx.Client | None = None) -> set[str]:
    """Event tickers Kalshi's multi-game combos accept. Raises on failure (combo support then shows "?")."""
    if client is None:
        with httpx.Client(base_url=BASE, timeout=config.BOOK_TIMEOUT) as c:
            return fetch_combo_events(c)
    body = _get(client, f"/multivariate_event_collections/{COMBO_COLLECTION}")
    coll = body.get("multivariate_contract") or body
    return {e["ticker"] for e in coll.get("associated_events", [])}


SERIES_SLUG = {"KXNBAPTS": "nba-player-points", "KXNBAREB": "nba-player-rebounds", "KXNBAAST": "nba-player-assists",
               "KXNBA3PT": "nba-player-threes"}


def event_url(ticker: str) -> str | None:
    """Kalshi's web page for the game holding a market (it has no per-market page; the ticker picks the market).
    KXNBAREB-26DEC08BOSATL-...-2 -> https://kalshi.com/markets/kxnbareb/nba-player-rebounds/kxnbareb-26dec08bosatl"""
    parts = ticker.split("-")
    if len(parts) < 2 or parts[0] not in SERIES_SLUG:
        return None
    return f"https://kalshi.com/markets/{parts[0].lower()}/{SERIES_SLUG[parts[0]]}/{parts[0].lower()}-{parts[1].lower()}"
