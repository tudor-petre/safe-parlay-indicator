"""Leg settlement against Statz box scores, and the old single-pick log (data/picks.csv, history).
SPEC.md "Pick log". Combo legs (spi.combos) settle with the same rules.

Settlement of a leg, per Polymarket US rules (docs/DATA_SOURCES.md):
- game not final yet                       -> pending
- player's log has a row for the game date -> hit / miss on that box score (an early exit is a
  normal row with few minutes; a 0-minute row counts as not playing)
- no row, and the team's game grid already has that game -> void (LFMP): the player never took the
  court, the market settles at the last fair market price, P&L ~0, left out of hit rate,
  P&L-per-dollar and calibration
- otherwise                                -> pending (box score not in Statz yet; never guessed)
P&L per contract: hit = 1 - cost, miss = -cost, where cost = ask + fee paid at log time.
"""

import asyncio
import os
import tempfile
from collections.abc import Mapping
from datetime import date, datetime, timezone
from pathlib import Path

import pandas as pd

from spi.analytics import STAT_FIELD
from spi.models import Game, GameLog, TeamGrid
from spi.sources.polymarket import ET
from spi.sources.statz import Statz

# SPI_PICKS_PATH lets a test session use a scratch log instead of the real one.
PICKS_PATH = Path(os.environ.get("SPI_PICKS_PATH") or Path(__file__).resolve().parents[2] / "data" / "picks.csv")

LOGGED = ["logged_at", "game_id", "game_date", "tip_off", "player", "statz_slug", "team", "statz_team", "opponent",
          "stat", "line", "ask", "fee", "cost", "p_raw", "p_adj", "edge_raw", "edge_adj", "comfort", "streak",
          "hits", "games", "flags", "injury", "dnp_rule", "market_slug", "market_url"]
SETTLED = ["status", "actual", "minutes", "pnl", "settled_at", "note"]
COLUMNS = LOGGED + SETTLED
NUMERIC = ["line", "ask", "fee", "cost", "p_raw", "p_adj", "edge_raw", "edge_adj", "comfort", "streak", "hits",
           "games", "actual", "minutes", "pnl"]
PENDING, HIT, MISS, VOID = "pending", "hit", "miss", "void (LFMP)"


# --- the CSV ---


def new_pick(row: Mapping, now: datetime) -> dict:
    """A pick from one board row (after add_flags), frozen at the moment it was logged."""
    pick = {c: row.get(c) for c in LOGGED if c in row}
    tip = row["tip_off"]
    return {**pick, "logged_at": now.isoformat(), "game_date": tip.astimezone(ET).date().isoformat(),
            "tip_off": tip.isoformat(), "player": row["player"], "flags": row.get("flag_text", ""),
            "status": PENDING, "actual": None, "minutes": None, "pnl": None, "settled_at": None, "note": ""}


def load_csv(path: Path, columns: list[str], numeric: list[str]) -> pd.DataFrame:
    if not path.exists():
        return pd.DataFrame(columns=columns)
    df = pd.read_csv(path, dtype=str, keep_default_na=False).reindex(columns=columns, fill_value="")
    for c in numeric:
        df[c] = pd.to_numeric(df[c].mask(df[c] == ""), errors="coerce")
    return df


def save_csv(df: pd.DataFrame, path: Path, columns: list[str]) -> None:
    """Atomic: write a temp file next to it, then rename, so a crash never leaves a half-written log."""
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=path.parent, suffix=".tmp")
    try:
        with os.fdopen(fd, "w", newline="") as f:
            df.reindex(columns=columns).to_csv(f, index=False)
        os.replace(tmp, path)
    except BaseException:
        os.unlink(tmp)
        raise


def load_picks(path: Path = PICKS_PATH) -> pd.DataFrame:
    return load_csv(path, COLUMNS, NUMERIC)


def save_picks(df: pd.DataFrame, path: Path = PICKS_PATH) -> None:
    save_csv(df, path, COLUMNS)


def append_pick(pick: dict, path: Path = PICKS_PATH) -> bool:
    """False (and nothing written) if this market is already in the log."""
    df = load_picks(path)
    if pick["market_slug"] in set(df.market_slug):
        return False
    save_picks(pd.concat([df, pd.DataFrame([pick])], ignore_index=True), path)
    return True


# --- settlement (pure) ---


def game_final(games: list[Game] | None, team: str) -> bool | None:
    """Is `team`'s game on that date final? None if the schedule is unknown or the team isn't on it."""
    if games is None:
        return None
    for g in games:
        if team in (g.away.abbr, g.home.abbr):
            return g.status == "final"
    return None


def _grid_says_dnp(grid: TeamGrid | None, slug: str, day: date) -> bool:
    """The team's grid has the game (box score is in) and shows no minutes for the player."""
    if grid is None or day not in grid.dates:
        return False
    cells = grid.minutes.get(slug)  # not listed at all = fewer than 5 of the last 15 games
    return cells is None or cells[grid.dates.index(day)] is None


