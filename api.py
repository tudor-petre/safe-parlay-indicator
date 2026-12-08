"""Safe Parlay Indicator — JSON API + the built web UI (web/dist). Read-only: never trades. Combos: only checks
and tracks the legs the user ticked (never suggests or builds one).

    uv run python api.py        # builds the frontend if needed, then serves http://localhost:8000

Every board, filter, checker and tracker number comes from the spi package; this file only serves it.
Each refresh (POST /api/boards) is a fresh fetch kept in memory under its id, so re-scoring with other
filters never refetches. The only cache across refreshes is the live tracker's (spi.tracker), by design.
"""

import json
import os
import subprocess
import sys
import uuid
from collections import OrderedDict
from datetime import date, datetime, timezone
from pathlib import Path
from typing import Annotated

import pandas as pd
from fastapi import Depends, FastAPI, HTTPException, Query
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

from spi import config
from spi.board import SIMULATIONS, Board, build_board, error_effects, filter_and_rank, skipped_summary
from spi.filters import add_flags, apply_filters, best_leg_per_game
import spi.combos as combos_mod
from spi.tracker import TrackerCache
from spi.sources.polymarket import ET, default_slate_date

ROOT = Path(__file__).resolve().parent
WEB = ROOT / "web"
SIMULATE = frozenset(s for s in os.environ.get("SPI_DEBUG", "").split(",") if s)  # debug only, off by default
KEEP_BOARDS = 6  # recent refreshes kept in memory (several tabs / dates)

app = FastAPI(title="Safe Parlay Indicator", docs_url="/api/docs", openapi_url="/api/openapi.json")
_boards: "OrderedDict[str, Board]" = OrderedDict()


# --- helpers ---


def _records(df: pd.DataFrame) -> list[dict]:
    """DataFrame -> JSON-safe dicts (NaN -> null, timestamps -> ISO)."""
    return json.loads(df.to_json(orient="records", date_format="iso")) if len(df) else []


def _clean(o):
    """Plain dicts/lists -> JSON-safe: NaN -> null (CSV blanks load as NaN)."""
    if isinstance(o, dict):
        return {k: _clean(v) for k, v in o.items()}
    if isinstance(o, list):
        return [_clean(v) for v in o]
    return None if isinstance(o, float) and o != o else o


def _board(board_id: str) -> Board:
    if board_id not in _boards:
        raise HTTPException(404, "This refresh has expired; press Refresh.")
    return _boards[board_id]


class Params(BaseModel):
    """Everything the user can tune. Defaults come from spi.config."""

    k: float = config.PRIOR_WEIGHT
    m: float = config.PRIOR_MEAN
    tier: str = config.FEE_TIER
    nm_pts: int = config.NEAR_MISS["PTS"]
    nm_reb: int = config.NEAR_MISS["REB"]
    nm_ast: int = config.NEAR_MISS["AST"]
    nm_3pm: int = config.NEAR_MISS["3PM"]
    min_streak: int = config.MIN_STREAK
    max_price: float = config.MAX_PRICE
    stat: str = "All"  # the pill: All / PTS / REB / AST / 3PM
    rank_by: str = "edge_adj"
    hide: list[str] = []  # flag names: injury, watch, matchup, cushion, bench, minutes, b2b, blowout, projection
    mins_ratio: float = config.MINUTES_RATIO
    mins_std: float = config.MINUTES_MAX_STD
    blowout: float = config.BLOWOUT_WIN_PROB
    proj_margin: float = config.PROJECTION_MARGIN
    cushion: float = config.CUSHION_PCT
    bench_min: float = config.BENCH_MINUTES
    inj: list[str] = list(config.INJURY_STATUSES)
    game: str | None = None  # "AWY-HOM" to show one game
    best: bool = False  # highlight best leg per game


