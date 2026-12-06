"""Safe Parlay Indicator — JSON API + the built web UI (web/dist). Read-only: never trades, never builds combos.

    uv run python api.py        # builds the frontend if needed, then serves http://localhost:8000

Every board, filter, pick and settlement number comes from the spi package; this file only serves it.
Each refresh (POST /api/boards) is a fresh fetch kept in memory under its id, so re-scoring with other
filters never refetches; nothing is cached across refreshes.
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
from spi.board import SIMULATIONS, Board, build_board, filter_and_rank, skipped_summary, with_fills
from spi.filters import add_flags, apply_filters, best_leg_per_game
import spi.picks as picks_mod  # PICKS_PATH read at call time (SPI_PICKS_PATH / tests)
from spi.picks import append_pick, calibration, load_picks, new_pick, settle_pending, summary
from spi.sources.polymarket import ET, default_slate_date

ROOT = Path(__file__).resolve().parent
WEB = ROOT / "web"
SIMULATE = frozenset(s for s in os.environ.get("SPI_DEBUG", "").split(",") if s)  # debug only, off by default
KEEP_BOARDS = 6  # recent refreshes kept in memory (several tabs / dates)
LEGS_WAIT = 1.0  # seconds a legs request waits for pricing before answering with what's priced so far

app = FastAPI(title="Safe Parlay Indicator", docs_url="/api/docs", openapi_url="/api/openapi.json")
_boards: "OrderedDict[str, Board]" = OrderedDict()


# --- helpers ---


def _records(df: pd.DataFrame) -> list[dict]:
    """DataFrame -> JSON-safe dicts (NaN -> null, timestamps -> ISO)."""
    return json.loads(df.to_json(orient="records", date_format="iso")) if len(df) else []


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
    hide: list[str] = []  # minutes, b2b, blowout, projection, injury
    mins_ratio: float = config.MINUTES_RATIO
    mins_std: float = config.MINUTES_MAX_STD
    blowout: float = config.BLOWOUT_WIN_PROB
    proj_margin: float = config.PROJECTION_MARGIN
    inj: list[str] = list(config.INJURY_STATUSES)
    game: str | None = None  # "AWY-HOM" to show one game
    best: bool = False  # highlight best leg per game
    stake: float = config.STAKE  # dollars per leg: fee and edge use the average fill for this stake


def params(
    k: float = config.PRIOR_WEIGHT, m: float = config.PRIOR_MEAN, tier: str = config.FEE_TIER,
    nm_pts: int = config.NEAR_MISS["PTS"], nm_reb: int = config.NEAR_MISS["REB"],
    nm_ast: int = config.NEAR_MISS["AST"], nm_3pm: int = config.NEAR_MISS["3PM"],
    min_streak: int = config.MIN_STREAK, max_price: float = config.MAX_PRICE, stat: str = "All",
    rank_by: str = "edge_adj", hide: Annotated[list[str], Query()] = [],
    mins_ratio: float = config.MINUTES_RATIO, mins_std: float = config.MINUTES_MAX_STD,
    blowout: float = config.BLOWOUT_WIN_PROB, proj_margin: float = config.PROJECTION_MARGIN,
    inj: Annotated[list[str] | None, Query()] = None, game: str | None = None, best: bool = False,
    stake: float = config.STAKE,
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
                  inj=list(config.INJURY_STATUSES) if inj is None else inj, game=game, best=best, stake=stake)


P = Annotated[Params, Depends(params)]


def scored(b: Board, p: Params, wait: float = 0.0) -> tuple[pd.DataFrame, pd.DataFrame, dict]:
    """(legs passing the always-on and hide filters, the legs shown for the pill/game selection, pricing progress).

    Order books are read in the background, best legs first; only legs whose book has been read (or failed,
    "price unverified") are returned, so the board fills in as pricing goes. `wait`: seconds to wait first."""
    df = b.score(k=p.k, m=p.m, theta=config.FEE_TIERS[p.tier],
                 near_miss={"PTS": p.nm_pts, "REB": p.nm_reb, "AST": p.nm_ast, "3PM": p.nm_3pm})
    if not len(df):
        return df, df, {"done": 0, "total": 0}
    df = add_flags(df, games=b.games, played_yesterday=b.played_yesterday, minutes_ratio=p.mins_ratio,
                   minutes_max_std=p.mins_std, blowout_threshold=p.blowout, projection_margin=p.proj_margin,
                   injury_statuses=p.inj)
    ranked = apply_filters(filter_and_rank(df, min_streak=p.min_streak, max_price=p.max_price,
                                           stats=config.STATS, rank_by=p.rank_by), p.hide).reset_index(drop=True)
    # price the legs that passed at the fill for the stake (each order book read once per refresh)
    b.price(ranked.market_slug, wait=wait)
    pricing = {"done": int(ranked.market_slug.isin(b.books).sum()), "total": len(ranked)}
    ranked = with_fills(ranked[ranked.market_slug.isin(b.books)], b.books, stake=p.stake,
                        theta=config.FEE_TIERS[p.tier], rank_by=p.rank_by)
    if not len(ranked):
        return ranked, ranked, pricing
    ranked = ranked.assign(last10=[[bool(x >= ln) for x in xs[:10]] for xs, ln in zip(ranked.recent, ranked.line)])
    shown = ranked if p.stat == "All" else ranked[ranked.stat == p.stat]
    if p.game:
        away, _, home = p.game.partition("-")
        shown = shown[shown.team.isin([away, home]) & shown.opponent.isin([away, home])]
    shown = shown.reset_index(drop=True)
    shown = shown.assign(best=best_leg_per_game(shown, p.rank_by) if p.best else False)
    return ranked, shown, pricing


LEG_FIELDS = ["player", "team", "opponent", "statz_team", "tip_off", "stat", "line", "ask", "bid", "spread", "fee",
              "cost", "edge_adj", "edge_raw", "p_adj", "p_raw", "streak", "streak_label", "safer", "hits", "games",
              "hit_rate", "comfort", "min_margin", "avg_margin", "near_misses", "std", "dnps_last15", "injury",
              "injury_note", "projection", "proj_margin", "flag_text", "flag_minutes", "flag_b2b", "flag_blowout",
              "flag_projection", "flag_injury", "team_mismatch", "match_method", "dnp_rule", "market_url",
              "market_slug", "game_id", "last10", "fill_price", "fill_contracts", "fillable", "thin", "book_error"]


def _legs(df: pd.DataFrame) -> list[dict]:
    cols = [c for c in LEG_FIELDS + ["best"] if c in df.columns]
    return _records(df[cols]) if len(df) else []


def _row(b: Board, p: Params, slug: str) -> pd.Series:
    b.ensure_books([slug])  # this leg must be priced even if background pricing hasn't reached it
    ranked, _, _ = scored(b, p)
    hit = ranked[ranked.market_slug == slug] if len(ranked) else ranked
    if not len(hit):  # leg filtered out by the current settings: score it without the filters
        df = b.score(k=p.k, m=p.m, theta=config.FEE_TIERS[p.tier])
        df = add_flags(df, games=b.games, played_yesterday=b.played_yesterday, minutes_ratio=p.mins_ratio,
                       minutes_max_std=p.mins_std, blowout_threshold=p.blowout, projection_margin=p.proj_margin,
                       injury_statuses=p.inj) if len(df) else df
        hit = df[df.market_slug == slug] if len(df) else df
        if not len(hit):
            raise HTTPException(404, f"no leg {slug} in this refresh")
        b.ensure_books([slug])
        hit = with_fills(hit, b.books, stake=p.stake, theta=config.FEE_TIERS[p.tier], rank_by=p.rank_by)
        hit = hit.assign(last10=[[bool(x >= ln) for x in xs[:10]] for xs, ln in zip(hit.recent, hit.line)])
    return hit.iloc[0]


# --- endpoints ---


@app.get("/api/config")
def get_config():
    return {"stats": list(config.STATS), "fee_tiers": config.FEE_TIERS, "defaults": Params().model_dump(),
            "injury_statuses": ["Probable", "Questionable", "Day-To-Day", "Doubtful", "Out"],
            "streak_cap": config.STREAK_CAP, "safer_streak": config.SAFER_STREAK, "simulations": {s: SIMULATIONS[s] for s in sorted(SIMULATE)}}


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
        "sources": b.sources, "statz_errors": b.errors, "prop_count": b.prop_count, "matched": len(b.matches),
        "games": games, "games_known": b.games is not None,
        "skipped": skipped_summary(b.skipped), "skipped_count": len(b.skipped),
        "unmatched": [{"player": n, "team": t, "reason": r, "props": c} for (n, t, r), c in unmatched.items()],
        "simulations": {s: SIMULATIONS[s] for s in sorted(SIMULATE)},
    }


@app.get("/api/boards/{board_id}/legs")
def legs(board_id: str, p: P):
    b = _board(board_id)
    ranked, shown, pricing = scored(b, p, wait=LEGS_WAIT)
    # Featured: best leg that isn't Out, has a verified (order-book) price and a positive edge; else none.
    # Only picked once every leg is priced, so it can't change under the user.
    done = pricing["done"] == pricing["total"]
    top = ranked[(ranked.injury != "Out") & ranked.book_error.isna() & (pd.to_numeric(ranked[p.rank_by]) > 0)] if len(ranked) else ranked
    featured = top.head(1) if done else top.head(0)
    return {"total_matched": len(b.matches), "passing": pricing["total"], "legs": _legs(shown),
            "featured": (_legs(featured) or [None])[0], "pricing": pricing}


@app.get("/api/boards/{board_id}/legs/{slug}")
def leg_detail(board_id: str, slug: str, p: P):
    b = _board(board_id)
    r = _row(b, p, slug)
    log = b.logs[r.statz_slug]
    field = {"PTS": "pts", "REB": "reb", "AST": "ast", "3PM": "fg3m"}[r.stat]
    games = [{"date": g.date.isoformat(), "opponent": g.opponent, "home": g.home, "min": g.minutes, "pts": g.pts,
              "reb": g.reb, "ast": g.ast, "fg3m": g.fg3m, "value": getattr(g, field),
              "hit": bool(getattr(g, field) >= int(r.line))} for g in log.games if g.minutes > 0]
    b.ensure_books([slug])  # already fetched for any leg on the board
    book, leg = b.books[slug], _legs(pd.DataFrame([r]))[0]
    if isinstance(book, str):  # shown as an error in the panel; never invented
        return {"leg": leg, "games": games, "rules_text": r.rules_text, "depth": None, "depth_error": book}
    return {"leg": leg, "games": games, "rules_text": r.rules_text,
            "depth": {"asks": book["asks"][:8], "bids": book["bids"][:8]}, "depth_error": None}


@app.post("/api/boards/{board_id}/legs/{slug}/pick")
def log_pick(board_id: str, slug: str, p: P):
    r = _row(_board(board_id), p, slug)
    logged = append_pick(new_pick(r, datetime.now(timezone.utc)), picks_mod.PICKS_PATH)
    return {"logged": logged, "message": f"Logged {r.player} {r.stat} {r.line}+ at {r.cost:.3f}" if logged
            else "Already in the pick log"}


@app.post("/api/settle")
def settle():
    settled, errors = settle_pending(picks_mod.PICKS_PATH)
    return {"settled": settled, "errors": errors}


@app.get("/api/results")
def results():
    picks = load_picks(picks_mod.PICKS_PATH)
    if picks.empty:
        return {"path": str(picks_mod.PICKS_PATH), "summary": None, "calibration": None, "picks": []}
    view = picks.sort_values("logged_at", ascending=False)
    return {"path": str(picks_mod.PICKS_PATH), "summary": summary(picks),
            "calibration": {c: _records(calibration(picks, c).astype({"bucket": str})) for c in ("p_adj", "p_raw")},
            "picks": _records(view)}


# --- the built web UI ---

if (WEB / "dist" / "index.html").exists():
    app.mount("/", StaticFiles(directory=WEB / "dist", html=True), name="web")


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

    # pricing log: legs to price, each /book call's time, 429 waits, failures (spi.pricing, spi.polymarket)
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(name)s %(message)s", datefmt="%H:%M:%S")
    logging.getLogger("httpx").setLevel(logging.WARNING)  # one line per request drowns the pricing log

    if "--no-build" not in sys.argv:
        _build_frontend()
    port = int(os.environ.get("PORT", 8000))
    print(f"Safe Parlay Indicator on http://localhost:{port}")
    uvicorn.run("api:app", host="127.0.0.1", port=port)
