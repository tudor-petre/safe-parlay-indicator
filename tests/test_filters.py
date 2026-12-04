import json
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

from spi import filters as fl
from spi.sources.statz import parse_games

FX = Path(__file__).parent / "fixtures/statz"
DEC4 = parse_games(json.loads((FX / "games_2026-12-04.json").read_text())["structuredContent"])   # PHI@ATL 47.6/52.4, SAS@DAL 71.8/28.2 (synthetic)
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
            "recent_minutes": [[30] * 10, [20] * 5 + [35] * 5], "team_mismatch": [False, False], "statz_team": ["PHI", "DAL"]}
    return pd.DataFrame({**base, **cols})


def flags(df, **kw):
    args = dict(games=DEC4, played_yesterday={"PHI"}, minutes_ratio=0.85, minutes_max_std=6, blowout_threshold=71.8,
                projection_margin=1, injury_statuses=["Questionable", "Out"])
    return fl.add_flags(df, **{**args, **kw})


def test_add_flags_text_shows_flags_even_with_filters_off():
    df = flags(board_like())
    assert list(df.flag_text) == ["B2B, proj<line", "minutes, blowout, injury"]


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
