import json
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

from spi import filters as fl
from spi.models import Injury
from spi.sources.statz import parse_games, parse_leaders, parse_team_ranks

FX = Path(__file__).parent / "fixtures/statz"
DEC4 = parse_games(json.loads((FX / "games_2026-12-04.json").read_text())["structuredContent"])   # PHI@ATL 47.6/52.4, SAS@DAL 71.8/28.2 (synthetic)
RANKS = parse_team_ranks(json.loads((FX / "team_leaders_points_allowed.json").read_text())["structuredContent"])  # ATL & SAS tie at 5, PHI 7
ATL_TOP = parse_leaders(json.loads((FX / "player_leaders_points_atl.json").read_text())["structuredContent"])  # dorian-pike, cyrus-lund
DEC2 = parse_games(json.loads((FX / "games_2026-12-02.json").read_text())["structuredContent"])   # 11 final games


@pytest.mark.parametrize("minutes, unstable", [
    ([30] * 10, False),
    # last 5 avg 20 < 0.85 x window avg 27.5 = 23.375 (std 7.5 also > 6)
    ([20] * 5 + [35] * 5, True),
    # last 5 avg 32 >= 0.85 x 30 = 25.5, but std: devs 0,10,-10,0,10,-10 -> var 400/6 = 66.7 -> 8.16 > 6
    ([30, 40, 20, 30, 40, 20], True),
    # last 5 avg 26 >= 0.85 x 28.33 = 24.08; devs -2.33x5, +11.67 -> var (5*5.44 + 136.1)/6 = 27.2 -> 5.2 <= 6
    ([26, 26, 26, 26, 26, 40], False),
    ([], None),
])
def test_minutes_unstable(minutes, unstable):
    assert fl.minutes_unstable(minutes, ratio=0.85, max_std=6) is unstable


def test_back_to_back():
    assert fl.back_to_back("PHI", {"PHI", "DEN"}) is True
    assert fl.back_to_back("ATL", {"PHI", "DEN"}) is False
    assert fl.back_to_back("ATL", None) is None  # schedule call failed: unknown, not False


def test_teams_that_played_counts_final_and_in_progress_but_not_postponed():
    played = fl.teams_that_played(DEC2)
    assert len(played) == 22 and {"PHI", "DEN", "MEM", "DET"} <= played
    postponed = DEC2[0].model_copy(update={"status": "postponed"})
    assert fl.teams_that_played([postponed]) == set()


def test_blowout_risk():
    assert fl.blowout_risk("DAL", DEC4, threshold=80) is False  # SAS 71.8%
    assert fl.blowout_risk("DAL", DEC4, threshold=71.8) is True  # >= is inclusive, either side counts
    assert fl.blowout_risk("ATL", DEC4, threshold=52.4) is True
    assert fl.blowout_risk("BOS", DEC4, threshold=80) is None  # not on the slate
    assert fl.blowout_risk("DAL", None, threshold=80) is None


@pytest.mark.parametrize("proj, short", [(10.9, True), (11.0, False), (None, None), (float("nan"), None)])
def test_projection_short(proj, short):
    assert fl.projection_short(proj, 10, margin=1) is short  # line 10 + margin 1 = 11


def test_best_leg_per_game():
    df = pd.DataFrame({"game_id": ["a", "a", "b", "b", "c"], "edge_adj": [0.02, 0.05, 0.01, np.nan, np.nan]})
    assert list(fl.best_leg_per_game(df, "edge_adj")) == [False, True, True, False, False]


def board_like(**cols):
    base = {"team": ["PHI", "DAL"], "line": [10, 4], "projection": [10.5, 9.0], "injury": ["Healthy", "Questionable"],
            "recent_minutes": [[30] * 10, [20] * 5 + [35] * 5], "team_mismatch": [False, False], "statz_team": ["PHI", "DAL"],
            "player": ["Marcus Hale", "Kevin Durant"], "stat": ["PTS", "PTS"], "opponent": ["ATL", "SAS"],
            "avg_stat": [20.0, 5.0], "avg_minutes": [30.0, 27.5], "statz_slug": ["marcus-hale", "kevin-durant"]}
    return pd.DataFrame({**base, **cols})


