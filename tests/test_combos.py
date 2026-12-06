"""Combo checker math, settlement and the combo log. Numbers worked out by hand in the comments."""

from datetime import datetime, timezone

import pandas as pd
import pytest

import spi.combos as cb
from spi.picks import HIT, MISS, PENDING, VOID

NOW = datetime(2026, 12, 6, 12, tzinfo=timezone.utc)


def leg(p_adj=0.9, team="PHI", opp="ATL", day="2026-12-04", status=PENDING, lfmp=None):
    return {"p_adj": p_adj, "team": team, "opponent": opp, "game_date": day, "status": status, "lfmp": lfmp}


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
    assert cb.check([leg(0.90), leg(None)], 1.5) == {"p_all": None, "fair_multiplier": None, "ev_per_dollar": None,
                                                         "same_game": ["2026-12-04:ATL-PHI"], "missing_p": 1}


def test_same_game_is_date_and_both_teams_either_side():
    legs = [leg(team="PHI", opp="ATL"), leg(team="ATL", opp="PHI"), leg(team="PHI", opp="ATL", day="2026-12-05")]
    assert cb.same_game(legs) == ["2026-12-04:ATL-PHI"]


# --- settlement ---


@pytest.mark.parametrize("statuses, lfmps, expected", [
    ([HIT, HIT, HIT], [None] * 3, (cb.WON, 40.0, 30.0)),           # $10 x 4.0 = $40, P&L +30
    ([HIT, MISS, HIT], [None] * 3, (cb.LOST, 0.0, -10.0)),
    ([MISS, PENDING, VOID], [None] * 3, (cb.LOST, 0.0, -10.0)),    # one miss settles it at 0, whatever else
    ([HIT, PENDING, HIT], [None] * 3, (PENDING, None, None)),
    ([HIT, VOID, HIT], [None] * 3, (cb.REVIEW, None, None)),       # void, LFMP not confirmed: never guessed
    ([HIT, VOID, HIT], [None, 0.62, None], (cb.LFMP_SETTLED, 24.8, 14.8)),  # 10 x 4 x 0.62 = 24.80
    ([VOID, VOID, HIT], [0.5, 0.8, None], (cb.LFMP_SETTLED, 16.0, 6.0)),    # 40 x 0.5 x 0.8 = 16
    ([VOID, VOID, HIT], [0.5, None, None], (cb.REVIEW, None, None)),
    ([HIT, VOID, PENDING], [None, 0.6, None], (PENDING, None, None)),
])
def test_combo_outcome(statuses, lfmps, expected):
    legs = [leg(status=s, lfmp=x) for s, x in zip(statuses, lfmps)]
    out = cb.outcome(10.0, 4.0, legs)
    assert out["status"] == expected[0]
    assert out["payout"] == (pytest.approx(expected[1]) if expected[1] is not None else None)
    assert out["pnl"] == (pytest.approx(expected[2]) if expected[2] is not None else None)


def test_summary_roi_over_settled_combos_only():
    combos = pd.DataFrame({"status": [cb.WON, cb.LOST, cb.LFMP_SETTLED, cb.REVIEW, PENDING],
                           "cost": [10.0, 20.0, 10.0, 5.0, 5.0], "payout": [40.0, 0.0, 24.8, None, None]})
    s = cb.summary(combos)
    # settled cost 40, payout 64.8 -> P&L +24.8, ROI 0.62
    assert (s["won"], s["lost"], s["lfmp"], s["review"], s["pending"]) == (1, 1, 1, 1, 1)
    assert s["cost"] == 40 and s["payout"] == pytest.approx(64.8) and s["pnl"] == pytest.approx(24.8)
    assert s["roi"] == pytest.approx(0.62)
    assert cb.summary(combos.iloc[3:])["roi"] is None


