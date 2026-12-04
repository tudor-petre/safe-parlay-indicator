"""Optional filters (SPEC.md "Filters"). Pure functions: plain data in, plain data out.

Each check returns True (flag applies), False (it doesn't) or None (no data to tell: e.g. Statz had
no projection or the schedule call failed). Flags are always computed and shown; a filter toggle
only decides whether flagged rows are hidden. A row is never hidden on a None.
"""

from collections.abc import Iterable
from statistics import mean, pstdev

import pandas as pd

from spi.models import Game


def minutes_unstable(minutes: list[int], *, ratio: float, max_std: float) -> bool | None:
    """Minutes newest first. Unstable if the last-5 average < ratio × window average, or window std > max_std."""
    if not minutes:
        return None
    return mean(minutes[:5]) < ratio * mean(minutes) or pstdev(minutes) > max_std


def back_to_back(team: str, played_yesterday: set[str] | None) -> bool | None:
    return None if played_yesterday is None else team in played_yesterday


def teams_that_played(games: Iterable[Game]) -> set[str]:
    """Teams with a game on that date. Statz still says 'scheduled' for games in progress, so every
    listed game counts unless it was postponed or cancelled."""
    out = set()
    for g in games:
        if not any(w in g.status.lower() for w in ("postpon", "cancel")):
            out |= {g.away.abbr, g.home.abbr}
    return out


def blowout_risk(team: str, games: list[Game] | None, *, threshold: float) -> bool | None:
    """Either side of the player's game has a Statz win probability >= threshold (percent)."""
    if games is None:
        return None
    for g in games:
        if team in (g.away.abbr, g.home.abbr):
            probs = [p for p in (g.away.win_probability, g.home.win_probability) if p is not None]
            return max(probs) >= threshold if probs else None
    return None


def projection_short(projection: float | None, line: int, *, margin: float) -> bool | None:
    """Statz projection below the line + margin."""
    return None if projection is None or pd.isna(projection) else projection < line + margin


def injury_flagged(status: str, statuses: Iterable[str]) -> bool:
    return status in set(statuses)


def best_leg_per_game(df: pd.DataFrame, rank_by: str) -> pd.Series:
    """True for the single highest-`rank_by` row of each game (ties: first row). Display only."""
    if not len(df):
        return pd.Series(dtype=bool)
    best = df.dropna(subset=[rank_by]).groupby("game_id")[rank_by].idxmax()
    return pd.Series(df.index.isin(best.to_numpy()), index=df.index)


def flag_state(v) -> bool | None:
    """Normalize a flag cell (Python bool, numpy bool or None/NaN) to True / False / None."""
    return None if v is None or (isinstance(v, float) and pd.isna(v)) else bool(v)


FLAG_LABELS = {"minutes": "minutes", "b2b": "B2B", "blowout": "blowout", "projection": "proj<line", "injury": "injury"}


def add_flags(df: pd.DataFrame, *, games: list[Game] | None, played_yesterday: set[str] | None,
              minutes_ratio: float, minutes_max_std: float, blowout_threshold: float,
              projection_margin: float, injury_statuses: Iterable[str]) -> pd.DataFrame:
    """Adds flag_<name> columns (True / False / None) and a readable `flag_text` column ("?" = unknown)."""
    if not len(df):
        return df
    statuses = list(injury_statuses)
    out = df.assign(
        flag_minutes=[minutes_unstable(m, ratio=minutes_ratio, max_std=minutes_max_std) for m in df.recent_minutes],
        flag_b2b=[back_to_back(t, played_yesterday) for t in df.team],
        flag_blowout=[blowout_risk(t, games, threshold=blowout_threshold) for t in df.team],
        flag_projection=[projection_short(p, ln, margin=projection_margin) for p, ln in zip(df.projection, df.line)],
        flag_injury=[injury_flagged(s, statuses) for s in df.injury],
    )

    def text(r) -> str:
        parts = [label if flag_state(r[f"flag_{k}"]) else f"{label}?" for k, label in FLAG_LABELS.items()
                 if flag_state(r[f"flag_{k}"]) is not False]
        if r.get("team_mismatch"):
            parts.append(f"team? Statz has {r.statz_team}")
        return ", ".join(parts)

    return out.assign(flag_text=[text(r) for _, r in out.iterrows()])


def apply_filters(df: pd.DataFrame, hide: Iterable[str]) -> pd.DataFrame:
    """Drop rows whose flag is True for every name in `hide` (e.g. {"minutes", "b2b"}). None never hides."""
    if not len(df):
        return df
    keep = pd.Series(True, index=df.index)
    for name in hide:
        keep &= df[f"flag_{name}"].map(lambda v: flag_state(v) is not True)
    return df[keep]