def flags(df, **kw):
    args = dict(games=DEC4, played_yesterday={"PHI"}, minutes_ratio=0.85, minutes_max_std=6, blowout_threshold=71.8,
                projection_margin=1, injury_statuses=["Questionable", "Out"], def_ranks={"ATL": 7, "SAS": 7},
                leaders={"PHI": [], "DAL": []}, injuries={"PHI": [], "DAL": []}, cushion_pct=0.10, bench_minutes=24)
    return fl.add_flags(df, **{**args, **kw})


def test_add_flags_text_shows_flags_even_with_filters_off():
    df = flags(board_like())
    assert list(df.flag_text) == ["B2B, proj<line", "injury, minutes, blowout"]


def test_unknown_flags_show_a_question_mark_and_never_hide():
    df = flags(board_like(), games=None, played_yesterday=None)
    assert df.flag_text[0] == "B2B?, blowout?, proj<line"
    assert len(fl.apply_filters(df, ["b2b", "blowout"])) == 2


def test_apply_filters_hides_only_true_flags():
    df = flags(board_like())
    assert list(fl.apply_filters(df, []).team) == ["PHI", "DAL"]
    assert list(fl.apply_filters(df, ["b2b"]).team) == ["DAL"]
    assert list(fl.apply_filters(df, ["minutes", "injury"]).team) == ["PHI"]
    assert fl.apply_filters(df, ["b2b", "blowout"]).empty


def test_all_bool_flag_column_still_hides():
    # regression: an all-True/False column holds numpy bools, which are not `is True`
    df = flags(board_like(injury=["Out", "Out"]))
    assert df.flag_injury.dtype == bool
    assert fl.apply_filters(df, ["injury"]).empty


# --- flags added in the nba-flags step (display only) ---


def test_parse_points_allowed_ranks_and_leaders():
    assert (RANKS["BOS"], RANKS["DET"], RANKS["NYK"], RANKS["ATL"], RANKS["SAS"], RANKS["PHI"]) == (1, 2, 2, 5, 5, 7)
    assert ATL_TOP == ["dorian-pike", "cyrus-lund"]


def test_tough_matchup_pts_only():
    assert fl.tough_matchup("PTS", "SAS", RANKS, top_n=5) is True   # tied 5th still counts
    assert fl.tough_matchup("PTS", "PHI", RANKS, top_n=5) is False  # 7th
    assert fl.tough_matchup("REB", "BOS", RANKS, top_n=5) is False  # Statz ranks no rebounds allowed: not applicable
    assert fl.tough_matchup("PTS", "BOS", None, top_n=5) is None    # ranks call failed
    assert fl.tough_matchup("PTS", "XYZ", RANKS, top_n=5) is None   # team not in the ranks


def test_watchlist_matches_player_and_stat():
    wl = [("Josh Giddey", "all", "all of him"), ("Kevin Durant", "REB", "boards")]
    assert fl.watch_reason("Josh Giddey", "3PM", wl) == "all of him"
    assert fl.watch_reason("Kevin Durant", "REB", wl) == "boards"
    assert fl.watch_reason("Kevin Durant", "PTS", wl) is None
    assert fl.watch_reason("kevin durant", "REB", wl) == "boards"  # names compared normalized


@pytest.mark.parametrize("avg, thin", [(10.9, True), (11.0, False), (8.0, True), (None, None), (float("nan"), None)])
def test_thin_cushion(avg, thin):
    assert fl.thin_cushion(avg, 10, pct=0.10) is thin  # line 10 x 1.10 = 11


@pytest.mark.parametrize("mins, flagged", [(23.9, True), (24.0, False), (None, None)])
def test_bench(mins, flagged):
    assert fl.bench(mins, threshold=24) is flagged


