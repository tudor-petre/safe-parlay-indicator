"""Failure and edge states of build_board, offline: sources are monkeypatched."""

import json
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

import httpx
import pandas as pd
import pytest

from spi import board as bd
from spi.models import Match, StatzPlayer
from spi.sources.polymarket import parse_event
from spi.sources.statz import parse_game_log, parse_team_grid

FX = Path(__file__).parent / "fixtures"
EVENT = json.loads((FX / "polymarket/event_nba-phi-atl-2026-12-04_trimmed.json").read_text())["event"]
BEFORE_TIP = datetime(2026, 12, 4, 12, tzinfo=timezone.utc)
DAY = date(2026, 12, 4)


def fake_props(day, client=None, now=None):
    return parse_event(EVENT, now or BEFORE_TIP)


def no_statz(*a, **k):
    raise AssertionError("Statz must not be called")


def test_polymarket_failure_is_a_red_source_with_no_rows(monkeypatch):
    def down(*a, **k):
        raise httpx.ConnectError("connection refused")
    monkeypatch.setattr(bd, "fetch_nba_props", down)
    monkeypatch.setattr(bd, "_fetch_stats", no_statz)
    b = bd.build_board(DAY)
    assert b.sources == {"Polymarket": "ConnectError: connection refused", "Statz": None}
    assert b.prop_count == 0 and b.score().empty


def test_statz_failure_is_a_red_source_with_no_rows(monkeypatch):
    async def down(day, props, b):
        raise ExceptionGroup("unhandled errors in a TaskGroup", [httpx.ConnectTimeout("timed out")])
    monkeypatch.setattr(bd, "fetch_nba_props", fake_props)
    monkeypatch.setattr(bd, "_fetch_stats", down)
    b = bd.build_board(DAY)
    assert b.sources == {"Polymarket": None, "Statz": "ConnectTimeout: timed out"}  # unwrapped from the group
    assert b.prop_count == 8 and b.score().empty  # props known, but no rows without stats: never fake


@pytest.mark.parametrize("sim, failed", [("polymarket_down", "Polymarket"), ("statz_down", "Statz")])
def test_simulated_outages(monkeypatch, sim, failed):
    monkeypatch.setattr(bd, "fetch_nba_props", fake_props)
    monkeypatch.setattr(bd, "_fetch_stats", no_statz)
    b = bd.build_board(DAY, frozenset({sim}))
    assert "simulated outage" in b.sources[failed] and b.score().empty


def test_unknown_simulation_fails_loudly():
    with pytest.raises(ValueError, match="unknown simulations"):
        bd.build_board(DAY, frozenset({"typo"}))


def test_started_game_collapses_to_one_skipped_line(monkeypatch):
    monkeypatch.setattr(bd, "fetch_nba_props", fake_props)
    monkeypatch.setattr(bd, "_fetch_stats", no_statz)  # every prop skipped -> nothing to look up
    b = bd.build_board(DAY, frozenset({"started_game"}))
    assert b.prop_count == 0 and len(b.skipped) == 8
    assert bd.skipped_summary(b.skipped) == ["nba-phi-atl-2026-12-04: 8 markets, game already started"]


def test_skipped_summary_keeps_other_reasons_per_market():
    _, started = parse_event(EVENT, BEFORE_TIP + timedelta(days=1))
    other = started[0].model_copy(update={"slug": "m-x", "reason": "no YES ask (nobody selling)"})
    assert bd.skipped_summary(started + [other]) == [
        "nba-phi-atl-2026-12-04: 8 markets, game already started", "m-x: no YES ask (nobody selling)"]


def hale_board(asks: dict[int, float]):
    """PTS legs for the synthetic Marcus Hale (line -> ask). He scored >= 6 in all 16 games, so 6+ and 1+ are 16-game streaks."""
    log = parse_game_log(json.loads((FX / "statz/game_log_marcus_hale.json").read_text())["structuredContent"])
    grid = parse_team_grid(json.loads((FX / "statz/team_game_by_game_phi_minutes.json").read_text())["structuredContent"], "PHI")
    props, _ = fake_props(DAY)
    pts = next(p for p in props if p.player_name == "Marcus Hale")
    player = StatzPlayer(name="Marcus Hale", slug="marcus-hale", team="PHI")
    matches = [Match(prop=pts.model_copy(update={"line": line, "yes_best_ask": ask, "market_slug": f"m{line}"}),
                     player=player, method="exact", team_mismatch=False) for line, ask in asks.items()]
    return bd.Board(day=DAY, fetched_at=BEFORE_TIP, sources={"Polymarket": None, "Statz": None}, prop_count=len(asks),
                    matches=matches, logs={"marcus-hale": log}, grids={"PHI": grid})


