import copy
import json
from datetime import date, datetime, timezone
from pathlib import Path

import httpx
import pytest

from spi.sources.polymarket import fetch_nba_props, parse_event, select_event_slugs, team_abbr, value_needed

FX = Path(__file__).parent / "fixtures" / "polymarket"
EVENT = json.loads((FX / "event_nba-phi-atl-2026-12-04_trimmed.json").read_text())["event"]
LEAGUE = json.loads((FX / "league_nba_events.json").read_text())
BEFORE_TIP = datetime(2026, 12, 4, 12, tzinfo=timezone.utc)  # game tips 2026-12-05T00:00Z
JJ_PTS = "astatc-nba-phi-atl-2026-12-04-pts-dorpik-gte10"


def event_with(slug, **changes):
    ev = copy.deepcopy(EVENT)
    m = next(m for m in ev["markets"] if m["slug"] == slug)
    for k, v in changes.items():
        if v is None:
            m.pop(k, None)
        else:
            m[k] = v
    return ev


def test_value_needed():
    assert value_needed(10) == 10
    assert value_needed(10.0) == 10
    assert value_needed(9.5) == 10


def test_team_abbr_maps_polymarket_to_nba():
    assert [team_abbr(a) for a in ("gs", "no", "ny", "pho", "sa", "phi")] == ["GSW", "NOP", "NYK", "PHX", "SAS", "PHI"]


def test_parse_event_fixture():
    props, skipped = parse_event(EVENT, BEFORE_TIP)
    assert skipped == []
    # 2 props per stat; steals and moneyline markets are out of scope and ignored
    assert sorted(p.stat for p in props) == ["3PM", "3PM", "AST", "AST", "PTS", "PTS", "REB", "REB"]
    jj = next(p for p in props if p.market_slug == JJ_PTS)
    assert (jj.player_name, jj.team, jj.opponent, jj.line) == ("Dorian Pike", "ATL", "PHI", 10)
    assert (jj.yes_best_ask, jj.yes_best_bid, jj.spread) == (0.98, 0.88, 0.10)
    assert jj.game_id == "nba-phi-atl-2026-12-04"
    assert jj.tip_off == datetime(2026, 12, 5, tzinfo=timezone.utc)
    assert jj.market_url == "https://polymarket.us/sports/nba/nba-phi-atl-2026-12-04"
    assert jj.dnp_rule == "LFMP"
    assert "10 or more points" in jj.rules_text
    galloway = next(p for p in props if p.player_name == "Hart Galloway")
    assert (galloway.team, galloway.opponent, galloway.stat, galloway.line) == ("PHI", "ATL", "3PM", 1)


def test_half_line_over_normalizes_up():
    desc = EVENT["markets"][4]["description"].replace("records 10 or more points", "records more than 9.5 points")
    props, skipped = parse_event(event_with(JJ_PTS, line=9.5, description=desc), BEFORE_TIP)
    assert next(p for p in props if p.market_slug == JJ_PTS).line == 10


@pytest.mark.parametrize("changes, reason", [
    ({"bestAskQuote": None}, "no YES ask"),
    ({"metadata": {"statLabel": "Pts"}}, "no metadata.playerName"),
    ({"line": None}, "no line"),
    ({"status": "MARKET_STATUS_HALTED"}, "market not open"),
    ({"description": "This market will settle to Yes if Dorian Pike records fewer than 10 points."}, "at least/over"),
])
def test_unparseable_market_is_skipped_with_reason(changes, reason):
    props, skipped = parse_event(event_with(JJ_PTS, **changes), BEFORE_TIP)
    assert JJ_PTS not in {p.market_slug for p in props}
    assert [s.slug for s in skipped] == [JJ_PTS] and reason in skipped[0].reason


def test_player_on_neither_team_is_skipped():
    ev = event_with(JJ_PTS)
    m = next(m for m in ev["markets"] if m["slug"] == JJ_PTS)
    m["marketSides"][0]["team"]["abbreviation"] = "bos"
    _, skipped = parse_event(ev, BEFORE_TIP)
    assert "'BOS' not one of the game's teams" in skipped[0].reason


def test_changed_dnp_wording_keeps_prop_but_flags_rule():
    desc = EVENT["markets"][4]["description"].replace("last fair market price", "value of $0.00", 1)
    props, _ = parse_event(event_with(JJ_PTS, description=desc), BEFORE_TIP)
    assert next(p for p in props if p.market_slug == JJ_PTS).dnp_rule == "UNKNOWN"


