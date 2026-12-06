"""Every number below is worked out by hand in the comments."""

import json
from datetime import date, datetime, timezone
from math import sqrt
from pathlib import Path

import pytest

from spi import analytics as a
from spi.board import board_rows
from spi.models import GameLog, GameRow, Injury, Match, Projection, Prop, StatzPlayer
from spi.sources.statz import parse_game_log, parse_team_grid

K, M, THETA = 10, 0.80, 0.11
NEAR = {"PTS": 2, "REB": 1, "AST": 1, "3PM": 1}


def metrics(xs, t, ask=0.90, stat="PTS"):
    return a.prop_metrics(xs, t, ask, stat, k=K, m=M, theta=THETA, near_miss=NEAR, cap=30, safer=20)


def test_p_adj_15_of_15():
    # (15 + 10*0.8) / (15 + 10) = 23 / 25
    assert a.p_adjusted(15, 15, K, M) == pytest.approx(0.92)


def test_p_adj_28_of_30():
    # (28 + 8) / (30 + 10) = 36 / 40
    assert a.p_adjusted(28, 30, K, M) == pytest.approx(0.90)


def test_p_adj_9_of_22_is_not_pulled_up():
    # m = min(0.80, 9/22) = 9/22, so (9 + 10*9/22) / (22 + 10) = 9/22 exactly
    assert a.p_adjusted(9, 22, K, M) == pytest.approx(9 / 22)


def test_p_adj_no_games():
    assert a.p_adjusted(0, 0, K, M) is None
    r = metrics([], 10)
    assert r["p_adj"] is None and r["edge_adj"] is None and r["streak"] == 0


def test_fee_cost_and_edges_at_90_cents():
    # fee = 0.11 * 0.90 * 0.10 = 0.0099; cost = 0.9099
    r = metrics([12] * 15, 10, ask=0.90)
    assert r["fee"] == pytest.approx(0.0099)
    assert r["cost"] == pytest.approx(0.9099)
    assert r["edge_raw"] == pytest.approx(1 - 0.9099)  # 0.0901
    assert r["edge_adj"] == pytest.approx(0.92 - 0.9099)  # 0.0101


def test_fee_is_symmetric_and_small_at_extremes():
    assert a.taker_fee(0.10, 0.11) == pytest.approx(a.taker_fee(0.90, 0.11))
    assert a.taker_fee(0.99, 0.0695) == pytest.approx(0.0695 * 0.99 * 0.01)  # 0.000688


def test_dnp_in_middle_of_streak_neither_breaks_nor_extends_it():
    def g(d, mins, pts):
        return GameRow(date=date(2026, 11, d), opponent="X", home=True, minutes=mins, pts=pts, reb=0, ast=0, fg3m=0)

    # newest first: 12, DNP (0 min), 11, 10, 8
    log = GameLog(slug="p", name="P", team="AAA", games=[g(9, 30, 12), g(7, 0, 0), g(5, 31, 11), g(3, 29, 10), g(1, 30, 8)])
    xs = a.stat_values(log, "PTS")
    assert xs == [12, 11, 10, 8]
    r = metrics(xs, 10)
    assert (r["streak"], r["hits"], r["games"]) == (3, 3, 4)
    # hit rate 3/4 = 0.75 < 0.80, so m = 0.75: (3 + 7.5) / (4 + 10) = 0.75
    assert r["p_adj"] == pytest.approx(0.75)


def test_streak_broken_by_exactly_t_minus_1():
    # T = 10: 12, 15 hit; 9 misses by one; 20 doesn't count toward the streak
    r = metrics([12, 15, 9, 20], 10)
    assert (r["streak"], r["hits"], r["hit_rate"]) == (2, 3, 0.75)
    assert r["min_margin"] == 2  # min(12, 15) - 10


def test_30_of_30_shows_30_plus():
    r = metrics([10] * 30, 10)
    assert (r["streak"], r["streak_label"]) == (30, "30+")
    assert r["p_adj"] == pytest.approx(38 / 40)  # (30 + 8) / (30 + 10) = 0.95
    assert metrics([10] * 29, 10)["streak_label"] == "29"  # fewer than 30 games: the streak is exact
    assert metrics([9] + [10] * 29, 10)["streak_label"] == "0"


def test_comfort_metrics():
    # T = 10, window 14, 12, 10, 16, all in the streak
    r = metrics([14, 12, 10, 16], 10)
    assert r["min_margin"] == 0  # 10 - 10
    assert r["avg_margin"] == 3  # (4 + 2 + 0 + 6) / 4
    assert r["std"] == pytest.approx(sqrt(5))  # mean 13, squared devs 1+1+9+9 = 20, /4 = 5
    assert r["near_misses"] == 2  # 12 (+2) and 10 (+0) are within the PTS tolerance of 2
    assert r["comfort"] == pytest.approx(100 * (3 / sqrt(5)) / 2)  # 3 / 2.236 = 1.342 std -> 67.1
    assert metrics([14, 12, 10, 16], 10, stat="REB")["near_misses"] == 1  # only 10 is within 1


@pytest.mark.parametrize("avg_margin, std, score", [
    (0, 3.0, 0), (2, 2.0, 50), (1, 4.0, 12.5), (5, 1.0, 100), (3, 0.0, 100), (0, 0.0, 0),
])
def test_comfort_score(avg_margin, std, score):
    # 100 * min(avg_margin / std, 2) / 2
    assert a.comfort_score(avg_margin, std) == pytest.approx(score)