def test_simulated_out_marks_the_top_player_out():
    b = hale_board({6: 0.90})
    bd._simulate_out(b)
    assert [(i.slug, i.status) for i in b.injuries["PHI"]] == [("marcus-hale", "Out")]
    assert "SIMULATED" in b.injuries["PHI"][0].note
    assert list(b.score().injury) == ["Out"]


def test_out_leg_ranks_below_a_lower_edge_healthy_leg():
    df = hale_board({6: 0.85, 1: 0.90}).score()  # same p_adj, so the cheaper 6+ leg has the higher edge
    ranked = bd.filter_and_rank(df, min_streak=15, max_price=0.95, stats=["PTS"], rank_by="edge_adj")
    assert list(ranked.line) == [6, 1]
    df.loc[df.line == 6, "injury"] = "Out"
    ranked = bd.filter_and_rank(df, min_streak=15, max_price=0.95, stats=["PTS"], rank_by="edge_adj")
    assert list(zip(ranked.line, ranked.injury)) == [(1, "Healthy"), (6, "Out")]


def test_filter_uses_ask_alone():
    df = hale_board({6: 0.90, 1: 0.90}).score()
    assert len(bd.filter_and_rank(df, min_streak=1, max_price=0.90, stats=["PTS"], rank_by="edge_adj")) == 2
    assert bd.filter_and_rank(df, min_streak=1, max_price=0.89, stats=["PTS"], rank_by="edge_adj").empty


# --- stake fills (Hale scored >= 6 and >= 1 in all 16 games: p_adj = (16 + 8) / 26 for both) ---

P_ADJ = (16 + 8) / 26
FILL = dict(stake=20, theta=0.11, rank_by="edge_adj")


def test_fill_prices_the_leg_past_a_dust_ask():
    df = hale_board({6: 0.82}).score()
    out = bd.with_fills(df, {"m6": {"asks": [(0.82, 0.01), (0.84, 21), (0.85, 242)], "bids": []}}, **FILL)
    r = out.iloc[0]
    contracts = 0.01 + 21 + 2.3518 / 0.85
    assert r.ask == 0.82 and r.fill_price == pytest.approx(20 / contracts)  # 0.8412
    assert r.cost == pytest.approx(r.fill_price + r.fee) and r.edge_adj == pytest.approx(P_ADJ - r.cost)
    assert not r.thin and r.fillable == pytest.approx(20) and "thin" not in r.flag_text


def test_thin_book_is_flagged_and_priced_at_what_it_fills():
    df = hale_board({6: 0.90}).score()
    r = bd.with_fills(df, {"m6": {"asks": [(0.90, 5), (0.95, 5)], "bids": []}}, **FILL).iloc[0]
    assert r.thin and r.fillable == pytest.approx(9.25) and r.fill_price == pytest.approx(0.925)
    assert r.flag_text.endswith("thin: $9.25 of $20")


def test_failed_book_keeps_best_ask_pricing_and_says_so():
    df = hale_board({6: 0.90}).score()
    r = bd.with_fills(df, {"m6": "ConnectError: refused"}, **FILL).iloc[0]
    assert r.book_error == "ConnectError: refused" and r.fill_price is None and "price unverified" in r.flag_text
    assert r.cost == pytest.approx(0.90 + 0.11 * 0.9 * 0.1)  # unchanged: the quoted ask + its fee


def test_book_with_no_asks_is_unpriced_and_ranked_last():
    df = hale_board({6: 0.90, 1: 0.95}).score()
    out = bd.with_fills(df, {"m6": {"asks": [], "bids": []}, "m1": {"asks": [(0.95, 1000)], "bids": []}}, **FILL)
    assert list(out.line) == [1, 6]
    assert pd.isna(out.iloc[1].edge_adj) and out.iloc[1].thin and "thin: no asks" in out.iloc[1].flag_text