def params(
    k: float = config.PRIOR_WEIGHT, m: float = config.PRIOR_MEAN, tier: str = config.FEE_TIER,
    nm_pts: int = config.NEAR_MISS["PTS"], nm_reb: int = config.NEAR_MISS["REB"],
    nm_ast: int = config.NEAR_MISS["AST"], nm_3pm: int = config.NEAR_MISS["3PM"],
    min_streak: int = config.MIN_STREAK, max_price: float = config.MAX_PRICE, stat: str = "All",
    rank_by: str = "edge_adj", hide: Annotated[list[str], Query()] = [],
    mins_ratio: float = config.MINUTES_RATIO, mins_std: float = config.MINUTES_MAX_STD,
    blowout: float = config.BLOWOUT_WIN_PROB, proj_margin: float = config.PROJECTION_MARGIN,
    cushion: float = config.CUSHION_PCT, bench_min: float = config.BENCH_MINUTES,
    inj: Annotated[list[str] | None, Query()] = None, game: str | None = None, best: bool = False,
) -> Params:
    if tier not in config.FEE_TIERS:
        raise HTTPException(422, f"unknown fee tier {tier!r}")
    if rank_by not in ("edge_adj", "edge_raw"):
        raise HTTPException(422, "rank_by must be edge_adj or edge_raw")
    if stat != "All" and stat not in config.STATS:
        raise HTTPException(422, f"stat must be All or one of {config.STATS}")
    return Params(k=k, m=m, tier=tier, nm_pts=nm_pts, nm_reb=nm_reb, nm_ast=nm_ast, nm_3pm=nm_3pm,
                  min_streak=min_streak, max_price=max_price, stat=stat, rank_by=rank_by, hide=hide,
                  mins_ratio=mins_ratio, mins_std=mins_std, blowout=blowout, proj_margin=proj_margin,
                  cushion=cushion, bench_min=bench_min,
                  inj=list(config.INJURY_STATUSES) if inj is None else inj, game=game, best=best)


P = Annotated[Params, Depends(params)]


def _flagged(b: Board, p: Params, df: pd.DataFrame) -> pd.DataFrame:
    return add_flags(df, games=b.games, played_yesterday=b.played_yesterday, minutes_ratio=p.mins_ratio,
                     minutes_max_std=p.mins_std, blowout_threshold=p.blowout, projection_margin=p.proj_margin,
                     injury_statuses=p.inj, def_ranks=b.def_ranks, leaders=b.leaders, injuries=b.injuries,
                     cushion_pct=p.cushion, bench_minutes=p.bench_min, slate_unpublished=b.unpublished)


def scored(b: Board, p: Params) -> tuple[pd.DataFrame, pd.DataFrame]:
    """(legs passing the always-on and hide filters, the legs shown for the pill/game selection)."""
    df = b.score(k=p.k, m=p.m, theta=config.FEE_TIERS[p.tier],
                 near_miss={"PTS": p.nm_pts, "REB": p.nm_reb, "AST": p.nm_ast, "3PM": p.nm_3pm})
    if not len(df):
        return df, df
    df = _flagged(b, p, df)
    ranked = apply_filters(filter_and_rank(df, min_streak=p.min_streak, max_price=p.max_price,
                                           stats=config.STATS, rank_by=p.rank_by), p.hide).reset_index(drop=True)
    if not len(ranked):
        return ranked, ranked
    ranked = ranked.assign(last10=_last10(ranked))
    shown = ranked if p.stat == "All" else ranked[ranked.stat == p.stat]
    if p.game:
        away, _, home = p.game.partition("-")
        shown = shown[shown.team.isin([away, home]) & shown.opponent.isin([away, home])]
    shown = shown.reset_index(drop=True)
    shown = shown.assign(best=best_leg_per_game(shown, p.rank_by) if p.best else False)
    return ranked, shown


def _last10(df: pd.DataFrame) -> list[list[bool]]:
    return [[bool(x >= ln) for x in xs[:10]] for xs, ln in zip(df.recent, df.line)]


LEG_FIELDS = ["player", "team", "opponent", "statz_team", "tip_off", "stat", "line", "ask", "bid", "spread", "fee",
              "cost", "edge_adj", "edge_raw", "p_adj", "p_raw", "streak", "streak_label", "safer", "hits", "games",
              "hit_rate", "comfort", "min_margin", "avg_margin", "near_misses", "std", "dnps_last15", "injury",
              "injury_note", "projection", "proj_margin", "flag_text", "flag_minutes", "flag_b2b", "flag_blowout",
              "flag_projection", "flag_injury", "flag_watch", "flag_matchup", "flag_cushion", "flag_bench",
              "watch_reason", "slate_unpublished", "opp_def_rank", "kalshi_status", "kalshi_ticker", "kalshi_url", "kalshi_ask", "kalshi_bid", "kalshi_fee", "kalshi_dnp_rule", "poly_unit", "kalshi_unit", "cheaper_on", "kalshi_combo_ok", "teammates_out", "avg_stat", "avg_minutes", "team_mismatch", "match_method", "dnp_rule", "market_url",
              "market_slug", "game_id", "last10"]


def _legs(df: pd.DataFrame) -> list[dict]:
    cols = [c for c in LEG_FIELDS + ["best"] if c in df.columns]
    return _records(df[cols]) if len(df) else []


def _row(b: Board, p: Params, slug: str) -> pd.Series:
    ranked, _ = scored(b, p)
    hit = ranked[ranked.market_slug == slug] if len(ranked) else ranked
    if not len(hit):  # leg filtered out by the current settings: score it without the filters
        df = b.score(k=p.k, m=p.m, theta=config.FEE_TIERS[p.tier])
        df = _flagged(b, p, df) if len(df) else df
        hit = df[df.market_slug == slug] if len(df) else df
        if not len(hit):
            raise HTTPException(404, f"no leg {slug} in this refresh")
        hit = hit.assign(last10=_last10(hit))
    return hit.iloc[0]


