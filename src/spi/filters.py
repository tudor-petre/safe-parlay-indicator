"""Optional filters (SPEC.md "Filters"). Pure functions: plain data in, plain data out.

Each check returns True (flag applies), False (it doesn't) or None (no data to tell: e.g. Statz had
no projection or the schedule call failed). Flags are always computed and shown; a filter toggle
only decides whether flagged rows are hidden. A row is never hidden on a None.
"""

from collections.abc import Iterable
from statistics import mean, pstdev

import pandas as pd

from spi import config
from spi.matching import normalize
from spi.models import Game, Injury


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


def injury_flagged(status: str, statuses: Iterable[str]) -> bool | None:
    """None when his status is Unknown (the team's injury report didn't load)."""
    return None if status == "Unknown" else status in set(statuses)


def tough_matchup(stat: str, opponent: str, ranks: dict[str, int] | None, *, top_n: int) -> bool | None:
    """PTS leg against a top-`top_n` defence in fewest points allowed. Statz ranks no other stat allowed,
    so REB/AST/3PM legs are False (not applicable), never unknown."""
    if stat != "PTS":
        return False
    if ranks is None or opponent not in ranks:
        return None
    return ranks[opponent] <= top_n


def watch_reason(player: str, stat: str, watchlist) -> str | None:
    """The watchlist reason if (player, stat or "all") is listed, else None."""
    for name, what, reason in watchlist:
        if normalize(name) == normalize(player) and what in ("all", stat):
            return reason
    return None


def thin_cushion(avg: float | None, line: int, *, pct: float) -> bool | None:
    """Window average below line x (1 + pct): little room over the line (or already under it)."""
    return None if avg is None or pd.isna(avg) else avg < line * (1 + pct)


def bench(avg_minutes: float | None, *, threshold: float) -> bool | None:
    """Window average minutes below `threshold` (Statz has no starter field)."""
    return None if avg_minutes is None or pd.isna(avg_minutes) else avg_minutes < threshold


def teammates_out(slug: str, team: str, leaders: dict[str, list[str]], injuries: dict[str, list[Injury]]) -> list[str] | None:
    """Names of the team's top scorers (other than him) listed Out. None if either list is missing for the team."""
    if team not in leaders or team not in injuries:
        return None
    out = {i.slug: i.name for i in injuries[team] if i.status == "Out"}
    return [out[s] for s in leaders[team] if s != slug and s in out]


def injury_or_teammate(own: bool | None, mates: list[str] | None) -> bool | None:
    """Own status flagged, or a top teammate Out. Otherwise unknown if either check can't run."""
    return True if own or mates else (None if own is None or mates is None else False)


def best_leg_per_game(df: pd.DataFrame, rank_by: str) -> pd.Series:
    """True for the single highest-`rank_by` row of each game (ties: first row). Display only."""
    if not len(df):
        return pd.Series(dtype=bool)
    best = df.dropna(subset=[rank_by]).groupby("game_id")[rank_by].idxmax()
    return pd.Series(df.index.isin(best.to_numpy()), index=df.index)


def unpublished(projections: dict[str, list] | None, games: list[Game] | None) -> list[str]:
    """Flags Statz hasn't published data for on the whole slate: "projection" when the projection calls
    that loaded returned no player at all, "blowout" when no game has a win probability. A failed call
    is not "unpublished" (it stays a per-leg "?", listed under the Statz badge)."""
    out = []
    if projections and not any(projections.values()):
        out.append("projection")
    if games and all(g.away.win_probability is None and g.home.win_probability is None for g in games):
        out.append("blowout")
    return out


def flag_state(v) -> bool | None:
    """Normalize a flag cell (Python bool, numpy bool or None/NaN) to True / False / None."""
    return None if v is None or (isinstance(v, float) and pd.isna(v)) else bool(v)


FLAG_LABELS = {"injury": "injury", "watch": "watchlist", "matchup": "tough matchup", "cushion": "thin cushion",
               "bench": "bench", "minutes": "minutes", "b2b": "B2B", "blowout": "blowout", "projection": "proj<line"}


def add_flags(df: pd.DataFrame, *, games: list[Game] | None, played_yesterday: set[str] | None,
              minutes_ratio: float, minutes_max_std: float, blowout_threshold: float,
              projection_margin: float, injury_statuses: Iterable[str], def_ranks: dict[str, int] | None,
              leaders: dict[str, list[str]], injuries: dict[str, list[Injury]], cushion_pct: float,
              bench_minutes: float, matchup_top_n: int = config.MATCHUP_TOP_N, watchlist=config.WATCHLIST,
              slate_unpublished: Iterable[str] = ()) -> pd.DataFrame:
    """Adds flag_<name> columns (True / False / None) and a readable `flag_text` column ("?" = unknown),
    plus watch_reason, opp_def_rank and teammates_out for the explanations. Display only: p and edge untouched.
    Flags in `slate_unpublished` keep their None but leave flag_text (the header says it once instead)."""
    if not len(df):
        return df
    statuses = list(injury_statuses)
    off = list(slate_unpublished)
    mates = [teammates_out(s, t, leaders, injuries) for s, t in zip(df.statz_slug, df.team)]
    reasons = [watch_reason(n, s, watchlist) for n, s in zip(df.player, df.stat)]
    out = df.assign(
        watch_reason=reasons,
        slate_unpublished=[off] * len(df),
        opp_def_rank=[(def_ranks or {}).get(o) for o in df.opponent],
        teammates_out=mates,
        flag_watch=[r is not None for r in reasons],
        flag_matchup=[tough_matchup(s, o, def_ranks, top_n=matchup_top_n) for s, o in zip(df.stat, df.opponent)],
        flag_cushion=[thin_cushion(a, ln, pct=cushion_pct) for a, ln in zip(df.avg_stat, df.line)],
        flag_bench=[bench(a, threshold=bench_minutes) for a in df.avg_minutes],
        flag_minutes=[minutes_unstable(m, ratio=minutes_ratio, max_std=minutes_max_std) for m in df.recent_minutes],
        flag_b2b=[back_to_back(t, played_yesterday) for t in df.team],
        flag_blowout=[blowout_risk(t, games, threshold=blowout_threshold) for t in df.team],
        flag_projection=[projection_short(p, ln, margin=projection_margin) for p, ln in zip(df.projection, df.line)],
        flag_injury=[injury_or_teammate(injury_flagged(s, statuses), m) for s, m in zip(df.injury, mates)],
    )

    def text(r) -> str:
        parts = [label if flag_state(r[f"flag_{k}"]) else f"{label}?" for k, label in FLAG_LABELS.items()
                 if flag_state(r[f"flag_{k}"]) is not False
                 and not (k in off and flag_state(r[f"flag_{k}"]) is None)]
        if r.get("team_mismatch"):
            parts.append(f"team? Statz has {r.statz_team}")
        return ", ".join(parts)

    return out.assign(flag_text=[text(r) for _, r in out.iterrows()])


def apply_filters(df: pd.DataFrame, hide: Iterable[str]) -> pd.DataFrame:
    """Drop rows whose flag is True for every name in `hide` (e.g. {"minutes", "b2b"}). None never hides,
    except injury: a player whose own status is Unknown is hidden too, never passed as healthy."""
    if not len(df):
        return df
    keep = pd.Series(True, index=df.index)
    for name in hide:
        keep &= df[f"flag_{name}"].map(lambda v: flag_state(v) is not True)
        if name == "injury":
            keep &= df.injury.ne("Unknown")
    return df[keep]