def settle(pick: Mapping, *, final: bool | None, log: GameLog | None, grid: TeamGrid | None) -> dict:
    """Settlement fields for one pick. Pure."""
    day = date.fromisoformat(pick["game_date"])
    if not final:
        return {"status": PENDING, "note": "game not final yet" if final is False else "game status unknown"}
    row = next((g for g in log.games if g.date == day), None) if log else None
    if row is not None and row.minutes > 0:
        actual = getattr(row, STAT_FIELD[pick["stat"]])
        hit = actual >= pick["line"]
        cost = pick.get("cost")  # blank for manual combo legs (no price): no per-leg P&L
        pnl = None if cost is None or pd.isna(cost) else (1 - cost) if hit else -cost
        return {"status": HIT if hit else MISS, "actual": actual, "minutes": row.minutes, "pnl": pnl, "note": ""}
    if row is not None or (log is not None and _grid_says_dnp(grid, pick["statz_slug"], day)):
        return {"status": VOID, "actual": None, "minutes": 0, "pnl": 0.0,
                "note": "did not play: settles at last fair market price (≈ refund at pre-news price)"}
    return {"status": PENDING, "note": "waiting for the box score in Statz"}


def summary(df: pd.DataFrame) -> dict:
    """Record and P&L. Voids are counted but excluded from hit rate, staked and P&L per $1."""
    done = df[df.status.isin([HIT, MISS])]
    staked = float(done.cost.sum())
    pnl = float(done.pnl.sum())
    return {"hits": int((df.status == HIT).sum()), "misses": int((df.status == MISS).sum()),
            "voids": int((df.status == VOID).sum()), "pending": int((df.status == PENDING).sum()),
            "hit_rate": float((done.status == HIT).mean()) if len(done) else None,
            "staked": staked, "pnl": pnl, "pnl_per_dollar": pnl / staked if staked else None}


BUCKETS = [0, 80, 85, 90, 95, 100.0001]  # percent; [80, 85) ... [95, 100]
LABELS = ["<80", "80–85", "85–90", "90–95", "95–100"]


def calibration(df: pd.DataFrame, col: str) -> pd.DataFrame:
    """Predicted (mean `col`) vs actual hit rate per bucket, settled hit/miss picks only."""
    done = df[df.status.isin([HIT, MISS]) & df[col].notna()]
    b = pd.cut(done[col] * 100, BUCKETS, right=False, labels=LABELS)
    g = done.assign(bucket=b, won=done.status.eq(HIT)).groupby("bucket", observed=False)
    out = pd.DataFrame({"picks": g.size(), "predicted": g[col].mean(), "actual": g.won.mean()})
    return out.reset_index()


# --- settlement (I/O) ---


async def _inputs(pending: pd.DataFrame):
    async with Statz() as s:
        schedules = await s.schedules(sorted({date.fromisoformat(d) for d in pending.game_date}))
        logs = await s.game_logs(pending.statz_slug)
        grids = await s.team_grids(pending.statz_team)
    return schedules, logs, grids


def settle_legs(df: pd.DataFrame, now: datetime) -> tuple[pd.DataFrame, int, dict[str, str]]:
    """Settle every pending leg (single pick or combo leg) whose game has tipped off. Returns (the updated
    frame, number settled, errors). If Statz can't be reached nothing changes; per-item failures leave
    those legs pending."""
    df = df.copy()
    due = df[(df.status == PENDING) & (pd.to_datetime(df.tip_off, utc=True) < now)]
    if due.empty:
        return df, 0, {}
    try:
        schedules, logs, grids = asyncio.run(_inputs(due))
    except BaseException as e:
        if isinstance(e, (KeyboardInterrupt, SystemExit)):
            raise
        while isinstance(e, BaseExceptionGroup) and len(e.exceptions) == 1:
            e = e.exceptions[0]
        return df, 0, {"Statz": f"{type(e).__name__}: {e}"}
    errors = {f"{what} {k}": v for what, res in (("schedule", schedules), ("game log", logs), ("team grid", grids))
              for k, v in res.items() if isinstance(v, str)}
    settled = 0
    for i, p in due.iterrows():
        games = schedules.get(p.game_date)
        log, grid = logs.get(p.statz_slug), grids.get(p.statz_team)
        out = settle(p, final=game_final(None if isinstance(games, str) else games, p.statz_team),
                     log=None if isinstance(log, str) else log, grid=None if isinstance(grid, str) else grid)
        if out["status"] != PENDING:
            out["settled_at"] = now.isoformat()
            settled += 1
        for k, v in out.items():
            if k in df.columns:
                df.loc[i, k] = v
    return df, settled, errors


def settle_pending(path: Path = PICKS_PATH, now: datetime | None = None) -> tuple[int, dict[str, str]]:
    """Settle the old single-pick log (history; nothing new is added to it)."""
    orig = load_picks(path)
    df, settled, errors = settle_legs(orig, now or datetime.now(timezone.utc))
    if not df.equals(orig):  # settled legs, or a pending leg's note changed
        save_picks(df, path)
    return settled, errors
