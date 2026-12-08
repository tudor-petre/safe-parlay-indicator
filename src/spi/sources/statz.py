"""Statz NBA MCP server -> GameLog, TeamGrid, Injury, Game, Projection. See docs/DATA_SOURCES.md.

Every Statz call lives in this file, so swapping to nba_api only touches it.
Usage, one MCP session per refresh:

    async with Statz() as s:
        logs = await s.game_logs(slugs)   # {slug: GameLog | error string}
"""

import asyncio
from contextlib import AsyncExitStack
from collections.abc import Awaitable, Callable, Iterable
from datetime import date
from typing import Any, TypeVar

from mcp import ClientSession
from mcp.client.streamable_http import streamable_http_client

from spi.config import GAME_LOG_LIMIT, LEADERS_MIN_GAMES, STATZ_CONCURRENCY, STATZ_URL, TEAMMATE_TOP_N
from spi.models import Game, GameLog, GameRow, Injury, Projection, StatzPlayer, TeamGrid, TeamLine

T = TypeVar("T")
PROJECTION_KEYS = {"pts": "PTS", "reb": "REB", "ast": "AST", "fg3m": "3PM"}


class StatzError(Exception):
    pass


def _slug(url: str) -> str:
    """https://statz.ai/nba/players/marcus-hale/game-log?utm=... -> marcus-hale"""
    return url.split("?")[0].split("/players/")[1].split("/")[0]


def _badge_team(url: str) -> str:
    """https://statz.ai/nba/images/team-logos/PHI.png -> PHI"""
    return url.rsplit("/", 1)[1].split(".")[0]


def _rows(sc: dict) -> list[dict]:
    return [r for p in sc.get("panels", []) for r in p.get("rows", [])]


# --- parsers: structured_content -> models (pure, tested with fixtures) ---


def parse_game_log(sc: dict) -> GameLog:
    return GameLog(
        slug=_slug(sc["link"]["url"]),
        name=sc["title"].split(" - Game log")[0],
        team=_badge_team(sc["badge"]),
        games=[
            GameRow(date=r["date"], opponent=r["opponent"], home=r["home"], minutes=r["min"],
                    pts=r["pts"], reb=r["reb"], ast=r["ast"], fg3m=r["fg3m"])
            for r in _rows(sc)
        ],
    )


def parse_team_grid(sc: dict, team: str) -> TeamGrid:
    panel = sc["panels"][0]
    roster, minutes = [], {}
    for r in panel["rows"]:
        slug = _slug(r["url"])
        roster.append(StatzPlayer(name=r["name"], slug=slug, team=team))
        minutes[slug] = [c["v"] if c else None for c in r["cells"]]
    return TeamGrid(team=team, dates=[c["date"] for c in panel["columns"]], roster=roster, minutes=minutes)


def parse_injuries(sc: dict) -> list[Injury]:
    return [
        Injury(name=r["name"], slug=r["slug"], team=r["team"], status=r["status"],
               return_date=r.get("return_date") or None, note=r.get("note") or "")
        for r in _rows(sc)
    ]


def parse_games(sc: dict) -> list[Game]:
    def side(s: dict) -> TeamLine:
        return TeamLine(abbr=s["abbr"], projected_points=s.get("statz_projected_points"),
                        win_probability=s.get("statz_win_probability"))

    return [
        Game(game_id=r["game_id"], date=r["date"], start_time=r["start_time"], status=r["status"],
             away=side(r["away"]), home=side(r["home"]))
        for r in _rows(sc)
    ]


def parse_projections(sc: dict) -> list[Projection]:
    return [
        Projection(name=r["name"], slug=r["slug"], team=r["team"], opponent=r["opponent"],
                   values={ours: r["statz_projected"][k] for k, ours in PROJECTION_KEYS.items()
                           if r["statz_projected"].get(k) is not None})
        for r in _rows(sc)
    ]


def parse_team_ranks(sc: dict) -> dict[str, int]:
    """get_team_stat_leaders -> {team abbr: league rank} (ties share a rank)."""
    return {r["abbr"]: r["rank"] for r in _rows(sc)}


def parse_leaders(sc: dict) -> list[str]:
    """get_player_stat_leaders -> player slugs, best first."""
    return [r["slug"] for r in _rows(sc)]


def parse_search(sc: dict) -> list[StatzPlayer]:
    return [StatzPlayer(name=p["name"], slug=p["slug"], team=p["team"]) for p in sc.get("players", [])]


# --- session ---


