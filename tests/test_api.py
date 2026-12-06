"""The JSON API, offline: build_board and fetch_book are replaced with fixture-backed fakes."""

import json
from datetime import date, datetime, timezone
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

import api
import spi.board as bd
import spi.picks as pk
from spi.board import Board
from spi.models import Injury, Match, StatzPlayer
from spi.sources.polymarket import parse_book, parse_event
from spi.sources.statz import parse_game_log, parse_games, parse_team_grid

FX = Path(__file__).parent / "fixtures"
EVENT = json.loads((FX / "polymarket/event_nba-phi-atl-2026-12-04_trimmed.json").read_text())["event"]
JJ_PTS = "astatc-nba-phi-atl-2026-12-04-pts-dorpik-gte10"


def sc(name):
    return json.loads((FX / f"statz/{name}.json").read_text())["structuredContent"]


def fake_board(day, simulate=frozenset()):
    """Props from the Polymarket fixture matched by hand to the synthetic Statz players:
    Marcus Hale PTS 6+ (16/16) and 15+ (11/16), Dorian Pike PTS 10+ (18/18)."""
    props, skipped = parse_event(EVENT, datetime(2026, 12, 4, 12, tzinfo=timezone.utc))
    emb = next(p for p in props if p.player_name == "Marcus Hale")
    jj = next(p for p in props if p.market_slug == JJ_PTS)
    E = StatzPlayer(name="Marcus Hale", slug="marcus-hale", team="PHI")
    J = StatzPlayer(name="Dorian Pike", slug="dorian-pike", team="ATL")
    matches = [Match(prop=emb.model_copy(update={"line": 6, "yes_best_ask": 0.90, "market_slug": "emb6"}), player=E, method="exact", team_mismatch=False),
               Match(prop=emb.model_copy(update={"line": 15, "yes_best_ask": 0.60, "market_slug": "emb15"}), player=E, method="exact", team_mismatch=False),
               Match(prop=jj.model_copy(update={"yes_best_ask": 0.88}), player=J, method="exact", team_mismatch=False)]
    b = Board(day=day, fetched_at=datetime(2026, 12, 4, 12, tzinfo=timezone.utc), sources={"Polymarket": None, "Statz": None},
              prop_count=3, skipped=skipped, matches=matches,
              logs={"marcus-hale": parse_game_log(sc("game_log_marcus_hale")), "dorian-pike": parse_game_log(sc("game_log_dorian_pike"))},
              grids={"PHI": parse_team_grid(sc("team_game_by_game_phi_minutes"), "PHI")},
              injuries={"ATL": [Injury(name="Dorian Pike", slug="dorian-pike", team="ATL", status="Out", return_date=None, note="ankle")]},
              games=parse_games(sc("games_2026-12-04")), played_yesterday=set())
    return b


def fake_book(slug):
    """Deep books at the quoted ask for the Hale legs; Pike's is the fixture book (7 @ 0.98, 8 @ 0.99)."""
    if slug == JJ_PTS:
        return parse_book(json.loads((FX / f"polymarket/book_{JJ_PTS}.json").read_text()))
    return {"asks": [({"emb6": 0.90, "emb15": 0.60}[slug], 1000.0)], "bids": []}


@pytest.fixture
def client(monkeypatch, tmp_path):
    monkeypatch.setattr(api, "build_board", fake_board)
    monkeypatch.setattr(bd, "fetch_book", fake_book)
    monkeypatch.setattr(pk, "PICKS_PATH", tmp_path / "picks.csv")
    api._boards.clear()
    return TestClient(api.app)


def new(client):
    r = client.post("/api/boards", json={"date": "2026-12-04"})
    assert r.status_code == 200
    return r.json()


def test_board_summary(client):
    s = new(client)
    assert s["sources"] == {"Polymarket": None, "Statz": None} and s["matched"] == 3
    assert [(g["key"], g["home"]["win_probability"]) for g in s["games"]] == [("PHI-ATL", 52.4), ("SAS-DAL", 28.2)]
    assert next(g for g in s["games"] if g["key"] == "PHI-ATL")["props"] == 3


def test_legs_default_filters_rank_and_out_last(client):
    s = new(client)
    out = client.get(f"/api/boards/{s['id']}/legs").json()
    # streak >= 15: Hale 6+ (16) and Pike 10+ (18, but Out); Hale 15+ has a shorter streak
    assert [(l["market_slug"], l["injury"]) for l in out["legs"]] == [("emb6", "Healthy"), (JJ_PTS, "Out")]
    assert out["featured"]["market_slug"] == "emb6"  # Out players are never featured
    leg = out["legs"][0]
    assert leg["streak_label"] == "16" and leg["fee"] == pytest.approx(0.11 * 0.9 * 0.1)
    assert leg["last10"] == [True] * 10 and leg["flag_text"] == "proj<line?"  # no Statz projection: unknown


