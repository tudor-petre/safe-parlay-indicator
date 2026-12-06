"""End to end: Polymarket props + Statz stats -> one row per matched prop. UI-independent.

build_board(day) fetches everything once (one refresh); Board.score(...) recomputes the table from
that fetch, so changing k, m, the fee tier or near-miss tolerances never refetches.
"""

import asyncio
import logging
import threading
import time
from collections import Counter
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta, timezone

import pandas as pd

from spi import config
from spi.analytics import STAT_FIELD, fill_for_stake, prop_metrics
from spi.matching import confirm_teams, match_props, needs_search
from spi.filters import teams_that_played
from spi.models import Game, GameLog, Injury, Match, Projection, Skipped, TeamGrid, Unmatched
from spi.sources.polymarket import fetch_book, fetch_nba_props
from spi.sources.statz import Statz

log = logging.getLogger("spi.pricing")


@dataclass
class Board:
    day: date
    fetched_at: datetime
    sources: dict[str, str | None]  # source -> error text, None if it worked
    prop_count: int = 0  # props Polymarket listed (before matching)
    skipped: list[Skipped] = field(default_factory=list)  # Polymarket markets that didn't parse
    unmatched: list[Unmatched] = field(default_factory=list)  # props with no Statz player
    errors: dict[str, str] = field(default_factory=dict)  # per-item Statz failures: "what" -> error
    matches: list[Match] = field(default_factory=list)
    logs: dict[str, GameLog] = field(default_factory=dict)
    grids: dict[str, TeamGrid] = field(default_factory=dict)
    injuries: dict[str, list[Injury]] = field(default_factory=dict)
    projections: dict[str, list[Projection]] = field(default_factory=dict)
    games: list[Game] | None = None  # the slate's games (win probabilities); None if the call failed
    played_yesterday: set[str] | None = None  # teams with a game the day before; None if unknown
    books: dict[str, dict | str] = field(default_factory=dict)  # market slug -> order book or error, this refresh only
    # background pricing (one worker per refresh): queue of slugs to read, best legs first
    _queue: list[str] = field(default_factory=list, repr=False)
    _cv: threading.Condition = field(default_factory=threading.Condition, repr=False)
    _worker: threading.Thread | None = field(default=None, repr=False)
    _last_poll: float = field(default=0.0, repr=False)

    def score(self, *, k: float = config.PRIOR_WEIGHT, m: float = config.PRIOR_MEAN,
              theta: float = config.FEE_TIERS[config.FEE_TIER], near_miss: dict[str, int] = config.NEAR_MISS) -> pd.DataFrame:
        return board_rows(self.matches, self.logs, self.grids, self.injuries, self.projections,
                          k=k, m=m, theta=theta, near_miss=near_miss)

    def price(self, slugs, wait: float = 0.0) -> None:
        """Queue order books to read in the background, in the given order (pass legs best-first), then wait
        up to `wait` seconds for them. Never blocks longer than that: callers show whatever is priced so far.
        Each call also marks the refresh as watched; a refresh nobody polls stops pricing (PRICING_ABANDON)."""
        slugs = list(dict.fromkeys(slugs))
        with self._cv:
            self._last_poll = time.monotonic()
            for s in slugs:
                if s not in self.books and s not in self._queue:
                    self._queue.append(s)
            if self._queue and not (self._worker and self._worker.is_alive()):
                log.info("pricing %d legs (%d books to read)", len(slugs), len(self._queue))
                self._worker = threading.Thread(target=self._price_loop, daemon=True, name="pricing")
                self._worker.start()
            if wait:
                self._cv.wait_for(lambda: all(s in self.books for s in slugs), timeout=wait)

    def _price_loop(self) -> None:
        start = time.monotonic()
        while True:
            with self._cv:
                if not self._queue:
                    log.info("pricing done in %.1fs", time.monotonic() - start)
                    return
                if time.monotonic() - self._last_poll > config.PRICING_ABANDON:
                    log.info("pricing stopped: nobody is watching this refresh (%d books left)", len(self._queue))
                    self._queue.clear()
                    return
                slug = self._queue[0]
            if time.monotonic() - start > config.PRICING_DEADLINE:
                book: dict | str = f"pricing took over {config.PRICING_DEADLINE:.0f}s"
            else:
                try:
                    book = fetch_book(slug)
                except Exception as e:  # timeout, retries used up, bad payload: the leg is "price unverified"
                    book = _err_text(e)
                    log.warning("book %s failed: %s", slug, book)
            with self._cv:
                self.books[slug] = book
                if slug in self._queue:
                    self._queue.remove(slug)
                self._cv.notify_all()

    def ensure_books(self, slugs) -> None:
        """Fetch the order book of each slug not yet fetched in this refresh, one call at a time
        (the gateway allows ~11 per burst; _get waits out 429s). Failures are kept as error text."""
        for slug in dict.fromkeys(slugs):
            if slug not in self.books:
                try:
                    self.books[slug] = fetch_book(slug)
                except Exception as e:
                    self.books[slug] = _err_text(e)

    @property
    def no_log(self) -> list[Match]:
        """Matched props left off the table because the player's game log failed (see errors)."""
        return [mt for mt in self.matches if mt.player.slug not in self.logs]