def test_no_active_streak():
    r = metrics([8, 12, 12], 10)
    assert r["streak"] == 0
    assert r["p_raw"] is None and r["edge_raw"] is None and r["min_margin"] is None and r["comfort"] is None
    assert r["p_adj"] == pytest.approx(2 / 3)  # m = min(0.80, 2/3): (2 + 20/3) / 13 = 2/3


def test_threes_use_fg3m():
    log = parse_game_log(json.loads((Path(__file__).parent / "fixtures/statz/game_log_marcus_hale.json").read_text())["structuredContent"])
    assert a.stat_values(log, "3PM")[:5] == [0, 2, 1, 0, 1]
    assert a.stat_values(log, "REB")[:3] == [9, 13, 8]


def test_board_rows_joins_log_and_context():
    fx = Path(__file__).parent / "fixtures/statz"
    log = parse_game_log(json.loads((fx / "game_log_marcus_hale.json").read_text())["structuredContent"])
    grid = parse_team_grid(json.loads((fx / "team_game_by_game_phi_minutes.json").read_text())["structuredContent"], "PHI")
    prop = Prop(player_name="Marcus Hale", team="PHI", opponent="ATL", game_id="g", tip_off=datetime(2026, 12, 5, tzinfo=timezone.utc),
                stat="PTS", line=10, yes_best_ask=0.93, yes_best_bid=0.9, spread=0.03, market_slug="m", market_url="u",
                rules_text="r", dnp_rule="LFMP")
    match = Match(prop=prop, player=StatzPlayer(name="Marcus Hale", slug="marcus-hale", team="PHI"), method="exact", team_mismatch=False)
    inj = {"PHI": [Injury(name="Marcus Hale", slug="marcus-hale", team="PHI", status="Questionable", return_date=None, note="knee")]}
    proj = {"PHI": [Projection(name="Marcus Hale", slug="marcus-hale", team="PHI", opponent="ATL", values={"PTS": 21.5})]}
    lonely = match.model_copy(update={"player": StatzPlayer(name="X", slug="no-log", team="PHI")})
    df = board_rows([match, lonely], {"marcus-hale": log}, {"PHI": grid}, inj, proj, k=K, m=M, theta=THETA, near_miss=NEAR)
    assert len(df) == 1  # no log -> no row
    r = df.iloc[0]
    # Hale PTS newest first: 12 18 24 15 31 22 11 17 8 ... -> 8 straight games of 10+, then 8
    assert (r.streak, r.hits, r.games) == (8, 15, 16)
    assert r.p_adj == pytest.approx((15 + 8) / (16 + 10))  # 23/26 = 0.8846
    assert r.fee == pytest.approx(0.11 * 0.93 * 0.07)  # 0.007161
    assert (r.dnps_last15, r.injury, r.projection, r.proj_margin) == (5, "Questionable", 21.5, 11.5)


def test_fill_dust_level_then_real_depth():
    # Galloway AST 4+ book on 2026-12-04: 0.01 @ 0.82, 21 @ 0.84, 242 @ 0.85; $20 stake
    # 0.01 x 0.82 = $0.0082; 21 x 0.84 = $17.64 (total 17.6482); 2.3518 / 0.85 = 2.766824 contracts
    f = a.fill_for_stake([(0.82, 0.01), (0.84, 21), (0.85, 242)], 20, THETA)
    assert f["filled"] and f["spent"] == pytest.approx(20)
    assert f["contracts"] == pytest.approx(0.01 + 21 + 2.3518 / 0.85)  # 23.776824
    assert f["avg_price"] == pytest.approx(20 / (0.01 + 21 + 2.3518 / 0.85))  # 0.84116, not the 0.82 dust
    fee = 0.01 * a.taker_fee(0.82, THETA) + 21 * a.taker_fee(0.84, THETA) + (2.3518 / 0.85) * a.taker_fee(0.85, THETA)
    assert f["fee_per_contract"] == pytest.approx(fee / f["contracts"])  # 0.349431 / 23.776824 = 0.01470


def test_fill_multi_level():
    # $10: 10 contracts @ 0.50 = $5, then $5 / 0.60 = 8.3333 @ 0.60 -> 18.3333 contracts, avg 10/18.3333 = 6/11
    f = a.fill_for_stake([(0.60, 100), (0.50, 10)], 10, THETA)  # unsorted input: cheapest is taken first
    assert f["filled"] and f["avg_price"] == pytest.approx(6 / 11)
    assert f["contracts"] == pytest.approx(10 + 5 / 0.6)


def test_fill_single_level_is_the_ask():
    f = a.fill_for_stake([(0.90, 1000)], 20, THETA)
    assert f["avg_price"] == pytest.approx(0.90) and f["fee_per_contract"] == pytest.approx(0.0099)


def test_fill_unfillable_book_is_thin():
    # whole book: 5 @ 0.90 + 5 @ 0.95 = $4.50 + $4.75 = $9.25 < $20
    f = a.fill_for_stake([(0.90, 5), (0.95, 5)], 20, THETA)
    assert not f["filled"] and f["spent"] == pytest.approx(9.25) and f["contracts"] == 10
    assert f["avg_price"] == pytest.approx(0.925)


def test_fill_empty_or_zero_book():
    assert a.fill_for_stake([], 20, THETA)["avg_price"] is None
    assert a.fill_for_stake([(0.8, 0)], 20, THETA) == {"avg_price": None, "contracts": 0.0, "spent": 0.0,
                                                        "fee_per_contract": None, "filled": False}


def test_safer_is_streak_at_or_above_threshold():
    assert metrics([10] * 20, 10)["safer"] is True  # exactly 20 -> safer
    assert metrics([10] * 19, 10)["safer"] is False
    assert metrics([9] + [10] * 25, 10)["safer"] is False  # 25 hits but the active streak is 0