def test_calibration_merges_combo_legs_and_single_picks_with_a_source_filter():
    combo_legs = pd.DataFrame({"status": [HIT, MISS, VOID, PENDING], "p_adj": [0.92, 0.91, 0.93, 0.94],
                               "p_raw": [1.0, 1.0, 1.0, 1.0]})
    single = pd.DataFrame({"status": [HIT, HIT], "p_adj": [0.93, 0.86], "p_raw": [1.0, 1.0]})
    rows = cb.leg_calibration(combo_legs, single, "p_adj").set_index("bucket")
    assert rows.loc["90–95", "picks"] == 3 and rows.loc["90–95", "actual"] == pytest.approx(2 / 3)  # void, pending out
    assert rows.loc["85–90", "picks"] == 1
    combo_only = cb.leg_calibration(combo_legs, single, "p_adj", "combo").set_index("bucket")
    assert combo_only.loc["90–95", "picks"] == 2 and combo_only.loc["85–90", "picks"] == 0
    assert cb.leg_calibration(combo_legs, single, "p_adj", "single").set_index("bucket").loc["90–95", "picks"] == 1


# --- the CSV log ---

BOARD_LEG = {"game_id": "nba-phi-atl-2026-12-04", "game_date": "2026-12-04", "tip_off": "2026-12-05T00:00:00+00:00",
             "player": "Marcus Hale", "statz_slug": "marcus-hale", "team": "PHI", "statz_team": "PHI", "opponent": "ATL",
             "stat": "PTS", "line": 6, "ask": 0.9, "fee": 0.0099, "cost": 0.9099, "p_raw": 1.0, "p_adj": 0.923,
             "edge_raw": 0.09, "edge_adj": 0.013, "streak": 16, "hits": 16, "games": 16, "flag_text": "b2b",
             "injury": "Healthy", "dnp_rule": "LFMP", "market_slug": "emb6", "market_url": "https://x"}
MANUAL_LEG = {**BOARD_LEG, "player": "Dorian Pike", "statz_slug": "dorian-pike", "team": "ATL", "statz_team": "ATL",
              "opponent": "PHI", "line": 10, "ask": None, "fee": None, "cost": None, "edge_raw": None, "edge_adj": None,
              "market_slug": "", "market_url": "", "flag_text": "manual"}


@pytest.fixture
def scratch(tmp_path, monkeypatch):
    monkeypatch.setattr(cb, "COMBOS_DIR", tmp_path)
    return tmp_path


def test_log_edit_and_delete_a_combo(scratch):
    cid = cb.add_combo([(BOARD_LEG, "board"), (MANUAL_LEG, "manual")], 10.0, 3.5, NOW, now=NOW)
    combos, legs = cb.load()
    c = combos.iloc[0]
    assert (c.combo_id, c.cost, c.multiplier, c.status) == (cid, 10.0, 3.5, PENDING)
    assert list(legs.leg_no) == [1, 2] and list(legs.source) == ["board", "manual"]
    assert legs.iloc[0]["flags"] == "b2b" and legs.iloc[0].p_adj == pytest.approx(0.923) and pd.isna(legs.iloc[1].ask)

    cb.edit_combo(cid, cost=12.0, note="typo fixed", now=NOW)
    assert cb.load()[0].iloc[0][["cost", "multiplier", "note"]].tolist() == [12.0, 3.5, "typo fixed"]
    with pytest.raises(ValueError):
        cb.edit_combo(cid, multiplier=0.9)
    with pytest.raises(ValueError):
        cb.remove_leg(cid, 2)  # would leave one leg
    cb.add_leg(cid, {**MANUAL_LEG, "line": 15}, "manual", now=NOW)
    cb.remove_leg(cid, 2, now=NOW)
    assert list(cb.load()[1].leg_no) == [1, 3]
    cb.delete_combo(cid, now=NOW)
    combos, legs = cb.load()
    assert combos.empty and legs.empty


