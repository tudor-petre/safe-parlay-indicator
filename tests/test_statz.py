import asyncio
import pytest
import json
from datetime import date
from pathlib import Path
from types import SimpleNamespace

from spi.sources import statz as sz

FX = Path(__file__).parent / "fixtures" / "statz"


def raw(name):
    return json.loads((FX / f"{name}.json").read_text())


def sc(name):
    return raw(name)["structuredContent"]


def test_game_log_newest_first_with_current_team():
    log = sz.parse_game_log(sc("game_log_marcus_hale"))
    assert (log.slug, log.name, log.team, len(log.games)) == ("marcus-hale", "Marcus Hale", "PHI", 16)
    g = log.games[0]
    assert (g.date, g.opponent, g.home, g.minutes, g.pts, g.reb, g.ast, g.fg3m) == (date(2026, 12, 1), "MEM", True, 34, 12, 9, 7, 0)
    assert not any(g.dnp for g in log.games)  # Statz leaves DNP games out instead of 0-minute rows
    assert [g.date for g in log.games] == sorted((g.date for g in log.games), reverse=True)


def test_team_grid_roster_and_dnp_count():
    grid = sz.parse_team_grid(sc("team_game_by_game_phi_minutes"), "PHI")
    assert grid.dates[0] == date(2026, 12, 2) and len(grid.dates) == 15
    assert ("Marcus Hale", "marcus-hale", "PHI") in {(p.name, p.slug, p.team) for p in grid.roster}
    # Hale sat out 12/2, 11/28, 11/25, 11/23 and 11/15 of PHI's last 15
    assert grid.minutes["marcus-hale"][:3] == [None, 34, None]
    assert grid.dnp_count("marcus-hale") == 5
    assert grid.dnp_count("not-on-roster") is None


def test_injuries_per_team():
    inj = sz.parse_injuries(sc("injuries_atl"))
    assert sorted(i.status for i in inj) == ["Out"] * 4 + ["Questionable"] * 2
    ansah = next(i for i in inj if i.slug == "kofi-ansah")
    assert (ansah.team, ansah.return_date) == ("ATL", date(2026, 12, 12)) and "Foot Fracture" in ansah.note
    assert [i.status for i in sz.parse_injuries(sc("injuries_lal"))] == ["Day-To-Day"]


def test_games_win_probability_and_projected_score():
    g = next(g for g in sz.parse_games(sc("games_2026-12-04")) if g.away.abbr == "PHI")
    assert (g.game_id, g.home.abbr, g.status) == (7826, "ATL", "scheduled")
    assert (g.away.win_probability, g.home.win_probability, g.home.projected_points) == (47.6, 52.4, 112.9)


def test_projections_use_our_stat_names_including_threes():
    top = sz.parse_projections(sc("projections_points_2026-12-04"))[0]
    assert (top.slug, top.team, top.opponent) == ("bastien-oyelaran", "SAS", "DAL")
    assert top.values == {"PTS": 26.4, "REB": 11.8, "AST": 3.9, "3PM": 1.7}


def test_search():
    assert [(p.name, p.slug, p.team) for p in sz.parse_search(sc("search_vidovic"))] == [("Tomas Vidovic", "tomas-vidovic", "LAL")]


class FakeSession:
    """Answers get_player_game_log from fixtures; anything unknown comes back as a Statz error."""

    def __init__(self):
        self.calls = []

    async def call_tool(self, tool, args):
        self.calls.append((tool, args))
        name = {"marcus-hale": "game_log_marcus_hale", "tomas-vidovic": "game_log_tomas_vidovic"}.get(args.get("player"), "game_log_unknown_player")
        r = raw(name)
        return SimpleNamespace(is_error=r["isError"], structured_content=r["structuredContent"],
                               content=[SimpleNamespace(**c) for c in r["content"]])


def test_game_logs_dedupes_and_returns_errors_per_player():
    s = sz.Statz()
    s._session = FakeSession()
    out = asyncio.run(s.game_logs(["marcus-hale", "nobody", "tomas-vidovic", "marcus-hale"]))
    assert list(out) == ["marcus-hale", "nobody", "tomas-vidovic"]
    assert len(s._session.calls) == 3 and s._session.calls[0] == ("get_player_game_log", {"player": "marcus-hale", "limit": 30})
    assert out["marcus-hale"].team == "PHI" and out["tomas-vidovic"].team == "LAL"
    assert isinstance(out["nobody"], str) and "No NBA player on Statz matches" in out["nobody"]


def test_final_games_have_no_start_time():
    gs = sz.parse_games(sc("games_2026-12-02"))
    assert len(gs) == 11 and {g.status for g in gs} == {"final"} and all(g.start_time is None for g in gs)
    mem = next(g for g in gs if g.away.abbr == "MEM")
    assert (mem.home.abbr, mem.home.win_probability) == ("DET", 58.4)


def test_new_flag_calls_fail_per_team_or_raise_once():
    s = sz.Statz()
    s._session = FakeSession()  # answers anything but game logs with a Statz error
    out = asyncio.run(s.scoring_leaders(["ATL", "PHI"]))
    assert list(out) == ["ATL", "PHI"] and all(isinstance(v, str) for v in out.values())
    assert s._session.calls[0] == ("get_player_stat_leaders", {"stat": "points", "team": "ATL", "limit": 2, "min_games": 5})
    with pytest.raises(sz.StatzError):
        asyncio.run(s.points_allowed_ranks())  # board.py records it and the matchup flag shows "?"


def test_transport_errors_keep_the_tool_and_arguments():
    class Hangs:
        async def call_tool(self, tool, args):
            raise TimeoutError("read timed out")
    s = sz.Statz()
    s._session = Hangs()
    out = asyncio.run(s.injuries(["PHI"]))
    assert out["PHI"] == "StatzError: get_injuries({'team': 'PHI'}): TimeoutError: read timed out"
