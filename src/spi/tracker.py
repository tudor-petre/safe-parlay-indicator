"""Live combo tracker: the legs ticked in the combo checker, followed through their games. SPEC.md "Tracker".

Display only. A leg's status (hit / miss / void) comes from its Polymarket market result alone; live stats
from a LiveSource (none wired in yet) only move the progress bar, so a leg whose box score already shows the
line crossed stays pending until Polymarket resolves it.

One in-memory TrackerCache per server process, shared by every browser tab: an upstream call happens at most
once per TTL however many clients read it. The only cache that lives across refreshes (CLAUDE.md).
"""

import threading
import time
from collections.abc import Callable, Iterable, Mapping
from datetime import date

from spi.analytics import STAT_FIELD
from spi.matching import normalize
from spi.models import LiveGame, LiveStat, MarketState
from spi.sources.live import LiveSource, NullLiveSource
from spi.sources.polymarket import fetch_event_state, team_abbr

STATE_TTL_LIVE = 60.0  # s: Polymarket game/market state while the game is on or awaiting results
STATE_TTL_BEFORE = 300.0  # s: before tip-off
LIVE_TTL = 20.0  # s: live provider scoreboard and box scores while a game is live
FINAL = "FT"


# --- pure ---


def leg_state(leg: Mapping, market: MarketState | None, stat: LiveStat | None) -> dict:
    """One leg's status (from the market only) and progress (from live stats only, display)."""
    if not leg.get("market_slug"):
        status = "no market"  # a manual leg: nothing on Polymarket to resolve it
    elif market is None or market.status == "open":
        status = "pending"
    else:
        status = market.status
    value = getattr(stat, STAT_FIELD[leg["stat"]]) if stat else None
    line = int(leg["line"])
    progress = 1.0 if status == "hit" else (min(value / line, 1.0) if value is not None else None)
    return {"player": leg["player"], "team": leg["team"], "stat": leg["stat"], "line": line,
            "market_slug": leg.get("market_slug") or None, "status": status, "value": value, "progress": progress,
            "void_price": market.price if market and market.status == "void" else None}


def combo_status(statuses: list[str], periods: Iterable[str]) -> str:
    """lost on any miss; won when every leg hit; settles at LFMP when all resolved with a void; else live / not started."""
    if "miss" in statuses:
        return "lost"
    if statuses and all(s == "hit" for s in statuses):
        return "won"
    if statuses and all(s in ("hit", "void") for s in statuses):
        return "settles at LFMP"
    if statuses and all(s in ("hit", "void", "no market") for s in statuses):
        return "can't resolve (manual leg)"
    return "live" if any(p and p != "NS" for p in periods) else "not started"


def matchup(game_id: str, legs: list[Mapping]) -> tuple[str, str]:
    """(away, home): from a Polymarket event slug nba-{away}-{home}-YYYY-MM-DD, else the first leg's teams."""
    parts = game_id.split("-")
    if game_id.startswith("nba-") and len(parts) == 6:
        return team_abbr(parts[1]), team_abbr(parts[2])
    return legs[0]["team"], legs[0]["opponent"]


# --- the shared cache (I/O) ---