def test_legs_pill_and_game_filters(client):
    s = new(client)
    base = f"/api/boards/{s['id']}/legs?min_streak=0"  # include the 15+ leg (streak 0)
    assert len(client.get(base).json()["legs"]) == 3
    assert client.get(base + "&stat=REB").json()["legs"] == []
    assert len(client.get(base + "&game=SAS-DAL").json()["legs"]) == 0
    assert len(client.get(base + "&game=PHI-ATL").json()["legs"]) == 3
    assert len(client.get(base + "&hide=injury").json()["legs"]) == 2  # Pike is Out
    emb15 = next(l for l in client.get(base).json()["legs"] if l["market_slug"] == "emb15")
    assert emb15["last10"][:3] == [False, True, True]  # 12, 18, 24 vs 15+


def test_bad_params_are_rejected(client):
    s = new(client)
    assert client.get(f"/api/boards/{s['id']}/legs?stat=BLK").status_code == 422
    assert client.get(f"/api/boards/{s['id']}/legs?tier=nope").status_code == 422
    assert client.get("/api/boards/expired/legs").status_code == 404


def test_leg_detail_with_depth(client):
    s = new(client)
    d = client.get(f"/api/boards/{s['id']}/legs/emb15").json()
    assert d["leg"]["player"] == "Marcus Hale" and d["leg"]["line"] == 15
    assert d["games"][0] == {"date": "2026-12-01", "opponent": "MEM", "home": True, "min": 34, "pts": 12, "reb": 9,
                             "ast": 7, "fg3m": 0, "value": 12, "hit": False}
    assert d["depth"]["asks"][0] == [0.6, 1000.0] and d["depth_error"] is None
    assert "last fair market price" in d["rules_text"]


def test_board_reads_no_books_and_detail_reads_one(client, monkeypatch):
    seen = []
    monkeypatch.setattr(bd, "fetch_book", lambda slug: seen.append(slug) or fake_book(slug))
    s = new(client)
    out = client.get(f"/api/boards/{s['id']}/legs").json()
    assert seen == [] and out["legs"][0]["cost"] == pytest.approx(0.90 + 0.11 * 0.9 * 0.1)  # best ask + fee
    client.get(f"/api/boards/{s['id']}/legs/emb6")
    client.get(f"/api/boards/{s['id']}/legs/emb6")  # same refresh: no refetch
    assert seen == ["emb6"]


def test_leg_detail_depth_failure_is_an_error_not_data(client, monkeypatch):
    def down(slug):
        raise ConnectionError("refused")
    monkeypatch.setattr(bd, "fetch_book", down)
    d = client.get(f"/api/boards/{new(client)['id']}/legs/emb6").json()
    assert d["depth"] is None and d["depth_error"] == "ConnectionError: refused"


def test_log_pick_then_results(client):
    s = new(client)
    r = client.post(f"/api/boards/{s['id']}/legs/emb6/pick").json()
    assert r["logged"] and "0.910" in r["message"]  # ask 0.90 + fee 0.0099
    assert not client.post(f"/api/boards/{s['id']}/legs/emb6/pick").json()["logged"]
    res = client.get("/api/results").json()
    assert res["summary"]["pending"] == 1 and res["picks"][0]["cost"] == pytest.approx(0.9099)
    assert [b["bucket"] for b in res["calibration"]["p_adj"]] == ["<80", "80–85", "85–90", "90–95", "95–100"]


def test_failed_source_gives_no_rows(client, monkeypatch):
    monkeypatch.setattr(api, "build_board", lambda day, sim=frozenset(): Board(
        day=day, fetched_at=datetime(2026, 12, 4, tzinfo=timezone.utc), sources={"Polymarket": "ConnectError: refused", "Statz": None}))
    s = new(client)
    assert s["sources"]["Polymarket"] == "ConnectError: refused" and s["games"] == [] and not s["games_known"]
    assert client.get(f"/api/boards/{s['id']}/legs").json() == {"total_matched": 0, "passing": 0, "legs": [], "featured": None}


def test_featured_skips_non_positive_and_out_legs(client):
    s = new(client)
    out = client.get(f"/api/boards/{s['id']}/legs?min_streak=0&max_price=0.5").json()
    assert out["legs"] == [] and out["featured"] is None  # every ask > 0.5
    out = client.get(f"/api/boards/{s['id']}/legs?min_streak=0").json()
    # emb15: p_adj 11/16 = 0.6875 (prior capped at the hit rate) - (0.60 + 0.0264) = +0.061
    # emb6: 24/26 - (0.90 + 0.0099) = +0.013; Pike: Out -> never featured
    assert out["featured"]["market_slug"] == "emb15"
    assert out["legs"][-1]["market_slug"] == JJ_PTS  # Out last