def board_rows(matches: list[Match], logs: dict[str, GameLog], grids: dict[str, TeamGrid],
               injuries: dict[str, list[Injury]], projections: dict[str, list[Projection]], *,
               k: float, m: float, theta: float, near_miss: dict[str, int] = config.NEAR_MISS) -> pd.DataFrame:
    """Pure: join each match with its log and context. Matches without a log are left out (caller reports)."""
    inj = {i.slug: i for team in injuries.values() for i in team}
    proj = {p.slug: p for team in projections.values() for p in team}
    rows = []
    for mt in matches:
        p, slug = mt.prop, mt.player.slug
        log = logs.get(slug)
        if log is None:
            continue
        played = [g for g in log.games if g.minutes > 0]  # newest first; DNP rows dropped
        xs = [getattr(g, STAT_FIELD[p.stat]) for g in played]
        projected = proj[slug].values.get(p.stat) if slug in proj else None
        grid = grids.get(mt.player.team)
        injury = inj.get(slug)
        rows.append({
            "player": p.player_name, "team": p.team, "opponent": p.opponent, "tip_off": p.tip_off,
            "stat": p.stat, "line": p.line, "ask": p.yes_best_ask, "bid": p.yes_best_bid, "spread": p.spread,
            **prop_metrics(xs, p.line, p.yes_best_ask, p.stat, k=k, m=m, theta=theta,
                           near_miss=near_miss, cap=config.STREAK_CAP, safer=config.SAFER_STREAK),
            "recent": xs, "recent_minutes": [g.minutes for g in played], "recent_dates": [g.date for g in played],
            "dnps_last15": grid.dnp_count(slug) if grid else None,
            "injury": injury.status if injury else "Healthy",
            "injury_note": injury.note if injury else "",
            "projection": projected,
            "proj_margin": projected - p.line if projected is not None else None,
            "team_mismatch": mt.team_mismatch, "statz_team": mt.player.team, "match_method": mt.method,
            "dnp_rule": p.dnp_rule, "market_url": p.market_url, "market_slug": p.market_slug,
            "statz_slug": slug, "game_id": p.game_id, "rules_text": p.rules_text,
        })
    df = pd.DataFrame(rows)
    return df.sort_values("edge_adj", ascending=False, ignore_index=True) if len(df) else df


def _ok(results: dict) -> dict:
    return {k: v for k, v in results.items() if not isinstance(v, str)}


def _errs(what: str, results: dict) -> dict[str, str]:
    return {f"{what} {k}": v for k, v in results.items() if isinstance(v, str)}


def _err_text(e: BaseException) -> str:
    while isinstance(e, BaseExceptionGroup) and len(e.exceptions) == 1:  # anyio wraps errors in groups
        e = e.exceptions[0]
    return f"{type(e).__name__}: {e}"


async def _fetch_stats(day: date, props, b: Board) -> None:
    teams = sorted({p.team for p in props} | {p.opponent for p in props})
    async with Statz() as s:
        grids = await s.team_grids(teams)
        rosters = {t: g.roster for t, g in _ok(grids).items()}
        searched = await s.search(needs_search(props, rosters))
        matched, b.unmatched = match_props(props, rosters, _ok(searched))
        logs = await s.game_logs(mt.player.slug for mt in matched)
        injuries = await s.injuries(teams)
        projections = await s.projections(day, teams)
        schedule = await s.schedules([day, day - timedelta(days=1)])
    today, yesterday = schedule[day.isoformat()], schedule[(day - timedelta(days=1)).isoformat()]
    b.games = None if isinstance(today, str) else today
    b.played_yesterday = None if isinstance(yesterday, str) else teams_that_played(yesterday)
    b.errors = {**_errs("schedule", schedule), **_errs("team roster", grids), **_errs("search", searched), **_errs("game log", logs),
                **_errs("injuries", injuries), **_errs("projections", projections)}
    b.logs, b.grids, b.injuries, b.projections = _ok(logs), _ok(grids), _ok(injuries), _ok(projections)
    b.matches = confirm_teams(matched, {slug: log.team for slug, log in b.logs.items()})


def filter_and_rank(df: pd.DataFrame, *, min_streak: int, max_price: float, stats, rank_by: str) -> pd.DataFrame:
    """Pure: always-on filters (max price on the ask alone), ranked by `rank_by`, Out players last."""
    if not len(df):
        return df
    f = df[(df.streak >= min_streak) & (df.ask <= max_price) & df.stat.isin(stats)]
    return (f.assign(_out=f.injury.eq("Out")).sort_values(["_out", rank_by], ascending=[True, False])
             .drop(columns="_out").reset_index(drop=True))