class Statz:
    """One MCP session. Batch methods return {key: result | error string}; they never raise per item."""

    def __init__(self, url: str = STATZ_URL, concurrency: int = STATZ_CONCURRENCY):
        self.url = url
        self._sem = asyncio.Semaphore(concurrency)
        self._session: Any = None  # mcp.ClientSession, or a fake in tests

    async def __aenter__(self) -> "Statz":
        self._stack = AsyncExitStack()  # closes session and stream together, in this task, even on errors
        read, write = await self._stack.enter_async_context(streamable_http_client(self.url))
        self._session = await self._stack.enter_async_context(ClientSession(read, write))
        await self._session.initialize()
        return self

    async def __aexit__(self, *exc) -> None:
        await self._stack.__aexit__(*exc)

    async def _call(self, tool: str, args: dict) -> dict:
        async with self._sem:
            try:
                res = await self._session.call_tool(tool, args)
            except Exception as e:  # timeout / HTTP / transport: keep which call it was
                raise StatzError(f"{tool}({args}): {type(e).__name__}: {e}") from e
        if res.is_error or res.structured_content is None:
            text = " ".join(getattr(c, "text", "") for c in res.content)
            raise StatzError(f"{tool}({args}): {text or 'no structured result'}")
        return res.structured_content

    async def _batch(self, keys: Iterable[str], fetch: Callable[[str], Awaitable[T]]) -> dict[str, T | str]:
        keys = list(dict.fromkeys(keys))  # dedupe, keep order

        async def one(k: str) -> T | str:
            try:
                return await fetch(k)
            except Exception as e:  # per-item errors are data, not crashes
                return f"{type(e).__name__}: {e}"

        return dict(zip(keys, await asyncio.gather(*(one(k) for k in keys))))

    async def game_logs(self, slugs: Iterable[str], limit: int = GAME_LOG_LIMIT) -> dict[str, GameLog | str]:
        async def fetch(slug: str) -> GameLog:
            return parse_game_log(await self._call("get_player_game_log", {"player": slug, "limit": limit}))
        return await self._batch(slugs, fetch)

    async def team_grids(self, teams: Iterable[str]) -> dict[str, TeamGrid | str]:
        """Roster + minutes over each team's last 15 games (used for matching and DNP counts)."""
        async def fetch(team: str) -> TeamGrid:
            sc = await self._call("get_team_game_by_game", {"team": team, "stat": "minutes", "last": 15})
            return parse_team_grid(sc, team)
        return await self._batch(teams, fetch)

    async def injuries(self, teams: Iterable[str]) -> dict[str, list[Injury] | str]:
        """Per team: the league-wide call only returns the 40 most serious entries."""
        async def fetch(team: str) -> list[Injury]:
            return parse_injuries(await self._call("get_injuries", {"team": team}))
        return await self._batch(teams, fetch)

    async def projections(self, day: date, teams: Iterable[str]) -> dict[str, list[Projection] | str]:
        """Per team, since one call returns at most 25 players."""
        async def fetch(team: str) -> list[Projection]:
            sc = await self._call("get_player_projections", {"date": day.isoformat(), "team": team, "limit": 25})
            return parse_projections(sc)
        return await self._batch(teams, fetch)

    async def points_allowed_ranks(self) -> dict[str, int]:
        """League rank of every team in fewest points allowed per game. Raises; the caller records it."""
        return parse_team_ranks(await self._call("get_team_stat_leaders", {"stat": "points_allowed", "limit": 30}))

    async def scoring_leaders(self, teams: Iterable[str], top: int = TEAMMATE_TOP_N) -> dict[str, list[str] | str]:
        """Per team: its top `top` scorers (points per game), our stand-in for usage."""
        async def fetch(team: str) -> list[str]:
            return parse_leaders(await self._call("get_player_stat_leaders", {
                "stat": "points", "team": team, "limit": top, "min_games": LEADERS_MIN_GAMES}))
        return await self._batch(teams, fetch)

    async def search(self, names: Iterable[str]) -> dict[str, list[StatzPlayer] | str]:
        async def fetch(name: str) -> list[StatzPlayer]:
            return parse_search(await self._call("search", {"query": name}))
        return await self._batch(names, fetch)

    async def schedules(self, days: Iterable[date]) -> dict[str, list[Game] | str]:
        """get_games for several dates, keyed by ISO date; per-date errors returned."""
        return await self._batch((d.isoformat() for d in days), lambda d: self.games(date.fromisoformat(d)))

    async def games(self, day: date) -> list[Game]:
        """Schedule, projected scores and win probabilities. Raises: the page needs it whole."""
        return parse_games(await self._call("get_games", {"date": day.isoformat()}))
