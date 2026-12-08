"""Safe Parlay Indicator — JSON API + the built web UI (web/dist). Read-only: never trades. Combos: only checks
and logs the legs the user ticked (never suggests or builds one).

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
from spi.board import SIMULATIONS, Board, build_board, error_effects, filter_and_rank, skipped_summary
from spi.filters import add_flags, apply_filters, best_leg_per_game
import spi.combos as combos_mod  # COMBOS_DIR read at call time (SPI_COMBOS_DIR / tests)
import spi.picks as picks_mod  # PICKS_PATH read at call time (SPI_PICKS_PATH / tests)
from spi.picks import load_picks, settle_pending, summary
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
    min_hit_rate: float = config.MIN_HIT_RATE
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
    min_streak: int = config.MIN_STREAK, max_price: float = config.MAX_PRICE,
    min_hit_rate: float = config.MIN_HIT_RATE, stat: str = "All",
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
                  min_streak=min_streak, max_price=max_price, min_hit_rate=min_hit_rate, stat=stat, rank_by=rank_by, hide=hide,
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
    ranked = apply_filters(filter_and_rank(df, min_streak=p.min_streak, max_price=p.max_price, min_hit_rate=p.min_hit_rate,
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
              "watch_reason", "slate_unpublished", "opp_def_rank", "teammates_out", "avg_stat", "avg_minutes", "team_mismatch", "match_method", "dnp_rule", "market_url",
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
        "games": games, "games_known": b.games is not None, "unpublished": b.unpublished,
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


# --- combos: the pre-bet checker and the log of combos already placed (only legs the user ticked) ---


class ManualRef(BaseModel):
    player: str
    stat: str
    line: int
    date: date
    statz_slug: str | None = None  # when the name matches several Statz players


class LegRef(BaseModel):
    """A ticked board leg (board_id + slug) or a manual leg."""
    board_id: str | None = None
    slug: str | None = None
    manual: ManualRef | None = None


def _manual(m: ManualRef) -> dict:
    try:
        return combos_mod.resolve_manual_leg(m.player, m.stat, m.line, m.date, m.statz_slug)
    except combos_mod.ManualLegError as e:
        raise HTTPException(422, str(e))


def _frozen(ref: LegRef, p: Params) -> tuple[dict, str]:
    """The leg as it is right now, read server-side (never from the browser), and its source."""
    if ref.manual:
        return _manual(ref.manual), "manual"
    if not (ref.board_id and ref.slug):
        raise HTTPException(422, "a leg is a board leg (board_id + slug) or a manual leg")
    r = _row(_board(ref.board_id), p, ref.slug)
    return {**r.to_dict(), "tip_off": r.tip_off.isoformat()}, "board"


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


class NewCombo(BaseModel):
    legs: list[LegRef]
    cost: float
    multiplier: float
    placed_at: datetime | None = None
    note: str = ""


@app.post("/api/combos")
def log_combo(req: NewCombo, p: P):
    legs = [_frozen(ref, p) for ref in req.legs]
    try:
        cid = combos_mod.add_combo(legs, req.cost, req.multiplier, req.placed_at or datetime.now(timezone.utc), note=req.note)
    except ValueError as e:
        raise HTTPException(422, str(e))
    return {"combo_id": cid, "message": f"Logged a {len(legs)}-leg combo: ${req.cost:.2f} at {req.multiplier:g}x"}


class ComboEdit(BaseModel):
    cost: float | None = None
    multiplier: float | None = None
    note: str | None = None


def _edit(fn, *args, **kw):
    try:
        fn(*args, **kw)
    except KeyError as e:
        raise HTTPException(404, str(e).strip("'\""))
    except ValueError as e:
        raise HTTPException(422, str(e))
    return {"ok": True}


@app.patch("/api/combos/{combo_id}")
def edit_combo(combo_id: str, req: ComboEdit):
    return _edit(combos_mod.edit_combo, combo_id, cost=req.cost, multiplier=req.multiplier, note=req.note)


@app.delete("/api/combos/{combo_id}")
def delete_combo(combo_id: str):
    return _edit(combos_mod.delete_combo, combo_id)


@app.delete("/api/combos/{combo_id}/legs/{leg_no}")
def remove_leg(combo_id: str, leg_no: int):
    return _edit(combos_mod.remove_leg, combo_id, leg_no)


@app.post("/api/combos/{combo_id}/legs")
def add_leg(combo_id: str, ref: LegRef, p: P):
    leg, source = _frozen(ref, p)
    return _edit(combos_mod.add_leg, combo_id, leg, source)


class Lfmp(BaseModel):
    lfmp: float | None  # the void leg's last fair market price, 0..1; null clears it


@app.put("/api/combos/{combo_id}/legs/{leg_no}/lfmp")
def set_lfmp(combo_id: str, leg_no: int, req: Lfmp):
    return _edit(combos_mod.set_lfmp, combo_id, leg_no, req.lfmp)


@app.post("/api/settle")
def settle():
    """Settle combo legs and any old single pick still pending, from Statz."""
    n_combo, err_combo = combos_mod.settle_pending()
    n_single, err_single = settle_pending(picks_mod.PICKS_PATH)
    return {"settled": n_combo + n_single, "errors": {**err_single, **err_combo}}


@app.get("/api/results")
def results(source: str = "all"):
    if source not in ("all", "combo", "single"):
        raise HTTPException(422, "source must be all, combo or single")
    combos, legs = combos_mod.load()
    single = load_picks(picks_mod.PICKS_PATH)
    cal = {c: _records(combos_mod.leg_calibration(legs, single, c, source).astype({"bucket": str})) for c in ("p_adj", "p_raw")}
    return {
        "paths": {"combos": str(combos_mod.combos_path()), "legs": str(combos_mod.legs_path()), "single": str(picks_mod.PICKS_PATH)},
        "summary": combos_mod.summary(combos) if len(combos) else None,
        "combos": _clean(combos_mod.view(combos, legs)),
        "calibration": cal, "source": source,
        "single": {"summary": summary(single), "picks": _records(single.sort_values("logged_at", ascending=False))} if len(single) else None,
    }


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