class TrackerCache:
    """Lazy TTL cache of Polymarket event state (and live provider data). Thread-safe; `clock` for tests."""

    def __init__(self, fetch_state: Callable[[str], tuple[str, dict[str, MarketState]]] = fetch_event_state,
                 live: LiveSource | None = None, clock: Callable[[], float] = time.monotonic):
        self._fetch, self._live, self._clock = fetch_state, live or NullLiveSource(), clock
        self._lock = threading.Lock()
        self._events: dict[str, dict] = {}  # slug -> {"value": (period, markets) | None, "at", "error", "error_at"}
        self._scores: dict[str, dict] = {}  # ISO day -> same shape, value = list[LiveGame]
        self._boxes: dict[str, dict] = {}  # provider game id -> same shape, value = {name: LiveStat}

    @staticmethod
    def _last(e: dict) -> float:
        return max(t for t in (e.get("at"), e.get("error_at")) if t is not None)

    def _get(self, store: dict, key: str, fetch: Callable[[], object], ttl: float | None, now: float) -> dict:
        """Entry for `key`, refetched when older than `ttl` (None = never again). Failure keeps the last good value."""
        e = store.get(key)
        if e is None or (ttl is not None and now - self._last(e) >= ttl):
            try:
                e = {"value": fetch(), "at": now, "error": None, "error_at": None}
            except Exception as ex:  # unofficial or flaky upstream: keep showing the last good data, marked stale
                e = {**(e or {"value": None, "at": None}), "error": f"{type(ex).__name__}: {ex}", "error_at": now}
            store[key] = e
        return e

    def _state_ttl(self, e: dict | None, slugs: list[str]) -> float | None:
        if e is None or e["value"] is None:
            return STATE_TTL_LIVE
        period, markets = e["value"]
        if period == FINAL and all(markets.get(s, MarketState(status="open")).status != "open" for s in slugs):
            return None  # final and every tracked market resolved: done
        return STATE_TTL_BEFORE if period == "NS" else STATE_TTL_LIVE

    def view(self, legs: list[Mapping]) -> dict:
        """Games (grouped by event) with each leg's state, and the combo status."""
        now = self._clock()
        groups: dict[str, list[Mapping]] = {}
        for leg in legs:
            groups.setdefault(str(leg["game_id"]), []).append(leg)
        games, statuses, periods = [], [], []
        with self._lock:  # one fetch per key at a time; readers wait and then share the result
            for gid, mine in groups.items():
                away, home = matchup(gid, mine)
                slugs = [l["market_slug"] for l in mine if l.get("market_slug")]
                state = (self._get(self._events, gid, lambda: self._fetch(gid),
                                   self._state_ttl(self._events.get(gid), slugs), now) if slugs else None)
                period, markets = state["value"] if state and state["value"] else ("", {})
                live = self._live_game(str(mine[0].get("tip_off", ""))[:10], away, home, now)
                box = self._box(live, now) if live else {}
                rows = [leg_state(l, markets.get(l.get("market_slug")), box.get(normalize(l["player"]))) for l in mine]
                statuses += [r["status"] for r in rows]
                periods.append(period)
                games.append({
                    "game_id": gid, "away": away, "home": home, "period": period,
                    "live_status": live.status if live else None,
                    "score": [live.away_score, live.home_score] if live and live.away_score is not None else None,
                    "final": period == FINAL or bool(live and live.final),
                    "stale": _stale(state, now), "legs": rows})
        return {"status": combo_status(statuses, periods), "games": games,
                "hit": statuses.count("hit"), "legs": len(statuses),
                "done": all(g["final"] for g in games) and "pending" not in statuses}

    def _live_game(self, day: str, away: str, home: str, now: float) -> LiveGame | None:
        if not day:
            return None
        e = self._get(self._scores, day, lambda: self._live.get_live_games(date.fromisoformat(day)), LIVE_TTL, now)
        return next((g for g in e["value"] or [] if {g.away, g.home} == {away, home}), None)

    def _box(self, game: LiveGame, now: float) -> dict[str, LiveStat]:
        cached = self._boxes.get(game.game_id)
        e = self._get(self._boxes, game.game_id, lambda: self._live.get_box_score(game.game_id),
                      None if cached and cached.get("final") else LIVE_TTL, now)
        if e["at"] == now and e["error"] is None:
            e["final"] = game.final  # fetched after the final whistle: never needed again
        return e["value"] or {}


def _stale(e: dict | None, now: float) -> dict | None:
    """None when the last fetch worked; else the error, and the age of the data still shown (None if none)."""
    if e is None or e["error"] is None:
        return None
    return {"error": e["error"], "age_s": round(now - e["at"]) if e["at"] is not None else None}