def test_fills_re_rank_the_board():
    # by best ask the 6+ leg (0.82) beats the 1+ leg (0.90); its book above the dust is at 0.97
    df = hale_board({6: 0.82, 1: 0.90}).score()
    assert list(df.sort_values("edge_adj", ascending=False).line) == [6, 1]
    books = {"m6": {"asks": [(0.82, 0.01), (0.97, 1000)], "bids": []}, "m1": {"asks": [(0.90, 1000)], "bids": []}}
    assert list(bd.with_fills(df, books, **FILL).line) == [1, 6]


def test_ensure_books_fetches_each_market_once_per_refresh(monkeypatch):
    calls = []

    def fake(slug):
        calls.append(slug)
        if slug == "bad":
            raise ConnectionError("refused")
        return {"asks": [(0.9, 100)], "bids": []}

    monkeypatch.setattr(bd, "fetch_book", fake)
    b = hale_board({6: 0.90})
    b.ensure_books(["m6", "bad", "m6"])
    b.ensure_books(["m6", "bad"])
    assert calls == ["m6", "bad"]
    assert b.books["bad"] == "ConnectionError: refused" and b.books["m6"]["asks"] == [(0.9, 100)]


def test_unverified_leg_ranks_below_priced_legs_even_with_a_better_edge_at_ask():
    df = hale_board({6: 0.80, 1: 0.95}).score()
    at_ask = df.set_index("line").edge_adj
    assert at_ask[6] > at_ask[1]  # at the quoted ask, 6+ would rank first
    out = bd.with_fills(df, {"m6": "ConnectError: refused", "m1": {"asks": [(0.95, 1000)], "bids": []}}, **FILL)
    assert list(out.line) == [1, 6] and "price unverified" in out.iloc[1].flag_text


# --- pricing must always finish: a /book endpoint that hangs or keeps answering 429 ---

import threading as _threading
import time as _time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from spi import config
from spi.sources import polymarket as pm


def _gateway(monkeypatch, mode):
    """A real local HTTP server standing in for the Polymarket gateway; the board's fetch_book talks to it."""
    class H(BaseHTTPRequestHandler):
        def do_GET(self):
            if mode == "hang":
                _time.sleep(2)  # never answers within the client's timeout
                return
            self.send_response(429)
            self.send_header("Retry-After", "0.05")
            self.end_headers()

        def log_message(self, *a):
            pass

    srv = ThreadingHTTPServer(("127.0.0.1", 0), H)
    srv.daemon_threads = True
    _threading.Thread(target=srv.serve_forever, daemon=True).start()
    monkeypatch.setattr(pm, "GATEWAY", f"http://127.0.0.1:{srv.server_address[1]}")
    monkeypatch.setattr(pm, "_pause_until", 0.0)
    monkeypatch.setattr(config, "BOOK_TIMEOUT", 0.2)
    monkeypatch.setattr(config, "BOOK_RETRIES", 1)
    monkeypatch.setattr(config, "MAX_RETRY_WAIT", 0.05)
    return srv


@pytest.mark.parametrize("mode, error", [("hang", "Timeout"), ("429", "429")])
def test_pricing_finishes_when_books_hang_or_stay_rate_limited(monkeypatch, mode, error):
    srv = _gateway(monkeypatch, mode)
    b = hale_board({6: 0.90, 1: 0.95})
    t = _time.monotonic()
    b.price(["m6", "m1"], wait=10)
    elapsed = _time.monotonic() - t
    srv.shutdown()
    assert set(b.books) == {"m6", "m1"} and elapsed < 3  # 2 books x 2 tries, each capped: finished, not stuck
    assert all(isinstance(v, str) and error in v for v in b.books.values())
    out = bd.with_fills(b.score(), b.books, **FILL)
    assert all("price unverified" in f for f in out.flag_text) and out.book_error.notna().all()


def test_pricing_deadline_marks_the_rest_unverified(monkeypatch):
    monkeypatch.setattr(config, "PRICING_DEADLINE", 0)
    monkeypatch.setattr(bd, "fetch_book", lambda slug: pytest.fail("deadline passed: no more book calls"))
    b = hale_board({6: 0.90})
    b.price(["m6"], wait=5)
    assert b.books == {"m6": "pricing took over 0s"}