# --- endpoints ---


@app.get("/api/config")
def get_config():
    return {"stats": list(config.STATS), "fee_tiers": config.FEE_TIERS, "defaults": Params().model_dump(),
            "injury_statuses": ["Probable", "Questionable", "Day-To-Day", "Doubtful", "Out"],
            "streak_cap": config.STREAK_CAP, "matchup_top_n": config.MATCHUP_TOP_N, "teammate_top_n": config.TEAMMATE_TOP_N, "safer_streak": config.SAFER_STREAK, "simulations": {s: SIMULATIONS[s] for s in sorted(SIMULATE)}}


@app.get("/api/default-date")
def get_default_date():
    try:
        return {"date": default_slate_date().isoformat(), "error": None}
    except Exception as e:  # Polymarket down: today's date, and say why
        return {"date": datetime.now(ET).date().isoformat(), "error": f"{type(e).__name__}: {e}"}


class NewBoard(BaseModel):
    date: date


@app.post("/api/boards")
def new_board(req: NewBoard):
    """A fresh fetch of everything for one slate (one refresh)."""
    b = build_board(req.date, SIMULATE)
    board_id = uuid.uuid4().hex[:12]
    _boards[board_id] = b
    while len(_boards) > KEEP_BOARDS:
        _boards.popitem(last=False)
    return board_summary(board_id)


@app.get("/api/boards/{board_id}")
def board_summary(board_id: str):
    b = _board(board_id)
    unmatched: dict[tuple, int] = {}
    for u in b.unmatched:
        key = (u.prop.player_name, u.prop.team, u.reason)
        unmatched[key] = unmatched.get(key, 0) + 1
    for mt in b.no_log:
        key = (mt.prop.player_name, mt.prop.team, "game log failed, see Statz errors")
        unmatched[key] = unmatched.get(key, 0) + 1
    tips = {}
    for mt in b.matches:  # Polymarket tip-off per game, for games Statz lists without a start time
        tips.setdefault(frozenset((mt.prop.team, mt.prop.opponent)), mt.prop.tip_off)
    games = []
    for g in b.games or []:
        tip = g.start_time or tips.get(frozenset((g.away.abbr, g.home.abbr)))
        games.append({"key": f"{g.away.abbr}-{g.home.abbr}", "away": g.away.model_dump(), "home": g.home.model_dump(),
                      "status": g.status, "start_time": tip.isoformat() if tip else None,
                      "props": sum(1 for mt in b.matches if {mt.prop.team, mt.prop.opponent} == {g.away.abbr, g.home.abbr})})
    return {
        "id": board_id, "date": b.day.isoformat(), "fetched_at": b.fetched_at.isoformat(),
        "sources": b.sources, "statz_errors": b.errors, "statz_effects": error_effects(b.errors, b.matches, b.day), "prop_count": b.prop_count, "matched": len(b.matches),
        "games": games, "games_known": b.games is not None, "unpublished": b.unpublished, "kalshi_counts": b.kalshi_counts, "kalshi_skipped": len(b.kalshi_skipped),
        "skipped": skipped_summary(b.skipped), "skipped_count": len(b.skipped),
        "unmatched": [{"player": n, "team": t, "reason": r, "props": c} for (n, t, r), c in unmatched.items()],
        "simulations": {s: SIMULATIONS[s] for s in sorted(SIMULATE)},
    }


@app.get("/api/boards/{board_id}/legs")
def legs(board_id: str, p: P):
    b = _board(board_id)
    ranked, shown = scored(b, p)
    # Featured: best leg that isn't Out and has a positive edge; else none.
    top = ranked[(ranked.injury != "Out") & (pd.to_numeric(ranked[p.rank_by]) > 0)] if len(ranked) else ranked
    return {"total_matched": len(b.matches), "passing": len(ranked), "legs": _legs(shown),
            "featured": (_legs(top.head(1)) or [None])[0]}


@app.get("/api/boards/{board_id}/legs/{slug}")
def leg_detail(board_id: str, slug: str, p: P):
    b = _board(board_id)
    r = _row(b, p, slug)
    log = b.logs[r.statz_slug]
    field = {"PTS": "pts", "REB": "reb", "AST": "ast", "3PM": "fg3m"}[r.stat]
    games = [{"date": g.date.isoformat(), "opponent": g.opponent, "home": g.home, "min": g.minutes, "pts": g.pts,
              "reb": g.reb, "ast": g.ast, "fg3m": g.fg3m, "value": getattr(g, field),
              "hit": bool(getattr(g, field) >= int(r.line))} for g in log.games if g.minutes > 0]
    b.ensure_books([slug])  # read once per refresh, only for legs opened here
    book, leg = b.books[slug], _legs(pd.DataFrame([r]))[0]
    if isinstance(book, str):  # shown as an error in the panel; never invented
        return {"leg": leg, "games": games, "rules_text": r.rules_text, "depth": None, "depth_error": book}
    return {"leg": leg, "games": games, "rules_text": r.rules_text,
            "depth": {"asks": book["asks"][:8], "bids": book["bids"][:8]}, "depth_error": None}


