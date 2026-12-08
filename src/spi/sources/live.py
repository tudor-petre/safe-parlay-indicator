"""Live in-game data for the combo tracker: display only (progress bars, game score), never settlement.

No provider is wired in yet; NullLiveSource returns nothing and the tracker falls back to Polymarket's
game period and market results. Checked 2026-12-07 (docs/DATA_SOURCES.md "Live data"):
- Statz has no in-game data (games stay "scheduled" with no score for hours after tip-off).
- NBA.com's live feeds (cdn.nba.com, used by nba_api) answer 403 to this app, and NBA.com's terms forbid
  use in connection with gambling. Not used.
- balldontlie's GOAT tier ($39.99/month, API key) has live box scores and allows personal and lawful
  betting use: the drop-in candidate. A provider implements the two methods below; nothing else changes.
"""

from datetime import date
from typing import Protocol

from spi.models import LiveGame, LiveStat


class LiveSource(Protocol):
    def get_live_games(self, day: date) -> list[LiveGame]:
        """Games on `day` (New York) with status and score. Raises on failure (the tracker marks it stale)."""
        ...

    def get_box_score(self, game_id: str) -> dict[str, LiveStat]:
        """Player stats keyed by matching.normalize(player name). Raises on failure."""
        ...


class NullLiveSource:
    """No live provider: no games, no stats."""

    def get_live_games(self, day: date) -> list[LiveGame]:
        return []

    def get_box_score(self, game_id: str) -> dict[str, LiveStat]:
        return {}
