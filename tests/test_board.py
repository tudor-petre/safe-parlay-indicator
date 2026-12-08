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
                    matches=matches, logs={"marcus-hale": log}, grids={"PHI": grid}, injuries={"PHI": []})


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


# --- price: best ask + fee, no stake (Hale scored >= 6 in all 16 games: p_adj = (16 + 8) / 26) ---

P_ADJ = (16 + 8) / 26


def test_edge_is_p_minus_best_ask_plus_fee():
    r = hale_board({6: 0.82}).score().iloc[0]
    fee = 0.11 * 0.82 * 0.18  # theta * ask * (1 - ask) = 0.016236
    assert r.ask == 0.82 and r.fee == pytest.approx(fee) and r.cost == pytest.approx(0.82 + fee)
    assert r.edge_adj == pytest.approx(P_ADJ - 0.82 - fee)  # 0.923077 - 0.836236 = 0.086841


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


# --- the detail panel's book read always finishes: a /book endpoint that hangs or keeps answering 429 ---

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
def test_book_read_finishes_when_books_hang_or_stay_rate_limited(monkeypatch, mode, error):
    srv = _gateway(monkeypatch, mode)
    b = hale_board({6: 0.90, 1: 0.95})
    t = _time.monotonic()
    b.ensure_books(["m6", "m1"])
    elapsed = _time.monotonic() - t
    srv.shutdown()
    assert set(b.books) == {"m6", "m1"} and elapsed < 3  # 2 books x 2 tries, each capped: finished, not stuck
    assert all(isinstance(v, str) and error in v for v in b.books.values())


def test_error_effects_name_what_each_failure_blanks():
    b = hale_board({6: 0.5, 10: 0.6})  # 2 PHI legs, both Marcus Hale
    errors = {"game log marcus-hale": "x", "injuries PHI": "x", "search Tomas Vidovic": "x",
              "points allowed ranks": "x", "schedule 2026-12-04": "x", "schedule 2026-12-03": "x", "odd thing": "x"}
    fx = bd.error_effects(errors, b.matches, DAY)
    assert fx["game log marcus-hale"] == "2 props of marcus-hale left off the board"
    assert fx["injuries PHI"].endswith("injury Unknown, injury flag ? on 2 PHI legs")
    assert fx["search Tomas Vidovic"].startswith("Tomas Vidovic's props unmatched")
    assert fx["points allowed ranks"] == "matchup flag ? on every leg"
    assert fx["schedule 2026-12-04"].startswith("blowout flag ?") and fx["schedule 2026-12-03"].startswith("back-to-back")
    assert fx["odd thing"] == "effect not mapped"


def test_statz_failures_are_logged_with_their_effect(monkeypatch, caplog):
    monkeypatch.setattr(bd, "fetch_nba_props", lambda day: (fake_props(day)[0], []))
    async def partial(day, props, b):
        b.errors["projections PHI"] = "StatzError: get_player_projections({'team': 'PHI'}): ReadTimeout: "
    monkeypatch.setattr(bd, "_fetch_stats", partial)
    with caplog.at_level("WARNING", logger="spi.board"):
        bd.build_board(DAY)
    assert "[projections PHI] StatzError: get_player_projections" in caplog.text and "projection flag ?" in caplog.text


def test_failed_injury_report_is_unknown_not_healthy():
    from spi.filters import add_flags, apply_filters
    b = hale_board({6: 0.85, 1: 0.90})
    ok = b.score()
    b.injuries = {}  # the PHI injury call failed
    df = b.score()
    assert set(df.injury) == {"Unknown"}
    assert df[["p_adj", "edge_adj", "edge_raw"]].equals(ok[["p_adj", "edge_adj", "edge_raw"]])  # p and edge unchanged
    flagged = add_flags(df, games=None, played_yesterday=None, minutes_ratio=0.7, minutes_max_std=6,
                        blowout_threshold=80, projection_margin=0, injury_statuses=["Out"], def_ranks=None,
                        leaders={"PHI": []}, injuries=b.injuries, cushion_pct=0.1, bench_minutes=15)
    assert list(flagged.flag_injury) == [None, None] and all("injury?" in t for t in flagged.flag_text)
    assert len(apply_filters(flagged, [])) == 2 and len(apply_filters(flagged, ["injury"])) == 0


def test_slate_wide_unpublished_leaves_flag_text_but_keeps_none_and_p():
    from spi.filters import add_flags
    b = hale_board({6: 0.85})
    df = b.score()
    kw = dict(games=None, played_yesterday=None, minutes_ratio=0.7, minutes_max_std=6, blowout_threshold=80,
              projection_margin=0, injury_statuses=["Out"], def_ranks=None, leaders={"PHI": []},
              injuries=b.injuries, cushion_pct=0.1, bench_minutes=15)
    per_leg, slate = add_flags(df, **kw), add_flags(df, **kw, slate_unpublished=["projection", "blowout"])
    assert "proj<line?" in per_leg.flag_text[0] and "blowout?" in per_leg.flag_text[0]
    assert "proj<line?" not in slate.flag_text[0] and "blowout?" not in slate.flag_text[0]
    assert slate.flag_projection[0] is None and slate.flag_blowout[0] is None and slate.slate_unpublished[0] == ["projection", "blowout"]
    assert slate[["p_adj", "edge_adj"]].equals(per_leg[["p_adj", "edge_adj"]])
    b.projections = {"PHI": []}
    assert b.unpublished == ["projection"]


def test_min_hit_rate_hides_legs_below_it_and_changes_nothing_else():
    df = hale_board({6: 0.5, 20: 0.3, 30: 0.1}).score()
    rates = dict(zip(df.line, df.hit_rate))
    assert rates[6] == 1.0 and 0 < rates[30] < rates[20] < 1  # H/G from the same window as p
    kw = dict(min_streak=0, max_price=0.95, stats=["PTS"], rank_by="edge_adj")
    base = bd.filter_and_rank(df, **kw)
    assert bd.filter_and_rank(df, **kw, min_hit_rate=0.0).equals(base)
    cut = rates[20]  # exactly at the minimum is kept
    kept = bd.filter_and_rank(df, **kw, min_hit_rate=cut)
    assert sorted(kept.line) == [6, 20]
    assert kept.equals(base[base.line.isin([6, 20])].reset_index(drop=True))  # same p, edge and order
    assert list(bd.filter_and_rank(df, **kw, min_hit_rate=1.0).line) == [6]