# --- combos: the pre-bet checker and the live tracker (only legs the user ticked) ---


class ManualRef(BaseModel):
    player: str
    stat: str
    line: int
    date: date
    statz_slug: str | None = None  # when the name matches several Statz players


def _manual(m: ManualRef) -> dict:
    try:
        return combos_mod.resolve_manual_leg(m.player, m.stat, m.line, m.date, m.statz_slug)
    except combos_mod.ManualLegError as e:
        raise HTTPException(422, str(e))


@app.post("/api/manual-leg")
def manual_leg(m: ManualRef):
    """Resolve a manual leg in Statz (player, his game, p if the game hasn't started) for the checker or the form."""
    return _records(pd.DataFrame([_manual(m)]))[0]


class CheckReq(BaseModel):
    legs: list[dict]  # p_adj, team, opponent, and game_date or tip_off: the legs the user ticked
    multiplier: float | None = None


@app.post("/api/check")
def check(req: CheckReq):
    """Pre-bet checker: P(all hit), fair multiplier, EV per $1 and same-game games for exactly these legs."""
    if len(req.legs) < 2:
        raise HTTPException(422, "tick at least 2 legs")
    return combos_mod.check(req.legs, req.multiplier)


class PromptReq(BaseModel):
    legs: list[dict]  # the ticked legs as the checker holds them (board rows or manual legs)
    venue: str  # polymarket / kalshi


@app.post("/api/browser-prompt")
def browser_prompt(req: PromptReq):
    """A prompt for a browser agent to put exactly these legs on the venue's combo slip and stop before any stake."""
    try:
        return {"prompt": combos_mod.browser_prompt(req.legs, req.venue)}
    except combos_mod.PromptError as e:
        raise HTTPException(422, str(e))


class TrackLeg(BaseModel):
    """A ticked leg as the checker holds it. market_slug is empty for a manual leg (nothing to resolve it)."""
    game_id: str
    market_slug: str | None = None
    player: str
    team: str
    opponent: str
    stat: str
    line: int
    tip_off: str


class TrackReq(BaseModel):
    legs: list[TrackLeg]


_tracker = TrackerCache()  # one per process, shared by every tab: upstream calls at most once per TTL


@app.post("/api/tracker")
def tracker(req: TrackReq):
    """Live state of the ticked combo: games, each leg's progress and status (Polymarket results only)."""
    if not req.legs:
        raise HTTPException(422, "tick at least one leg")
    return _tracker.view([leg.model_dump() for leg in req.legs])


# --- the built web UI ---

class _Web(StaticFiles):
    """index.html is revalidated on every load, so a reload always gets the latest build (assets are content-hashed)."""
    async def get_response(self, path, scope):
        r = await super().get_response(path, scope)
        if r.media_type == "text/html":
            r.headers["Cache-Control"] = "no-cache"
        return r


if (WEB / "dist" / "index.html").exists():
    app.mount("/", _Web(directory=WEB / "dist", html=True), name="web")


def _build_frontend() -> None:
    """npm install (first run) and build when web/src, web/public or index.html is newer than web/dist."""
    index = WEB / "dist" / "index.html"
    if not (WEB / "node_modules").exists():
        subprocess.run(["npm", "install"], cwd=WEB, check=True)
    sources = [*(WEB / "src").rglob("*"), *(WEB / "public").rglob("*"), WEB / "index.html"]
    newest = max(f.stat().st_mtime for f in sources if f.is_file())
    if not index.exists() or index.stat().st_mtime < newest:
        subprocess.run(["npm", "run", "build"], cwd=WEB, check=True)


if __name__ == "__main__":
    import logging

    import uvicorn

    # gateway log: /book call times, 429 waits, timeouts (spi.polymarket)
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(name)s %(message)s", datefmt="%H:%M:%S")
    logging.getLogger("httpx").setLevel(logging.WARNING)  # one line per request drowns the gateway log

    if "--no-build" not in sys.argv:
        _build_frontend()
    port = int(os.environ.get("PORT", 8000))
    print(f"Safe Parlay Indicator on http://localhost:{port}")
    uvicorn.run("api:app", host="127.0.0.1", port=port)
