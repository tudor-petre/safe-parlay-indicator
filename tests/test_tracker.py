"""Live combo tracker: Polymarket game/market state, leg and combo status, the shared TTL cache. Offline."""

import json
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

import api
from spi import tracker as tr
from spi.models import LiveGame, LiveStat, MarketState
from spi.sources.polymarket import parse_event_state

FX = Path(__file__).parent / "fixtures/polymarket"
RESOLVED = json.loads((FX / "event_nba-cha-tor-2026-12-07_resolved_trimmed.json").read_text())["event"]
OPEN = json.loads((FX / "event_nba-phi-atl-2026-12-04_trimmed.json").read_text())["event"]
HIT_SLUG, MISS_SLUG = "astatc-nba-cha-tor-2026-12-07-pts-bramil-gte10", "astatc-nba-cha-tor-2026-12-07-pts-allgra-gte10"
GID = "nba-cha-tor-2026-12-07"


def leg(slug=HIT_SLUG, player="Brandon Miller", stat="PTS", line=10, gid=GID, team="CHA", opp="TOR"):
    return {"game_id": gid, "market_slug": slug, "player": player, "team": team, "opponent": opp,
            "stat": stat, "line": line, "tip_off": "2026-12-08T00:30:00+00:00"}


# --- Polymarket state (real responses) ---


def test_resolved_event_gives_final_period_and_hit_and_miss():
    period, markets = parse_event_state(RESOLVED)
    assert period == "FT"
    assert markets[HIT_SLUG] == MarketState(status="hit") and markets[MISS_SLUG] == MarketState(status="miss")


def test_open_markets_are_open_even_though_outcome_prices_hold_quotes():
    period, markets = parse_event_state(OPEN)
    assert period == "NS" and markets and all(m.status == "open" for m in markets.values())


def test_a_resolved_price_between_0_and_1_is_a_void_at_that_price():
    ev = {"period": "FT", "markets": [{"slug": "x", "status": "MARKET_STATUS_RESOLVED", "outcomePrices": '["0.85","0.15"]'}]}
    assert parse_event_state(ev)[1]["x"] == MarketState(status="void", price=0.85)


# --- leg and combo status (pure) ---


def test_status_comes_from_the_market_only_and_stats_only_move_the_bar():
    crossed = LiveStat(pts=14, reb=2, ast=1, fg3m=2)
    pending = tr.leg_state(leg(), MarketState(status="open"), crossed)
    assert pending["status"] == "pending" and pending["value"] == 14 and pending["progress"] == 1.0  # crossed, not settled
    partial = tr.leg_state(leg(), MarketState(status="open"), LiveStat(pts=6, reb=0, ast=0, fg3m=0))
    assert partial["progress"] == pytest.approx(0.6)
    hit = tr.leg_state(leg(), MarketState(status="hit"), None)
    assert hit["status"] == "hit" and hit["value"] is None and hit["progress"] == 1.0
    miss = tr.leg_state(leg(), MarketState(status="miss"), None)
    assert miss["status"] == "miss" and miss["progress"] is None
    void = tr.leg_state(leg(), MarketState(status="void", price=0.85), None)
    assert void["status"] == "void" and void["void_price"] == 0.85
    assert tr.leg_state(leg(slug=None), None, None)["status"] == "no market"


@pytest.mark.parametrize("statuses, periods, expected", [
    (["hit", "miss", "pending"], ["Q2"], "lost"),
    (["hit", "hit"], ["FT"], "won"),
    (["hit", "void"], ["FT"], "settles at LFMP"),
    (["hit", "no market"], ["FT"], "can't resolve (manual leg)"),
    (["pending", "hit"], ["NS", "Q3"], "live"),
    (["pending", "pending"], ["NS", ""], "not started"),
])
def test_combo_status(statuses, periods, expected):
    assert tr.combo_status(statuses, periods) == expected


def test_matchup_from_event_slug_maps_polymarket_abbreviations():
    assert tr.matchup("nba-gs-no-2026-12-07", []) == ("GSW", "NOP")
    assert tr.matchup("statz-123", [leg(team="BOS", opp="NYK")]) == ("BOS", "NYK")


# --- the shared cache ---


class Clock:
    def __init__(self):
        self.t = 0.0

    def __call__(self):
        return self.t


