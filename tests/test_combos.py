"""Combo checker math, settlement and the combo log. Numbers worked out by hand in the comments."""

from datetime import datetime, timezone

import pytest

import spi.combos as cb


def leg(p_adj=0.9, team="PHI", opp="ATL", day="2026-12-04"):
    return {"p_adj": p_adj, "team": team, "opponent": opp, "game_date": day}


# --- fair multiplier and checker ---


def test_fair_multiplier_is_one_over_product_of_p_adj():
    legs = [leg(0.90), leg(0.80, "SAS", "DAL"), leg(0.95, "LAL", "OKC")]
    assert cb.p_all(legs) == pytest.approx(0.684)  # 0.9 x 0.8 x 0.95
    assert cb.fair_multiplier(legs) == pytest.approx(1 / 0.684)  # 1.4620


def test_missing_p_adj_gives_no_fair_number():
    legs = [leg(0.90), leg(None, "SAS", "DAL")]
    assert cb.p_all(legs) is None and cb.fair_multiplier(legs) is None
    assert cb.fair_multiplier([leg(float("nan"))]) is None  # blank in the CSV loads as NaN
    assert cb.fair_multiplier([]) is None


def test_checker_ev_per_dollar():
    # P = 0.9 x 0.8 = 0.72; quoted 1.5x -> EV per $1 = 0.72 x 1.5 - 1 = +0.08; fair = 1 / 0.72 = 1.3889
    out = cb.check([leg(0.90), leg(0.80, "SAS", "DAL")], 1.5)
    assert out["p_all"] == pytest.approx(0.72) and out["ev_per_dollar"] == pytest.approx(0.08)
    assert out["fair_multiplier"] == pytest.approx(1.388889) and out["same_game"] == [] and out["missing_p"] == 0
    assert cb.check([leg(0.90), leg(0.80, "SAS", "DAL")], 1.2)["ev_per_dollar"] == pytest.approx(-0.136)  # 0.864 - 1
    out = cb.check([leg(0.90), leg(None)], 1.5)
    assert {k: out[k] for k in ("p_all", "fair_multiplier", "ev_per_dollar", "same_game", "missing_p")} == {
        "p_all": None, "fair_multiplier": None, "ev_per_dollar": None, "same_game": ["2026-12-04:ATL-PHI"], "missing_p": 1}


def test_same_game_is_date_and_both_teams_either_side():
    legs = [leg(team="PHI", opp="ATL"), leg(team="ATL", opp="PHI"), leg(team="PHI", opp="ATL", day="2026-12-05")]
    assert cb.same_game(legs) == ["2026-12-04:ATL-PHI"]


# --- settlement ---


# --- manual legs ---

import json as _json
from pathlib import Path as _Path

from spi.models import Injury, StatzPlayer
from spi.sources.statz import parse_game_log, parse_games

_FX = _Path(__file__).parent / "fixtures/statz"
HALE = StatzPlayer(name="Marcus Hale", slug="marcus-hale", team="PHI")
GAMES = parse_games(_json.loads((_FX / "games_2026-12-04.json").read_text())["structuredContent"])
HALE_LOG = parse_game_log(_json.loads((_FX / "game_log_marcus_hale.json").read_text())["structuredContent"])
BEFORE = datetime(2026, 12, 4, 20, tzinfo=timezone.utc)  # PHI @ ATL tips 2026-12-05 00:00 UTC


def test_manual_leg_before_tip_gets_p_from_the_game_log():
    # PTS 6+: 16/16, streak 16 -> p_raw 1, p_adj (16 + 0.8 x 10) / 26 = 0.923077; no price, so no edge
    g = cb.find_game(GAMES, "PHI")
    leg = cb.manual_leg(HALE, g, HALE_LOG, [], "PTS", 6, BEFORE)
    assert (leg["team"], leg["opponent"], leg["game_date"], leg["tip_off"]) == ("PHI", "ATL", "2026-12-04", "2026-12-05T00:00:00+00:00")
    assert leg["p_raw"] == 1.0 and leg["p_adj"] == pytest.approx(24 / 26) and leg["streak"] == 16
    assert leg["ask"] is None and leg["edge_adj"] is None and leg["injury"] == "Healthy" and leg["flag_text"] == "manual"
    # PTS 15+: newest game 12 -> streak 0, p_raw blank; 11/16 hits -> prior capped at 0.6875 -> p_adj 0.6875
    leg15 = cb.manual_leg(HALE, g, HALE_LOG, [], "PTS", 15, BEFORE)
    assert leg15["p_raw"] is None and leg15["p_adj"] == pytest.approx(0.6875) and leg15["hits"] == 11


def test_manual_leg_after_tip_has_no_p_and_shows_injury():
    g = cb.find_game(GAMES, "PHI")
    inj = [Injury(name="Marcus Hale", slug="marcus-hale", team="PHI", status="Questionable", return_date=None, note="knee")]
    leg = cb.manual_leg(HALE, g, HALE_LOG, inj, "PTS", 6, datetime(2026, 12, 5, 0, 1, tzinfo=timezone.utc))
    assert leg["p_adj"] is None and leg["p_raw"] is None and "game started" in leg["flag_text"]
    assert leg["injury"] == "Questionable"
    assert cb.manual_leg(HALE, g, HALE_LOG, None, "PTS", 6, BEFORE)["injury"] == "Unknown"  # report failed: same word as the board


def test_pick_player_needs_one_match():
    two = [HALE, StatzPlayer(name="Marcus Hale Jr.", slug="marcus-hale-jr", team="BOS")]
    assert cb.pick_player([HALE], "Marcus Hale", None) == HALE
    assert cb.pick_player(two, "Marcus Hale", "marcus-hale-jr").team == "BOS"
    with pytest.raises(cb.ManualLegError, match="matches 2 players"):
        cb.pick_player(two, "Marcus Hale", None)
    with pytest.raises(cb.ManualLegError, match="no player"):
        cb.pick_player([], "Nobody", None)
    assert cb.find_game(GAMES, "BOS") is None


def test_board_leg_game_date_is_the_new_york_date_of_its_tip():
    # 00:30 UTC on Dec 5 is 19:30 on Dec 4 in New York
    assert cb.game_date({"tip_off": "2026-12-05T00:30:00+00:00"}) == "2026-12-04"
    assert cb.same_game([{"tip_off": "2026-12-05T00:30:00+00:00", "team": "PHI", "opponent": "ATL"},
                         {"game_date": "2026-12-04", "team": "ATL", "opponent": "PHI"}]) == ["2026-12-04:ATL-PHI"]
