from datetime import date, datetime
from typing import Literal

from pydantic import BaseModel

Stat = Literal["PTS", "REB", "AST", "3PM"]


class Prop(BaseModel):
    """One YES leg: player records at least `line` of `stat` in the game."""

    player_name: str
    team: str  # NBA-standard abbreviation, e.g. "PHI", "SAS"
    opponent: str
    game_id: str  # Polymarket event slug, e.g. "nba-phi-atl-2026-12-04"
    tip_off: datetime  # UTC
    stat: Stat
    line: int  # value needed: the player must record >= line
    yes_best_ask: float
    yes_best_bid: float | None
    spread: float | None
    market_slug: str
    market_url: str
    rules_text: str
    dnp_rule: str  # "LFMP", or "UNKNOWN" when the rules text doesn't match the known wording


class Skipped(BaseModel):
    """A market (or whole game) that couldn't become a Prop, and why."""

    slug: str
    reason: str
    game_id: str | None = None  # event slug, to group a game's skipped markets in the UI


# --- Statz NBA (all team abbreviations NBA-standard, e.g. "SAS") ---


class StatzPlayer(BaseModel):
    name: str
    slug: str
    team: str


class GameRow(BaseModel):
    """One game the player appeared in (Statz logs leave DNP games out entirely)."""

    date: date
    opponent: str
    home: bool
    minutes: int
    pts: int
    reb: int
    ast: int
    fg3m: int

    @property
    def dnp(self) -> bool:  # defensive: a 0-minute row, should Statz ever send one
        return self.minutes == 0


class GameLog(BaseModel):
    slug: str
    name: str
    team: str  # current team, from the log's team badge
    games: list[GameRow]  # newest first, current season only, max 30


class TeamGrid(BaseModel):
    """A team's last <=15 games and each listed player's minutes (None = did not play)."""

    team: str
    dates: list[date]  # newest first
    roster: list[StatzPlayer]  # players with >= 5 of these games; Statz hides the rest
    minutes: dict[str, list[int | None]]  # slug -> minutes aligned with dates

    def dnp_count(self, slug: str) -> int | None:
        return self.minutes[slug].count(None) if slug in self.minutes else None


class Injury(BaseModel):
    name: str
    slug: str
    team: str
    status: str  # "Out", "Questionable", "Day-To-Day", ... (not listed = healthy)
    return_date: date | None
    note: str


class TeamLine(BaseModel):
    abbr: str
    projected_points: float | None
    win_probability: float | None  # percent, 0-100


class Game(BaseModel):
    game_id: int
    date: date
    start_time: datetime | None  # None once the game is final
    status: str  # "scheduled", "final", ...
    away: TeamLine
    home: TeamLine


class Projection(BaseModel):
    name: str
    slug: str
    team: str
    opponent: str
    values: dict[str, float]  # keyed by our stat names: PTS, REB, AST, 3PM


# --- matching ---


class Match(BaseModel):
    prop: Prop
    player: StatzPlayer  # team = Statz team (current team once confirmed from the game log)
    method: str  # how the name matched: "exact", "first-name prefix", "alias", "other team", "search"
    team_mismatch: bool


class Unmatched(BaseModel):
    prop: Prop
    reason: str


# --- live tracker (display only; leg status comes from MarketState alone) ---


class MarketState(BaseModel):
    """A Polymarket market's result: open until resolved; void = settled at a price other than 0 or 1 (LFMP)."""
    status: Literal["open", "hit", "miss", "void"]
    price: float | None = None  # the settlement price when void


class LiveGame(BaseModel):
    """One game from a live provider (none yet: see sources/live.py)."""
    game_id: str  # the provider's id
    away: str  # NBA-standard abbreviations
    home: str
    status: str  # provider's text, e.g. "Q3 5:12", "Final"
    final: bool
    away_score: int | None = None
    home_score: int | None = None


class LiveStat(BaseModel):
    """A player's in-game counting stats from a live provider. Display only, never settlement."""
    pts: int
    reb: int
    ast: int
    fg3m: int
    minutes: float | None = None


# --- Kalshi (price comparison, display only) ---


class KalshiProp(BaseModel):
    """One Kalshi YES market: player records at least `line` of `stat`. Never feeds p or edge."""
    ticker: str  # e.g. KXNBAPTS-26DEC08BOSATL-ATLJDOE7-20
    event_ticker: str  # e.g. KXNBAPTS-26DEC08BOSATL (also the key for combo support)
    player_name: str
    team: str  # NBA-standard abbreviation
    opponent: str
    game_date: date  # from the event ticker
    stat: Stat
    line: int
    yes_ask: float
    yes_bid: float | None
    ask_size: float | None
    fee_multiplier: float
    dnp_rule: str  # "fair price" (inactive / never takes the court) or "UNKNOWN"
