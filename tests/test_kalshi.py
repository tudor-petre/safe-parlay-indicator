"""Kalshi price comparison: parsing, exact matching, fees, board columns, checker totals. Offline.

The Kalshi markets here are SYNTHETIC: real response structure, invented players, prices and tickers
(Kalshi's Developer Agreement bars sharing its data, and this repo is public). They line up with the
PHI @ ATL 2026-12-04 Polymarket fixture.
"""

import json
from datetime import date, datetime, timezone
from pathlib import Path

import pandas as pd
import pytest

from spi import board as bd
from spi.analytics import cheaper, kalshi_fee
from spi.combos import check
from spi.matching import match_kalshi
from spi.models import KalshiProp, Skipped
from spi.sources import kalshi as ks
from spi.sources.polymarket import parse_event
from tests.test_board import DAY, fake_props, hale_board  # PHI @ ATL 2026-12-04; synthetic Marcus Hale

FX = Path(__file__).parent / "fixtures/polymarket"
PROPS, _ = parse_event(json.loads((FX / "event_nba-phi-atl-2026-12-04_trimmed.json").read_text())["event"],
                       datetime(2026, 12, 4, 12, tzinfo=timezone.utc))
FAIR = "Note: If a player is inactive, or active but never takes the court, the market settles to a fair price."


def mk(series, stat_word, name, n, team, ask=0.9, game="26DEC04PHIATL", code=None, floor=None, strike="greater"):
    """One synthetic /markets row shaped like Kalshi's."""
    return {"ticker": f"{series}-{game}-{team}{code or name.split()[-1].upper()}7-{n}", "event_ticker": f"{series}-{game}",
            "title": f"{name}: {n}+ {stat_word}", "floor_strike": n - 0.5 if floor is None else floor, "strike_type": strike,
            "yes_ask_dollars": f"{ask:.4f}" if ask is not None else "", "yes_bid_dollars": "0.8500",
            "yes_ask_size_fp": "120.00", "rules_secondary": FAIR}


def prop(m, stat):
    out = ks.parse_market(m, stat, 1.0)
    assert isinstance(out, KalshiProp), out
    return out


KALSHI = [
    prop(mk("KXNBAPTS", "points", "Dorian Pike", 10, "ATL", ask=0.95), "PTS"),         # match
    prop(mk("KXNBAREB", "rebounds", "Dorian Pike", 2, "ATL", ask=0.97), "REB"),        # match
    prop(mk("KXNBAPTS", "points", "Marcus Hale", 15, "PHI"), "PTS"),                   # Hale 10+ isn't on Kalshi
    prop(mk("KXNBA3PT", "threes", "Hart Galloway Jr.", 1, "PHI", ask=0.92), "3PM"),    # suffix: still the same player
    prop(mk("KXNBA3PT", "threes", "Cosmo Sallow", 1, "ATL", code="CSALLOW"), "3PM"),   # two Cosmo Sallows on ATL:
    prop(mk("KXNBA3PT", "threes", "Cosmo Sallow Jr.", 1, "ATL", code="CSALLOWJR"), "3PM"),  # ambiguous
    prop(mk("KXNBAPTS", "points", "Other Guy", 20, "BOS", game="26DEC04BOSNYK"), "PTS"),    # another game
]


# --- parsing ---


def test_parse_market_reads_line_team_game_and_dnp_rule():
    k = KALSHI[0]
    assert (k.player_name, k.team, k.opponent, k.stat, k.line, k.game_date) == ("Dorian Pike", "ATL", "PHI", "PTS", 10, date(2026, 12, 4))
    assert (k.yes_ask, k.yes_bid, k.ask_size, k.dnp_rule, k.event_ticker) == (0.95, 0.85, 120.0, "fair price", "KXNBAPTS-26DEC04PHIATL")
    assert ks.event_game("KXNBAREB-26DEC08BOSATL") == (date(2026, 12, 8), "BOS", "ATL")
    assert ks.event_game("KXNBAREB-BOSATL") is None


@pytest.mark.parametrize("m, reason", [
    (mk("KXNBAPTS", "points", "A B", 10, "ATL", strike="between"), "strike_type"),
    (mk("KXNBAPTS", "points", "A B", 10, "ATL", floor=10.5), "floor_strike"),
    (mk("KXNBAPTS", "rebounds", "A B", 10, "ATL"), "isn't '<player>: N+ points'"),  # wrong series for the title
    (mk("KXNBAPTS", "points", "A B", 10, "ATL", ask=None), "no YES ask"),
    (mk("KXNBAPTS", "points", "A B", 10, "ATL", ask=1.0), "no YES ask"),
    (mk("KXNBAPTS", "points", "A B", 10, "LAL"), "isn't one of the game's teams"),
    ({**mk("KXNBAPTS", "points", "A B", 10, "ATL"), "title": "A B: 10+ points (protected)"}, "isn't '<player>"),
    ({**mk("KXNBAPTS", "points", "A B", 10, "ATL"), "event_ticker": "KXNBAPTS-FOO"}, "isn't <date><away><home>"),
])
def test_parse_market_skips_anything_it_cant_read_exactly(m, reason):
    out = ks.parse_market(m, "PTS", 1.0)
    assert isinstance(out, Skipped) and reason in out.reason