def test_started_game_is_skipped():
    props, skipped = parse_event(EVENT, datetime(2026, 12, 5, 0, 1, tzinfo=timezone.utc))
    assert props == [] and len(skipped) == 8 and all("already started" in s.reason for s in skipped)


def test_select_event_slugs_uses_new_york_date():
    # nba-uta-por-2026-12-03 tips 03:00 UTC on Dec 4 = 10 PM ET on Dec 3
    assert select_event_slugs(LEAGUE, date(2026, 12, 3)) == ["nba-uta-por-2026-12-03"]
    assert select_event_slugs(LEAGUE, date(2026, 12, 4)) == ["nba-phi-atl-2026-12-04", "nba-sa-dal-2026-12-04"]


def test_fetch_nba_props_offline_with_one_failing_game():
    def handler(req: httpx.Request):
        if req.url.path == "/v2/leagues/nba/events":
            return httpx.Response(200, json=LEAGUE)
        if req.url.path == "/v1/events/slug/nba-phi-atl-2026-12-04":
            return httpx.Response(200, json={"event": EVENT})
        return httpx.Response(404, json={"message": "not found"})

    client = httpx.Client(base_url="https://gateway.polymarket.us", transport=httpx.MockTransport(handler))
    props, skipped = fetch_nba_props(date(2026, 12, 4), client, now=BEFORE_TIP)
    assert len(props) == 8
    assert [s.slug for s in skipped] == ["nba-sa-dal-2026-12-04"] and "game fetch failed" in skipped[0].reason


@pytest.mark.parametrize("now_utc, expected", [
    (datetime(2026, 12, 4, 1, 0, tzinfo=timezone.utc), date(2026, 12, 3)),   # 8 PM ET Dec 3: UTA@POR (10 PM) still to come
    (datetime(2026, 12, 4, 4, 0, tzinfo=timezone.utc), date(2026, 12, 4)),   # 11 PM ET Dec 3: it has tipped -> tomorrow
    (datetime(2026, 12, 4, 15, 0, tzinfo=timezone.utc), date(2026, 12, 4)),  # 10 AM ET Dec 4: PHI@ATL later today
])
def test_next_slate(now_utc, expected):
    from spi.sources.polymarket import next_slate
    assert next_slate(LEAGUE, now_utc) == expected


def test_skipped_markets_carry_their_game():
    _, skipped = parse_event(EVENT, datetime(2026, 12, 5, 0, 1, tzinfo=timezone.utc))
    assert {s.game_id for s in skipped} == {"nba-phi-atl-2026-12-04"}


def test_get_honors_retry_after_then_succeeds(monkeypatch):
    from spi.sources import polymarket as pm
    sleeps, calls = [], []
    monkeypatch.setattr(pm.time, "sleep", sleeps.append)
    monkeypatch.setattr(pm, "_pause_until", 0.0)

    def handler(req):
        calls.append(1)
        if len(calls) <= 2:
            return httpx.Response(429, headers={"Retry-After": "10"}, json={"message": "Too Many Requests"})
        return httpx.Response(200, json={"ok": True})

    client = httpx.Client(base_url="https://g", transport=httpx.MockTransport(handler))
    assert pm._get(client, "/x") == {"ok": True}
    assert sleeps == [pytest.approx(10.0, abs=0.1)] * 2  # the shared pause, set from Retry-After


def test_get_caps_wait_and_gives_up(monkeypatch):
    from spi.sources import polymarket as pm
    sleeps = []
    monkeypatch.setattr(pm.time, "sleep", sleeps.append)
    monkeypatch.setattr(pm, "_pause_until", 0.0)
    client = httpx.Client(base_url="https://g", transport=httpx.MockTransport(
        lambda req: httpx.Response(429, headers={"Retry-After": "600"}, json={})))
    with pytest.raises(httpx.HTTPStatusError):
        pm._get(client, "/x")
    assert sleeps == [pytest.approx(10.0, abs=0.1)] * 3  # capped at MAX_RETRY_WAIT; no sleep after the last try


def test_parse_book_levels_sorted_best_first():
    from spi.sources.polymarket import parse_book
    book = parse_book(json.loads((FX / f"book_{JJ_PTS}.json").read_text()))
    assert book["asks"] == [(0.98, 7.0), (0.99, 8.0)]
    assert book["bids"][:2] == [(0.88, 24.0), (0.87, 277.0)] and book["bids"][-1] == (0.01, 5007.0)