def with_fills(df: pd.DataFrame, books: dict[str, dict | str], *, stake: float, theta: float, rank_by: str) -> pd.DataFrame:
    """Pure: re-price each leg at the average fill for `stake` dollars (walking its ask book) and re-rank.

    `ask` stays the raw best ask. fee, cost and both edges move to the fill price. A book worth less
    than the stake makes the leg "thin" (priced at what it can fill); a book with no asks leaves the
    leg unpriced; a book that couldn't be fetched keeps best-ask numbers for reference, is flagged
    "price unverified" and ranks below every priced leg (Out players still last).
    """
    if not len(df):
        return df
    rows = []
    for _, r in df.iterrows():
        r = r.copy()
        book = books.get(r.market_slug)
        r["fill_price"] = r["fill_contracts"] = r["fillable"] = None
        r["thin"], r["book_error"] = False, None
        extra = ""
        if not isinstance(book, dict):
            r["book_error"] = book or "order book not fetched"
            extra = "price unverified"
        else:
            f = fill_for_stake(book["asks"], stake, theta)
            r["thin"] = not f["filled"]
            r["fillable"] = f["spent"]
            if f["avg_price"] is None:
                r["fee"] = r["cost"] = r["edge_raw"] = r["edge_adj"] = None
                extra = "thin: no asks"
            else:
                r["fill_price"], r["fill_contracts"] = f["avg_price"], f["contracts"]
                r["fee"] = f["fee_per_contract"]
                r["cost"] = f["avg_price"] + f["fee_per_contract"]
                r["edge_raw"] = None if pd.isna(r["p_raw"]) else r["p_raw"] - r["cost"]
                r["edge_adj"] = None if pd.isna(r["p_adj"]) else r["p_adj"] - r["cost"]
                if r["thin"]:
                    extra = f"thin: ${f['spent']:.2f} of ${stake:.0f}"
        r["flag_text"] = ", ".join(x for x in (r.get("flag_text") or "", extra) if x)
        rows.append(r)
    out = pd.DataFrame(rows)
    out[rank_by] = pd.to_numeric(out[rank_by])
    out = out.assign(_out=out.injury.eq("Out"), _unverified=out.book_error.notna())
    return (out.sort_values(["_out", "_unverified", rank_by], ascending=[True, True, False], na_position="last")
               .drop(columns=["_out", "_unverified"]).reset_index(drop=True))


def skipped_summary(skipped: list[Skipped]) -> list[str]:
    """Pure: one line per game for 'game already started', one line per other skipped market."""
    started = Counter(s.game_id for s in skipped if s.reason.startswith("game already started"))
    return ([f"{game}: {n} markets, game already started" for game, n in started.items()]
            + [f"{s.slug}: {s.reason}" for s in skipped if not s.reason.startswith("game already started")])


# Debug-only failure simulations (env SPI_DEBUG=a,b in the app). Each goes through the real code
# path the live failure would take; none is active unless asked for.
SIMULATIONS = {
    "polymarket_down": "Polymarket's game list request fails",
    "statz_down": "the Statz connection fails",
    "started_game": "the slate's first tip-off has passed (its markets are skipped as started)",
    "out_player": "the top leg at default filters is listed Out on the injury report",
}


class SimulatedOutage(ConnectionError):
    pass


def _simulate_out(b: Board) -> None:
    df = b.score()
    pick = df[(df.streak >= config.MIN_STREAK) & (df.ask <= config.MAX_PRICE)].head(1)
    if len(pick):
        r = pick.iloc[0]
        b.injuries.setdefault(r.statz_team, []).append(Injury(
            name=r.player, slug=r.statz_slug, team=r.statz_team, status="Out", return_date=None,
            note="SIMULATED (SPI_DEBUG=out_player), not a real injury report"))


def build_board(day: date, simulate: frozenset[str] = frozenset()) -> Board:
    """Fresh fetch of everything for one slate date (New York). Never raises: a source that fails
    is recorded in Board.sources, per-game/per-player failures in skipped/unmatched/errors.
    `simulate` (debug only) forces the failures in SIMULATIONS."""
    if unknown := set(simulate) - SIMULATIONS.keys():
        raise ValueError(f"unknown simulations {sorted(unknown)}; known: {sorted(SIMULATIONS)}")
    b = Board(day=day, fetched_at=datetime.now(timezone.utc), sources={"Polymarket": None, "Statz": None})
    try:
        if "polymarket_down" in simulate:
            raise SimulatedOutage("simulated outage (SPI_DEBUG=polymarket_down)")
        props, b.skipped = fetch_nba_props(day)
        if "started_game" in simulate and props:  # refetch as if just after the first tip-off
            props, b.skipped = fetch_nba_props(day, now=min(p.tip_off for p in props) + timedelta(minutes=1))
    except Exception as e:
        b.sources["Polymarket"] = _err_text(e)
        return b
    b.prop_count = len(props)
    if props:
        try:
            if "statz_down" in simulate:
                raise SimulatedOutage("simulated outage (SPI_DEBUG=statz_down)")
            asyncio.run(_fetch_stats(day, props, b))
        except BaseException as e:  # connection failures arrive as (Base)ExceptionGroups
            if isinstance(e, (KeyboardInterrupt, SystemExit)):
                raise
            b.sources["Statz"] = _err_text(e)
    if "out_player" in simulate:
        _simulate_out(b)
    return b