# --- matching ---


def test_match_is_exact_and_counts_every_outcome():
    matched, counts = match_kalshi(PROPS, KALSHI)
    by = {slug.split("-2026-12-04-")[1]: k.ticker for slug, k in matched.items()}
    assert by == {"pts-dorpik-gte10": KALSHI[0].ticker, "reb-dorpik-gte2": KALSHI[1].ticker, "3pm-hargal-gte1": KALSHI[3].ticker}
    assert counts == {"matched": 3, "line not on Kalshi": 2, "player not on Kalshi": 2, "ambiguous on Kalshi": 1,
                      "Kalshi markets unmatched": 4}


def test_no_kalshi_game_for_the_slate():
    _, counts = match_kalshi(PROPS, [KALSHI[-1]])
    assert counts == {"no Kalshi game": len(PROPS), "Kalshi markets unmatched": 1}


# --- fee and comparison (worked by hand) ---


def test_kalshi_fee_and_cheaper():
    assert kalshi_fee(0.80) == pytest.approx(0.0112)  # 0.07 x 0.8 x 0.2
    assert kalshi_fee(0.95, 2) == pytest.approx(0.00665)  # 2 x 0.07 x 0.95 x 0.05
    assert cheaper(0.836, 0.8112) == "kalshi" and cheaper(0.80, 0.83) == "polymarket"
    assert cheaper(0.8300, 0.8304) == "same" and cheaper(0.83, None) is None and cheaper(float("nan"), 0.8) is None


# --- board columns: display only ---


def test_board_columns_and_failure_never_touch_edge(monkeypatch):
    b = hale_board({6: 0.85, 10: 0.90})
    plain = b.score()
    k = prop(mk("KXNBAPTS", "points", "Marcus Hale", 10, "PHI", ask=0.80), "PTS")
    b.kalshi, b.kalshi_combo = {"m10": k}, {k.event_ticker}
    df = b.score()
    r10, r6 = df[df.line == 10].iloc[0], df[df.line == 6].iloc[0]
    # Polymarket 0.90 + 0.11 x 0.9 x 0.1 = 0.9099; Kalshi 0.80 + 0.07 x 0.8 x 0.2 = 0.8112
    assert r10.kalshi_cost == pytest.approx(0.8112) and r10.cost == pytest.approx(0.9099) and r10.cheaper_on == "kalshi"
    assert r10.kalshi_status == "matched" and r10.kalshi_combo_ok and r6.kalshi_status == "no market" and pd.isna(r6.cheaper_on)
    assert df[["market_slug", "p_adj", "edge_adj", "edge_raw"]].equals(plain[["market_slug", "p_adj", "edge_adj", "edge_raw"]])
    b.kalshi = None  # Kalshi failed
    failed = b.score()
    assert set(failed.kalshi_status) == {"?"} and failed.kalshi_cost.isna().all()


def test_kalshi_failure_is_a_red_source_and_the_board_still_builds(monkeypatch):
    async def no_stats(day, props, b):
        return None
    monkeypatch.setattr(bd, "fetch_nba_props", lambda day: fake_props(day))
    monkeypatch.setattr(bd, "_fetch_stats", no_stats)

    def down(day):
        raise ConnectionError("kalshi refused")
    monkeypatch.setattr(bd, "fetch_kalshi", down)
    b = bd.build_board(DAY)
    assert b.sources == {"Polymarket": None, "Statz": None, "Kalshi": "ConnectionError: kalshi refused"} and b.kalshi is None
    monkeypatch.setattr(bd, "fetch_kalshi", lambda day: (KALSHI, []))
    b = bd.build_board(DAY)
    assert b.sources["Kalshi"] is None and b.kalshi_counts["matched"] == 3 and b.kalshi_combo == set()


# --- the checker: implied combo price per venue ---


def leg(cost, kcost, status="matched", combo=True):
    return {"p_adj": 0.9, "team": "PHI", "opponent": "ATL", "game_date": "2026-12-04", "cost": cost,
            "kalshi_cost": kcost, "kalshi_status": status, "kalshi_combo_ok": combo}


