"""End to end: Polymarket props + Statz stats -> one row per matched prop. UI-independent.

build_board(day) fetches everything once (one refresh); Board.score(...) recomputes the table from
that fetch, so changing k, m, the fee tier or near-miss tolerances never refetches.
"""

import asyncio
import logging
from collections import Counter
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta, timezone

import pandas as pd

from spi import config
from spi.analytics import STAT_FIELD, kalshi_fee, order_costs, prop_metrics
from spi.matching import confirm_teams, match_kalshi, match_props, needs_search
from spi.filters import teams_that_played, unpublished
from spi.models import Game, GameLog, Injury, KalshiProp, Match, Projection, Skipped, TeamGrid, Unmatched
from spi.sources.polymarket import fetch_book, fetch_nba_props
from spi.sources.kalshi import fetch_combo_events, fetch_nba_props as fetch_kalshi
from spi.sources.statz import Statz

log = logging.getLogger("spi.board")
UNKNOWN = "Unknown"  # injury status when the team's injury report failed to load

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
    kalshi: dict[str, KalshiProp] | None = None  # Polymarket slug -> same bet on Kalshi; None = Kalshi failed. Display only
    kalshi_counts: dict[str, int] = field(default_factory=dict)  # match outcome counts (Skipped tab)
    kalshi_skipped: list[Skipped] = field(default_factory=list)  # Kalshi markets that didn't parse
    kalshi_combo: set[str] | None = None  # Kalshi event tickers its combos accept; None = unknown
    played_yesterday: set[str] | None = None  # teams with a game the day before; None if unknown
    def_ranks: dict[str, int] | None = None  # team -> rank in fewest points allowed; None if the call failed
    leaders: dict[str, list[str]] = field(default_factory=dict)  # team -> top scorers' slugs (usage stand-in)
    books: dict[str, dict | str] = field(default_factory=dict)  # order books of legs opened in the detail panel, this refresh only

    def score(self, *, k: float = config.PRIOR_WEIGHT, m: float = config.PRIOR_MEAN,
              theta: float = config.FEE_TIERS[config.FEE_TIER], near_miss: dict[str, int] = config.NEAR_MISS,
              stake: float = config.STAKE) -> pd.DataFrame:
        return board_rows(self.matches, self.logs, self.grids, self.injuries, self.projections,
                          k=k, m=m, theta=theta, near_miss=near_miss, kalshi=self.kalshi, kalshi_combo=self.kalshi_combo,
                          stake=stake)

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
    def unpublished(self) -> list[str]:
        """Flags with no Statz data for the whole slate yet (see filters.unpublished)."""
        return unpublished(self.projections, self.games)

    @property
    def no_log(self) -> list[Match]:
        """Matched props left off the table because the player's game log failed (see errors)."""
        return [mt for mt in self.matches if mt.player.slug not in self.logs]


def board_rows(matches: list[Match], logs: dict[str, GameLog], grids: dict[str, TeamGrid],
               injuries: dict[str, list[Injury]], projections: dict[str, list[Projection]], *,
               k: float, m: float, theta: float, near_miss: dict[str, int] = config.NEAR_MISS,
               kalshi: dict[str, KalshiProp] | None = None, kalshi_combo: set[str] | None = None,
               stake: float = config.STAKE) -> pd.DataFrame:
    """Pure: join each match with its log and context. Matches without a log are left out (caller reports).
    Kalshi columns are display only (None = Kalshi unknown); they never touch p, edge or the order."""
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
            "avg_stat": sum(xs) / len(xs) if xs else None,
            "avg_minutes": sum(g.minutes for g in played) / len(played) if played else None,
            "recent": xs, "recent_minutes": [g.minutes for g in played], "recent_dates": [g.date for g in played],
            "dnps_last15": grid.dnp_count(slug) if grid else None,
            "injury": injury.status if injury else (  # no entry: Healthy only if his team's report was read
                "Healthy" if {p.team, mt.player.team} & injuries.keys() else UNKNOWN),
            "injury_note": injury.note if injury else "",
            "projection": projected,
            "proj_margin": projected - p.line if projected is not None else None,
            "team_mismatch": mt.team_mismatch, "statz_team": mt.player.team, "match_method": mt.method,
            "dnp_rule": p.dnp_rule, "market_url": p.market_url, "market_slug": p.market_slug,
            "statz_slug": slug, "game_id": p.game_id, "rules_text": p.rules_text,
        })
        rows[-1].update(kalshi_cols(kalshi, kalshi_combo, p.market_slug, p.yes_best_ask, theta, stake))
    df = pd.DataFrame(rows)
    return df.sort_values("edge_adj", ascending=False, ignore_index=True) if len(df) else df


