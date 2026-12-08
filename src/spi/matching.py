"""Map Polymarket props to Statz players by name + team. Pure functions, no I/O.

Order tried for each (player name, Polymarket team):
1. exact normalized name on the prop's team roster
2. alias (known nickname) on the prop's team roster
3. same last name, one first name a prefix of the other ("Herb" / "Herbert"), unique on that roster
4. exact normalized name on another slate team's roster  -> team_mismatch
5. exact normalized name among Statz search results       -> team_mismatch if his team differs
Otherwise the prop is unmatched, with the reason.
"""

import re
import unicodedata
from collections import Counter
from collections.abc import Iterable
from zoneinfo import ZoneInfo

from spi.models import KalshiProp, Match, Prop, StatzPlayer, Unmatched

SUFFIXES = {"jr", "sr", "ii", "iii", "iv", "v"}
# Nicknames that aren't a first-name prefix; both sides are mapped, so direction doesn't matter.
ALIASES = {
    "bones hyland": "nahshon hyland",
    "moe wagner": "moritz wagner",
    "kj martin": "kenyon martin",
}


def _base(name: str) -> str:
    s = unicodedata.normalize("NFKD", name).encode("ascii", "ignore").decode().lower()
    s = re.sub(r"[.'’`]", "", s)
    s = re.sub(r"[^a-z]+", " ", s)
    return " ".join(w for w in s.split() if w not in SUFFIXES)


def normalize(name: str) -> str:
    """'Tomas Vidović' -> 'tomas vidovic', 'Dane Holt Jr.' -> 'dane holt', 'R.J.' -> 'rj'."""
    key = _base(name)
    return ALIASES.get(key, key)


def _prefix_match(name: str, roster: list[StatzPlayer]) -> list[StatzPlayer]:
    first, _, last = normalize(name).partition(" ")
    out = []
    for p in roster:
        pf, _, pl = normalize(p.name).partition(" ")
        if pl == last and pf != first and (pf.startswith(first) or first.startswith(pf)):
            out.append(p)
    return out


def resolve(name: str, team: str, rosters: dict[str, list[StatzPlayer]],
            searched: list[StatzPlayer] | None = None) -> tuple[StatzPlayer | None, str]:
    """Returns (player, method) or (None, reason)."""
    key = normalize(name)
    roster = rosters.get(team, [])
    hits = [p for p in roster if normalize(p.name) == key]
    if len(hits) == 1:
        return hits[0], "exact" if _base(name) == _base(hits[0].name) else "alias"
    if len(hits) > 1:
        return None, f"ambiguous on {team}: {[p.name for p in hits]}"
    hits = _prefix_match(name, roster)
    if len(hits) == 1:
        return hits[0], "first-name prefix"
    if len(hits) > 1:
        return None, f"ambiguous nickname on {team}: {[p.name for p in hits]}"
    hits = [p for t, r in rosters.items() if t != team for p in r if normalize(p.name) == key]
    if len(hits) == 1:
        return hits[0], "other team"
    hits = [p for p in (searched or []) if normalize(p.name) == key]
    if len(hits) == 1:
        return hits[0], "search"
    if len(hits) > 1:  # same name on several teams: trust the one on the prop's team only
        same = [p for p in hits if p.team == team]
        return (same[0], "search") if len(same) == 1 else (None, f"ambiguous in search: {[(p.name, p.team) for p in hits]}")
    where = f"{team} roster" + (" or Statz search" if searched is not None else "")
    return None, f"no Statz player named {name!r} on the {where}"


def needs_search(props: Iterable[Prop], rosters: dict[str, list[StatzPlayer]]) -> list[str]:
    """Player names the rosters can't resolve; look these up with Statz search."""
    return list(dict.fromkeys(p.player_name for p in props if resolve(p.player_name, p.team, rosters)[0] is None))


def match_props(props: Iterable[Prop], rosters: dict[str, list[StatzPlayer]],
                searched: dict[str, list[StatzPlayer]] | None = None) -> tuple[list[Match], list[Unmatched]]:
    matched, unmatched = [], []
    for prop in props:
        player, how = resolve(prop.player_name, prop.team, rosters, (searched or {}).get(prop.player_name))
        if player is None:
            unmatched.append(Unmatched(prop=prop, reason=how))
        else:
            matched.append(Match(prop=prop, player=player, method=how, team_mismatch=player.team != prop.team))
    return matched, unmatched


def confirm_teams(matches: Iterable[Match], current_team: dict[str, str]) -> list[Match]:
    """Re-check team_mismatch against each player's current team (slug -> team, from his game log).

    A roster only says who played for a team in its last 15 games; a traded player can still be on
    his old team's roster, so the game log's team is the one that counts.
    """
    out = []
    for m in matches:
        team = current_team.get(m.player.slug, m.player.team)
        out.append(m.model_copy(update={"player": m.player.model_copy(update={"team": team}),
                                        "team_mismatch": team != m.prop.team}))
    return out


_ET = ZoneInfo("America/New_York")


def match_kalshi(props: Iterable[Prop], kalshi: Iterable[KalshiProp]) -> tuple[dict[str, KalshiProp], dict[str, int]]:
    """Polymarket props -> the Kalshi market for the very same bet, keyed by Polymarket market slug.

    Exact only: same game (date + both teams), same team, same normalized name, same stat, same line. Two
    Kalshi players whose names normalize alike on that team count as ambiguous: unmatched, never guessed.
    Counts: matched, and why each other prop didn't match; plus Kalshi markets left unmatched.
    """
    kalshi = list(kalshi)
    games = {(k.game_date, frozenset((k.team, k.opponent))) for k in kalshi}
    raw_names: dict[tuple, set[str]] = {}
    by_bet: dict[tuple, list[KalshiProp]] = {}
    for k in kalshi:
        who = (k.game_date, k.team, normalize(k.player_name))
        raw_names.setdefault(who, set()).add(k.player_name)
        by_bet.setdefault((*who, k.stat, k.line), []).append(k)
    out, why = {}, Counter()
    for p in props:
        day = p.tip_off.astimezone(_ET).date()
        who = (day, p.team, normalize(p.player_name))
        if (day, frozenset((p.team, p.opponent))) not in games:
            why["no Kalshi game"] += 1
        elif who not in raw_names:
            why["player not on Kalshi"] += 1
        elif len(raw_names[who]) > 1 or len(by_bet.get((*who, p.stat, p.line), [])) > 1:
            why["ambiguous on Kalshi"] += 1
        elif not by_bet.get((*who, p.stat, p.line)):
            why["line not on Kalshi"] += 1
        else:
            out[p.market_slug] = by_bet[(*who, p.stat, p.line)][0]
            why["matched"] += 1
    used = {k.ticker for k in out.values()}
    why["Kalshi markets unmatched"] = sum(k.ticker not in used for k in kalshi)
    return out, dict(why)