def test_checker_venue_totals_and_kalshi_combo_support():
    c = check([leg(0.9, 0.8), leg(0.5, 0.6)], None)
    assert c["venues"]["polymarket"] == {"price": pytest.approx(0.45), "multiplier": pytest.approx(1 / 0.45), "missing": 0}
    assert c["venues"]["kalshi"]["price"] == pytest.approx(0.48) and c["kalshi_combo"] == "supported"
    c = check([leg(0.9, 0.8), leg(0.5, None, status="no market", combo=None)], None)
    assert c["venues"]["kalshi"] == {"price": None, "multiplier": None, "missing": 1} and c["kalshi_combo"] == "not offered"
    assert check([leg(0.9, 0.8, combo=False), leg(0.5, 0.6)], None)["kalshi_combo"] == "not offered"
    unknown = check([leg(0.9, None, status="?", combo=None), leg(0.5, 0.6)], None)
    assert unknown["kalshi_combo"] == "?" and unknown["venues"]["kalshi"]["missing"] == 1
    manual = {"p_adj": None, "team": "BOS", "opponent": "NYK", "game_date": "2026-12-04"}  # no prices at all
    assert check([leg(0.9, 0.8), manual], None)["kalshi_combo"] == "?"


# --- the same stake on both venues (Kalshi fee schedule, July 2026: per order, rounded up to $0.0001) ---


def test_order_totals_use_each_venues_rounding():
    from spi.analytics import kalshi_order, polymarket_order
    # Polymarket: 12 x 0.82 = 9.84; fee 0.11 x 12 x 0.82 x 0.18 = 0.194832 -> 0.19 (nearest cent) = 10.03
    assert polymarket_order(12, 0.82, 0.11) == pytest.approx(10.03)
    # Kalshi: 12 x 0.81 = 9.72; fee 0.07 x 12 x 0.81 x 0.19 = 0.129276; 9.849276 rounded UP to 9.8493
    assert kalshi_order(12, 0.81) == pytest.approx(9.8493)
    assert kalshi_order(1, 0.50) == pytest.approx(0.5175)  # 0.5 + 0.0175 exactly: no rounding
    assert kalshi_order(3, 0.33) == pytest.approx(1.0365)  # 0.99 + 0.046431 = 1.036431, rounded UP to 1.0365


def test_order_costs_for_a_stake():
    from spi.analytics import ORDER_ROUNDING, order_costs
    # all-in per contract: Polymarket 0.82 + 0.016236 = 0.836236 (dearer); $10 / 0.836236 = 11.96 -> 11 contracts
    o = order_costs(10, 0.82, 0.11, 0.81)
    # Polymarket 11 x 0.82 = 9.02 + 0.178596 -> 0.18 = 9.20; Kalshi 8.91 + 0.118503 -> 9.0286 (rounded up)
    assert o == {"contracts": 11, "polymarket": pytest.approx(9.20), "kalshi": pytest.approx(9.0286), "cheaper": "kalshi"}
    assert order_costs(0.5, 0.90, 0.11, 0.90) is None  # $0.50 can't buy one contract
    # 1 contract at 0.50: Polymarket 0.50 + 0.0275 -> 0.03 (nearest cent) = 0.53; Kalshi 0.5175.
    # A 0.0125 gap is more than rounding (0.0051): Kalshi. At 0.99 / 0.99: Polymarket 0.99 + 0.001089 -> 0.00 = 0.99,
    # Kalshi 0.99 + 0.000693 -> 0.9907: 0.0007 apart, inside the rounding error -> same.
    assert order_costs(0.6, 0.50, 0.11, 0.50)["cheaper"] == "kalshi"
    same = order_costs(1, 0.99, 0.11, 0.99)
    assert same["contracts"] == 1 and same["cheaper"] == "same" and ORDER_ROUNDING == pytest.approx(0.0051)


def test_stake_changes_the_comparison_not_the_edge():
    b = hale_board({10: 0.90})
    k = prop(mk("KXNBAPTS", "points", "Marcus Hale", 10, "PHI", ask=0.80), "PTS")
    b.kalshi, b.kalshi_combo = {"m10": k}, set()
    r10 = b.score(stake=10).iloc[0]
    r100 = b.score(stake=100).iloc[0]
    # Polymarket all-in 0.9099 is dearer: $10 -> 10 contracts (9.00 + 0.099 -> 0.10 = 9.10); Kalshi 8.00 + 0.112 = 8.112
    assert (r10.stake_contracts, r10.stake_polymarket, r10.stake_kalshi) == (10, pytest.approx(9.10), pytest.approx(8.112))
    assert r100.stake_contracts == 109 and r10.edge_adj == r100.edge_adj
