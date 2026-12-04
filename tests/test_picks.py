"""Settlement and pick-log tests on synthetic Statz fixtures:
- Marcus Hale 2026-12-01 vs MEM (34 min): 12 pts, 9 reb, 7 ast, 0 3PM        -> hit / miss
- Hale sat out PHI's 2026-12-02 game vs DEN (blank in PHI's grid, no log row) -> DNP, void (LFMP)
- Theo Barnett 2026-11-25 vs MIA: left after 16 min with 6 pts, out since     -> early exit
"""

import json
from datetime import date, datetime, timezone
from pathlib import Path

import pandas as pd
import pytest

from spi import picks as pk
from spi.sources.statz import parse_game_log, parse_games, parse_team_grid

FX = Path(__file__).parent / "fixtures/statz"


def sc(name):
    return json.loads((FX / f"{name}.json").read_text())["structuredContent"]


HALE = parse_game_log(sc("game_log_marcus_hale"))
BARNETT = parse_game_log(sc("game_log_theo_barnett"))
PHI = parse_team_grid(sc("team_game_by_game_phi_minutes"), "PHI")
GAMES = {d: parse_games(sc(f"games_{d}")) for d in ("2026-11-25", "2026-12-01", "2026-12-02", "2026-12-04")}


def pick(slug="marcus-hale", stat="PTS", line=10, day="2026-12-01", cost=0.9099, **kw):
    return {"statz_slug": slug, "statz_team": "PHI", "stat": stat, "line": line, "game_date": day, "cost": cost,
            "status": pk.PENDING, "market_slug": f"m-{slug}-{stat}-{line}-{day}", "tip_off": f"{day}T23:00:00+00:00", **kw}


def settle(p, log):
    return pk.settle(p, final=pk.game_final(GAMES[p["game_date"]], "PHI"), log=log, grid=PHI)


def test_hit():
    out = settle(pick(line=10), HALE)
    assert (out["status"], out["actual"], out["minutes"]) == ("hit", 12, 34)
    assert out["pnl"] == pytest.approx(1 - 0.9099)  # +0.0901 per contract


def test_miss():
    out = settle(pick(line=15, cost=0.42), HALE)
    assert (out["status"], out["actual"]) == ("miss", 12)
    assert out["pnl"] == pytest.approx(-0.42)


def test_other_stats_use_their_column():
    assert settle(pick(stat="AST", line=8), HALE)["actual"] == 7
    assert settle(pick(stat="3PM", line=1), HALE)["status"] == "miss"  # 0 threes


def test_dnp_is_void_at_lfmp():
    out = settle(pick(day="2026-12-02"), HALE)
    assert out["status"] == "void (LFMP)" and out["pnl"] == 0.0 and out["minutes"] == 0
    assert "last fair market price" in out["note"]


@pytest.mark.parametrize("line, status, pnl", [(5, "hit", 1 - 0.80), (10, "miss", -0.80)])
def test_early_exit_settles_on_the_box_score(line, status, pnl):
    out = settle(pick(slug="theo-barnett", line=line, day="2026-11-25", cost=0.80), BARNETT)
    assert (out["status"], out["actual"], out["minutes"]) == (status, 6, 16)
    assert out["pnl"] == pytest.approx(pnl)


def test_game_not_final_or_unknown_stays_pending():
    assert settle(pick(day="2026-12-04"), HALE)["status"] == "pending"  # scheduled
    assert pk.settle(pick(), final=None, log=HALE, grid=PHI)["note"] == "game status unknown"


def test_final_but_box_score_not_in_yet_stays_pending():
    # game final, no log row, and PHI's grid doesn't have the date yet: can't tell DNP from lag
    p = pick(day="2026-12-03")
    assert pk.settle(p, final=True, log=HALE, grid=PHI)["status"] == "pending"


def test_grid_shows_minutes_but_log_lags_stays_pending():
    played = PHI.model_copy(update={"minutes": {**PHI.minutes, "marcus-hale": [30] + PHI.minutes["marcus-hale"][1:]}})
    assert pk.settle(pick(day="2026-12-02"), final=True, log=HALE, grid=played)["status"] == "pending"


def test_missing_log_never_voids():
    assert pk.settle(pick(day="2026-12-02"), final=True, log=None, grid=PHI)["status"] == "pending"


def test_zero_minute_row_is_void():
    zero = HALE.model_copy(update={"games": [HALE.games[0].model_copy(update={"minutes": 0, "pts": 0})]})
    assert pk.settle(pick(), final=True, log=zero, grid=PHI)["status"] == "void (LFMP)"


def frame(rows):
    return pd.DataFrame([{"status": s, "cost": c, "pnl": p, "p_raw": 1.0, "p_adj": q} for s, c, p, q in rows])