class FakeState:
    """Polymarket event state that the test changes between reads; counts upstream calls."""

    def __init__(self, period="NS", hit="open"):
        self.period, self.hit, self.calls, self.fail = period, hit, 0, False

    def __call__(self, slug):
        self.calls += 1
        if self.fail:
            raise TimeoutError("gateway timed out")
        return self.period, {HIT_SLUG: MarketState(status=self.hit)}


def test_cache_ttl_before_tip_live_and_never_after_final():
    clock, state = Clock(), FakeState()
    c = tr.TrackerCache(fetch_state=state, clock=clock)
    c.view([leg()]); c.view([leg()])
    assert state.calls == 1  # two readers, one upstream call
    clock.t = tr.STATE_TTL_BEFORE - 1; c.view([leg()])
    assert state.calls == 1
    clock.t = tr.STATE_TTL_BEFORE; state.period = "Q1"
    assert c.view([leg()])["status"] == "live" and state.calls == 2
    clock.t += tr.STATE_TTL_LIVE; state.period, state.hit = "FT", "hit"
    v = c.view([leg()])
    assert v["status"] == "won" and v["done"] and v["games"][0]["final"] and state.calls == 3
    clock.t += 10 * tr.STATE_TTL_BEFORE
    c.view([leg()])
    assert state.calls == 3  # final and resolved: never fetched again


def test_final_game_waiting_for_results_keeps_polling():
    clock, state = Clock(), FakeState(period="FT", hit="open")
    c = tr.TrackerCache(fetch_state=state, clock=clock)
    assert c.view([leg()])["games"][0]["legs"][0]["status"] == "pending"
    clock.t = tr.STATE_TTL_LIVE
    c.view([leg()])
    assert state.calls == 2


def test_failure_keeps_last_good_data_marked_stale():
    clock, state = Clock(), FakeState(period="Q2")
    c = tr.TrackerCache(fetch_state=state, clock=clock)
    c.view([leg()])
    clock.t, state.fail = 90, True
    g = c.view([leg()])["games"][0]
    assert g["period"] == "Q2" and g["stale"] == {"error": "TimeoutError: gateway timed out", "age_s": 90}
    clock.t, state.fail = 150, False
    assert c.view([leg()])["games"][0]["stale"] is None


def test_failure_with_no_data_yet_falls_back_to_pending():
    clock, state = Clock(), FakeState()
    state.fail = True
    v = tr.TrackerCache(fetch_state=state, clock=clock).view([leg()])
    g = v["games"][0]
    assert g["period"] == "" and g["stale"]["age_s"] is None and g["legs"][0]["status"] == "pending"
    assert v["status"] == "not started"


def test_manual_legs_are_never_fetched():
    state = FakeState()
    v = tr.TrackerCache(fetch_state=state, clock=Clock()).view([leg(slug=None, gid="statz-7838")])
    assert state.calls == 0 and v["games"][0]["legs"][0]["status"] == "no market"


class FakeLive:
    def __init__(self):
        self.box_calls = 0

    def get_live_games(self, day):
        return [LiveGame(game_id="g1", away="CHA", home="TOR", status="Q3 4:10", final=False, away_score=70, home_score=75)]

    def get_box_score(self, game_id):
        self.box_calls += 1
        return {"brandon miller": LiveStat(pts=8, reb=3, ast=2, fg3m=1)}


def test_live_provider_moves_bars_and_score_but_not_status():
    clock, state, live = Clock(), FakeState(period="Q3"), FakeLive()
    c = tr.TrackerCache(fetch_state=state, live=live, clock=clock)
    g = c.view([leg()])["games"][0]
    assert g["score"] == [70, 75] and g["live_status"] == "Q3 4:10"
    row = g["legs"][0]
    assert row["value"] == 8 and row["progress"] == pytest.approx(0.8) and row["status"] == "pending"
    clock.t = tr.LIVE_TTL
    c.view([leg()])
    assert live.box_calls == 2


# --- the endpoint ---


def test_tracker_endpoint(monkeypatch):
    monkeypatch.setattr(api, "_tracker", tr.TrackerCache(fetch_state=FakeState(period="FT", hit="hit"), clock=Clock()))
    client = TestClient(api.app)
    out = client.post("/api/tracker", json={"legs": [leg(), leg(slug=None, gid="statz-1", player="J. Doe")]}).json()
    assert out["status"] == "can't resolve (manual leg)" and out["hit"] == 1 and out["legs"] == 2
    assert client.post("/api/tracker", json={"legs": []}).status_code == 422