def kalshi_cols(kalshi: dict[str, KalshiProp] | None, combo: set[str] | None, slug: str, poly_ask: float,
                theta: float, stake: float) -> dict:
    """Pure: the Kalshi comparison for one leg. kalshi_status: "matched", "no market", or "?" (Kalshi failed).
    cheaper_on compares the same whole number of contracts bought with `stake` on each venue, each with its
    own fee rounding (analytics.order_costs); None when Kalshi is missing or the stake buys no contract."""
    k = (kalshi or {}).get(slug)
    fee = kalshi_fee(k.yes_ask, k.fee_multiplier) if k else None
    order = order_costs(stake, poly_ask, theta, k.yes_ask, k.fee_multiplier) if k else None
    return {"kalshi_status": "?" if kalshi is None else "matched" if k else "no market",
            "kalshi_ticker": k.ticker if k else None, "kalshi_ask": k.yes_ask if k else None,
            "kalshi_bid": k.yes_bid if k else None, "kalshi_fee": fee, "kalshi_cost": k.yes_ask + fee if k else None,
            "kalshi_dnp_rule": k.dnp_rule if k else None, "cheaper_on": order["cheaper"] if order else None,
            "stake": stake, "stake_contracts": order["contracts"] if order else None,
            "stake_polymarket": order["polymarket"] if order else None, "stake_kalshi": order["kalshi"] if order else None,
            "kalshi_combo_ok": (k.event_ticker in combo) if k and combo is not None else None}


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
        leaders = await s.scoring_leaders(teams)
        try:
            b.def_ranks = await s.points_allowed_ranks()
        except Exception as e:  # only the matchup flag needs it: it shows "?"
            b.errors["points allowed ranks"] = _err_text(e)
    today, yesterday = schedule[day.isoformat()], schedule[(day - timedelta(days=1)).isoformat()]
    b.games = None if isinstance(today, str) else today
    b.played_yesterday = None if isinstance(yesterday, str) else teams_that_played(yesterday)
    b.errors |= {**_errs("scoring leaders", leaders), **_errs("schedule", schedule), **_errs("team roster", grids), **_errs("search", searched), **_errs("game log", logs),
                **_errs("injuries", injuries), **_errs("projections", projections)}
    b.logs, b.grids, b.injuries, b.projections = _ok(logs), _ok(grids), _ok(injuries), _ok(projections)
    b.leaders = _ok(leaders)
    b.matches = confirm_teams(matched, {slug: log.team for slug, log in b.logs.items()})


def error_effects(errors: dict[str, str], matches: list[Match], day: date) -> dict[str, str]:
    """Pure: for each Statz error key ("<what> <key>"), what it leaves out or unknown ("?") on the board."""
    by_team = Counter(mt.prop.team for mt in matches)
    by_slug = Counter(mt.player.slug for mt in matches)
    out = {}
    for k in errors:
        what = next((w for w in _EFFECTS if k == w or k.startswith(w + " ")), None)
        key = k[len(what) + 1:] if what else ""
        legs = f"{by_team[key]} {key} legs"
        out[k] = {
            "points allowed ranks": "matchup flag ? on every leg",
            "game log": f"{by_slug[key]} props of {key} left off the board",
            "team roster": f"{key} names matched by search only; DNPs (last 15) ? on {legs}",
            "search": f"{key}'s props unmatched, not on the board",
            "injuries": f"injury report not read for {key}: injury Unknown, injury flag ? on {legs}",
            "projections": f"projection flag ? on {legs}",
            "scoring leaders": f"teammates-out flag ? on {legs}",
            "schedule": ("blowout flag ? on every leg; game list missing" if key == day.isoformat()
                         else "back-to-back flag ? on every leg"),
        }.get(what, "effect not mapped")
    return out


_EFFECTS = ("points allowed ranks", "game log", "team roster", "search", "injuries", "projections",
            "scoring leaders", "schedule")


def filter_and_rank(df: pd.DataFrame, *, min_streak: int, max_price: float, stats, rank_by: str) -> pd.DataFrame:
    """Pure: always-on filters (max price on the ask alone), ranked by `rank_by`, Out players last."""
    if not len(df):
        return df
    f = df[(df.streak >= min_streak) & (df.ask <= max_price) & df.stat.isin(stats)]
    return (f.assign(_out=f.injury.eq("Out")).sort_values(["_out", rank_by], ascending=[True, False])
             .drop(columns="_out").reset_index(drop=True))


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
    "kalshi_down": "Kalshi's market request fails (prices show ?)",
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


def _fetch_kalshi(day: date, props, b: Board, simulate: frozenset[str]) -> None:
    """Kalshi prices for the same bets (display only). A failure is a red Kalshi source and "?" per leg."""
    b.sources["Kalshi"] = None
    try:
        if "kalshi_down" in simulate:
            raise SimulatedOutage("simulated outage (SPI_DEBUG=kalshi_down)")
        kprops, b.kalshi_skipped = fetch_kalshi(day)
        b.kalshi, b.kalshi_counts = match_kalshi(props, kprops)
    except Exception as e:
        b.sources["Kalshi"] = _err_text(e)
        log.warning("Kalshi down for %s: %s", day, b.sources["Kalshi"])
        return
    try:
        b.kalshi_combo = fetch_combo_events()
    except Exception as e:  # only combo support needs it: it shows "?"
        log.warning("Kalshi combo list failed: %s", _err_text(e))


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
            log.warning("Statz down for %s: %s", day, b.sources["Statz"])
        for k, effect in error_effects(b.errors, b.matches, day).items():
            log.warning("Statz call failed [%s] %s -> %s", k, b.errors[k], effect)
        _fetch_kalshi(day, props, b, simulate)
    if "out_player" in simulate:
        _simulate_out(b)
    return b