def test_summary_excludes_voids_and_pending():
    df = frame([("hit", 0.90, 0.10, 0.92), ("hit", 0.80, 0.20, 0.88), ("miss", 0.85, -0.85, 0.93),
                ("void (LFMP)", 0.90, 0.0, 0.91), ("pending", 0.90, None, 0.90)])
    s = pk.summary(df)
    assert (s["hits"], s["misses"], s["voids"], s["pending"]) == (2, 1, 1, 1)
    assert s["hit_rate"] == pytest.approx(2 / 3)
    assert s["staked"] == pytest.approx(2.55)  # 0.90 + 0.80 + 0.85
    assert s["pnl"] == pytest.approx(-0.55)  # 0.10 + 0.20 - 0.85
    assert s["pnl_per_dollar"] == pytest.approx(-0.55 / 2.55)  # -0.2157


def test_calibration_buckets():
    df = frame([("hit", 0.9, 0.1, 0.82), ("miss", 0.9, -0.9, 0.84), ("hit", 0.9, 0.1, 0.92),
                ("hit", 0.9, 0.1, 0.95), ("void (LFMP)", 0.9, 0.0, 0.93), ("hit", 0.9, 0.1, 0.70)])
    cal = pk.calibration(df, "p_adj").set_index("bucket")
    assert list(cal.picks) == [1, 2, 0, 1, 1]  # <80, 80–85, 85–90, 90–95, 95–100 (void left out)
    assert cal.loc["80–85", "predicted"] == pytest.approx(0.83) and cal.loc["80–85", "actual"] == 0.5
    assert cal.loc["95–100", "predicted"] == pytest.approx(0.95)  # 95 lands in the top bucket
    assert pk.calibration(df, "p_raw").set_index("bucket").loc["95–100", "picks"] == 5  # p_raw = 100%


def board_row(**kw):
    return {"player": "Marcus Hale", "statz_slug": "marcus-hale", "team": "PHI", "statz_team": "PHI", "opponent": "MEM",
            "stat": "PTS", "line": 10, "ask": 0.90, "fee": 0.0099, "cost": 0.9099, "p_raw": 1.0, "p_adj": 0.92,
            "edge_raw": 0.0901, "edge_adj": 0.0101, "comfort": 50.0, "streak": 15, "hits": 15, "games": 15,
            "flag_text": "B2B", "injury": "Questionable", "dnp_rule": "LFMP", "market_slug": "m1", "market_url": "u",
            "game_id": "nba-mem-phi-2026-12-01", "tip_off": datetime(2026, 12, 2, 0, 0, tzinfo=timezone.utc), **kw}


def test_new_pick_freezes_price_and_context():
    p = pk.new_pick(board_row(), datetime(2026, 12, 1, 18, tzinfo=timezone.utc))
    assert (p["cost"], p["flags"], p["injury"], p["status"]) == (0.9099, "B2B", "Questionable", "pending")
    assert p["game_date"] == "2026-12-01"  # 7 PM ET on Dec 1 is 00:00 UTC Dec 2


def test_csv_round_trip_and_no_duplicates(tmp_path):
    path = tmp_path / "picks.csv"
    p = pk.new_pick(board_row(), datetime(2026, 12, 1, 18, tzinfo=timezone.utc))
    assert pk.append_pick(p, path) and not pk.append_pick(p, path)
    df = pk.load_picks(path)
    assert len(df) == 1 and df.cost[0] == pytest.approx(0.9099) and df["flags"][0] == "B2B" and pd.isna(df.pnl[0])


def test_settle_pending_end_to_end(tmp_path, monkeypatch):
    path = tmp_path / "picks.csv"
    now = datetime(2026, 12, 4, 12, tzinfo=timezone.utc)
    rows = [board_row(market_slug="hit"), board_row(market_slug="dnp", tip_off=datetime(2026, 12, 3, 0, tzinfo=timezone.utc)),
            board_row(market_slug="later", tip_off=datetime(2026, 12, 5, 0, tzinfo=timezone.utc))]
    for r in rows:
        pk.append_pick(pk.new_pick(r, now), path)

    async def inputs(due):
        assert set(due.market_slug) == {"hit", "dnp"}  # not-yet-tipped picks aren't looked up
        return ({"2026-12-01": GAMES["2026-12-01"], "2026-12-02": GAMES["2026-12-02"]},
                {"marcus-hale": HALE}, {"PHI": PHI})

    monkeypatch.setattr(pk, "_inputs", inputs)
    assert pk.settle_pending(path, now) == (2, {})
    df = pk.load_picks(path).set_index("market_slug")
    assert list(df.status) == ["hit", "void (LFMP)", "pending"]
    assert df.pnl["hit"] == pytest.approx(0.0901) and df.settled_at["hit"] == now.isoformat()


def test_settle_pending_statz_down_changes_nothing(tmp_path, monkeypatch):
    path = tmp_path / "picks.csv"
    pk.append_pick(pk.new_pick(board_row(), datetime(2026, 12, 1, tzinfo=timezone.utc)), path)
    before = path.read_text()

    async def down(due):
        raise ExceptionGroup("g", [ConnectionError("refused")])

    monkeypatch.setattr(pk, "_inputs", down)
    assert pk.settle_pending(path, datetime(2026, 12, 4, tzinfo=timezone.utc)) == (0, {"Statz": "ConnectionError: refused"})
    assert path.read_text() == before