def test_combo_needs_two_legs_and_sane_money(scratch):
    with pytest.raises(ValueError):
        cb.add_combo([(BOARD_LEG, "board")], 10.0, 2.0, NOW)
    with pytest.raises(ValueError):
        cb.add_combo([(BOARD_LEG, "board"), (MANUAL_LEG, "manual")], 0, 2.0, NOW)


def test_void_leg_waits_for_a_confirmed_lfmp(scratch, monkeypatch):
    cid = cb.add_combo([(BOARD_LEG, "board"), (MANUAL_LEG, "manual")], 10.0, 3.0, NOW, now=NOW)

    def fake_settle(legs, now):  # Hale hit, Pike didn't play
        legs = legs.copy()
        legs.loc[legs.leg_no == 1, "status"] = HIT
        legs.loc[legs.leg_no == 2, "status"] = VOID
        return legs, 2, {}

    monkeypatch.setattr(cb.picks, "settle_legs", fake_settle)
    assert cb.settle_pending(NOW) == (2, {})  # manual leg: no market, so no settlementPx lookup
    assert cb.load()[0].iloc[0].status == cb.REVIEW
    with pytest.raises(ValueError):
        cb.set_lfmp(cid, 1, 0.5)  # leg 1 hit: not a void
    cb.set_lfmp(cid, 2, 0.4, now=NOW)
    c = cb.load()[0].iloc[0]
    assert c.status == cb.LFMP_SETTLED and c.payout == pytest.approx(12.0) and c.pnl == pytest.approx(2.0)  # 10 x 3 x 0.4


def test_void_board_leg_gets_its_settlement_price_as_a_suggestion_only(scratch, monkeypatch):
    cb.add_combo([(BOARD_LEG, "board"), (MANUAL_LEG, "manual")], 10.0, 3.0, NOW, now=NOW)

    def fake_settle(legs, now):
        legs = legs.copy()
        legs.loc[legs.leg_no == 1, "status"] = VOID
        legs.loc[legs.leg_no == 2, "status"] = HIT
        return legs, 2, {}

    monkeypatch.setattr(cb.picks, "settle_legs", fake_settle)
    monkeypatch.setattr("spi.sources.polymarket.fetch_settlement_px", lambda slug: 0.57)
    cb.settle_pending(NOW)
    combos, legs = cb.load()
    assert legs.iloc[0].settlement_px == pytest.approx(0.57) and pd.isna(legs.iloc[0].lfmp)
    assert combos.iloc[0].status == cb.REVIEW  # still waiting for the user to confirm


def test_settlement_px_parse():
    import json
    from pathlib import Path
    from spi.sources.polymarket import parse_settlement_px
    fx = Path(__file__).parent / "fixtures/polymarket/bbo_settled_astatc-nba-phi-atl-2026-12-04-ast-tyrmax-gte4.json"
    assert parse_settlement_px(json.loads(fx.read_text())) == 1.0  # Maxey AST 4+ hit, 2026-12-04
    assert parse_settlement_px({"marketData": {}}) is None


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
    assert cb.manual_leg(HALE, g, HALE_LOG, None, "PTS", 6, BEFORE)["injury"] == "unknown"  # report failed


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


def test_view_lists_combos_newest_first_with_fair_multiplier(scratch):
    a = cb.add_combo([(BOARD_LEG, "board"), ({**BOARD_LEG, "line": 10, "p_adj": 0.8}, "board")], 10.0, 2.0,
                     datetime(2026, 12, 4, tzinfo=timezone.utc), now=NOW)
    b = cb.add_combo([(BOARD_LEG, "board"), (MANUAL_LEG, "manual")], 5.0, 2.5, datetime(2026, 12, 5, tzinfo=timezone.utc), now=NOW)
    v = cb.view(*cb.load())
    assert [x["combo_id"] for x in v] == [b, a]
    assert v[1]["fair_multiplier"] == pytest.approx(1 / (0.923 * 0.8)) and v[1]["same_game"] == ["2026-12-04:ATL-PHI"]