def test_teammates_out():
    out = {"ATL": [Injury(name="Dorian Pike", slug="dorian-pike", team="ATL", status="Out", return_date=None, note="")]}
    q = {"ATL": [Injury(name="Dorian Pike", slug="dorian-pike", team="ATL", status="Questionable", return_date=None, note="")]}
    leaders = {"ATL": ATL_TOP}
    assert fl.teammates_out("cyrus-lund", "ATL", leaders, out) == ["Dorian Pike"]
    assert fl.teammates_out("dorian-pike", "ATL", leaders, out) == []  # himself doesn't count
    assert fl.teammates_out("cyrus-lund", "ATL", leaders, q) == []     # only Out counts
    assert fl.teammates_out("cyrus-lund", "ATL", {}, out) is None      # leaders call failed
    assert fl.teammates_out("cyrus-lund", "ATL", leaders, {}) is None  # injuries call failed


@pytest.mark.parametrize("own, mates, flag", [(True, None, True), (False, ["X"], True), (False, [], False), (False, None, None),
                                             (None, [], None), (None, ["X"], True), (None, None, None)])
def test_injury_or_teammate(own, mates, flag):
    assert fl.injury_or_teammate(own, mates) is flag


def test_new_flags_in_add_flags():
    df = board_like(stat=["PTS", "REB"], opponent=["SAS", "BOS"], avg_stat=[10.5, 5.0], avg_minutes=[23.0, 30.0],
                    team=["ATL", "DAL"], statz_slug=["cyrus-lund", "kevin-durant"])
    out = {"ATL": [Injury(name="Dorian Pike", slug="dorian-pike", team="ATL", status="Out", return_date=None, note="")]}
    df = flags(df, def_ranks=RANKS, leaders={"ATL": ATL_TOP, "DAL": []}, injuries={**out, "DAL": []}, played_yesterday=set())
    a, d = df.iloc[0], df.iloc[1]
    # row 0: PTS line 10 vs SAS (5th), avg 10.5 < 11, 23 min, Pike (top-2 scorer) Out
    assert (a.flag_matchup, a.flag_cushion, a.flag_bench, a.flag_injury, a.flag_watch) == (True, True, True, True, False)
    assert a.teammates_out == ["Dorian Pike"] and a.opp_def_rank == 5
    # row 1: Durant REB line 4 vs BOS: matchup n/a, avg 5 >= 4.4, watchlisted for REB, Questionable
    assert (d.flag_matchup, d.flag_cushion, d.flag_bench, d.flag_watch, d.flag_injury) == (False, False, False, True, True)
    assert d.watch_reason == "busted rebound legs"
    assert a.flag_text.startswith("injury, tough matchup, thin cushion, bench")


def test_new_flags_unknown_show_question_mark_and_never_hide():
    df = board_like(avg_stat=[None, 5.0], avg_minutes=[None, 30.0])
    df = flags(df, def_ranks=None, leaders={}, injuries={}, played_yesterday=set())
    assert df.flag_text[0] == "injury?, tough matchup?, thin cushion?, bench?, proj<line"
    assert len(fl.apply_filters(df, ["matchup", "cushion", "bench"])) == 2


@pytest.mark.parametrize("name", ["Immanuel Quickley", "Yaxel Lendeborg", "IMMANUEL QUICKLEY"])
def test_new_watchlist_names_fire_on_every_stat(name):
    from spi import config
    assert all(fl.watch_reason(name, s, config.WATCHLIST) == "busted parlays" for s in config.STATS)


def _game(away_wp, home_wp):
    from spi.models import Game, TeamLine
    from datetime import date
    return Game(game_id=1, date=date(2026, 12, 8), start_time=None, status="scheduled",
                away=TeamLine(abbr="BOS", projected_points=None, win_probability=away_wp),
                home=TeamLine(abbr="ATL", projected_points=None, win_probability=home_wp))


def test_unpublished_is_slate_wide_only():
    from spi.models import Projection
    proj = Projection(name="X", slug="x", team="ATL", opponent="BOS", values={"PTS": 20.0})
    assert fl.unpublished({"ATL": [], "BOS": []}, [_game(None, None)]) == ["projection", "blowout"]
    assert fl.unpublished({"ATL": [proj], "BOS": []}, [_game(None, None), _game(40.0, 60.0)]) == []  # some teams/games have data
    assert fl.unpublished({}, None) == []  # every call failed: per-leg "?" under the Statz badge, not "unpublished"
    assert fl.unpublished({"ATL": []}, None) == ["projection"]
