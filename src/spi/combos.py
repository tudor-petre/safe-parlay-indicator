"""The pre-bet combo checker and manual legs. SPEC.md "Combos".

Never suggests, ranks or picks combos: every function here works on legs the user chose. Combos are no
longer logged or settled here (the old data/*.csv logs are left as they were); the live tracker
(spi.tracker) follows a ticked combo through its games, with results from Polymarket only.
"""

import math
from collections import Counter
from collections.abc import Iterable, Mapping
from datetime import date, datetime, time, timezone

from spi import config
from spi.analytics import p_adjusted, stat_values, streak, streak_label
from spi.models import Game, GameLog, Injury, StatzPlayer
from spi.sources.polymarket import ET


# --- checker and fair multiplier (pure) ---


def game_date(leg: Mapping) -> str:
    """The slate date (New York) of a leg: its game_date, else its tip-off in New York time (board legs)."""
    if leg.get("game_date"):
        return str(leg["game_date"])
    tip = leg["tip_off"]
    tip = datetime.fromisoformat(tip) if isinstance(tip, str) else tip
    return tip.astimezone(ET).date().isoformat()


def game_key(leg: Mapping) -> str:
    """Same game = same date and same two teams (Statz abbreviations), for board and manual legs alike."""
    return f"{game_date(leg)}:{'-'.join(sorted((leg['team'], leg['opponent'])))}"


def same_game(legs: Iterable[Mapping]) -> list[str]:
    """Game keys holding two or more of the legs (their results are correlated)."""
    return sorted(k for k, n in Counter(game_key(l) for l in legs).items() if n > 1)


def _p(x) -> float | None:
    return None if x is None or (isinstance(x, float) and math.isnan(x)) else float(x)


def p_all(legs: Iterable[Mapping]) -> float | None:
    """P(every leg hits) = product of p_adj, treating legs as independent. None if any leg has no p_adj."""
    ps = [_p(l.get("p_adj")) for l in legs]
    return None if not ps or any(p is None for p in ps) else math.prod(ps)


def fair_multiplier(legs: Iterable[Mapping]) -> float | None:
    """1 / P(all hit): the payout multiplier at which the combo is break-even. None if P is unknown or 0."""
    p = p_all(legs)
    return 1 / p if p else None


def implied_price(legs: list[Mapping], col: str) -> dict:
    """Implied combo price per $1 payout on one venue = product of each leg's all-in price for one contract
    (`col`: poly_unit / kalshi_unit, ask + fee with the venue's rounding), and its multiplier 1 / price. Only when
    every leg has a price there; else None and how many legs are missing. Not a quote: real combo prices
    (Polymarket multiplier, Kalshi RFQ) differ."""
    xs = [_p(l.get(col)) for l in legs]
    missing = sum(x is None for x in xs)
    price = math.prod(xs) if xs and not missing else None
    return {"price": price, "multiplier": 1 / price if price else None, "missing": missing}


def kalshi_combo(legs: list[Mapping]) -> str:
    """Can these legs be one Kalshi combo? "not offered" if a leg isn't on Kalshi or its game isn't in Kalshi's
    combo list, "supported" if every leg's game is, else "?" (Kalshi unknown, or a manual leg)."""
    if any(l.get("kalshi_status") == "no market" or l.get("kalshi_combo_ok") is False for l in legs):
        return "not offered"
    return "supported" if legs and all(l.get("kalshi_combo_ok") is True for l in legs) else "?"


def check(legs: list[Mapping], multiplier: float | None) -> dict:
    """The pre-bet checker for the legs the user ticked: P(all hit), fair multiplier, EV per $1, and (display
    only) the implied combo price on each venue and whether Kalshi offers the combo."""
    p = p_all(legs)
    return {"p_all": p, "fair_multiplier": fair_multiplier(legs),
            "ev_per_dollar": p * multiplier - 1 if p is not None and multiplier else None,
            "same_game": same_game(legs), "missing_p": sum(_p(l.get("p_adj")) is None for l in legs),
            "venues": {"polymarket": implied_price(legs, "poly_unit"), "kalshi": implied_price(legs, "kalshi_unit")},
            "kalshi_combo": kalshi_combo(legs)}


# --- manual legs (placed, not on the board) ---


class ManualLegError(ValueError):
    """The manual leg can't be resolved (unknown or ambiguous player, no game that day). Message is for the user."""


def game_started(game: Game, now: datetime) -> bool:
    return game.status != "scheduled" or (game.start_time is not None and game.start_time <= now)


def manual_leg(player: StatzPlayer, game: Game, log: GameLog | None, injuries: list[Injury] | None,
               stat: str, line: int, now: datetime, *, k: float = config.PRIOR_WEIGHT,
               m: float = config.PRIOR_MEAN) -> dict:
    """A leg the user placed that isn't on the board. Pure. p_raw/p_adj come from his game log only if the
    game hasn't started (no price, so no edge); after tip-off p is left blank."""
    team = player.team
    opponent = game.home.abbr if game.away.abbr == team else game.away.abbr
    tip = game.start_time or datetime.combine(game.date, time(0), tzinfo=ET)
    inj = next((i for i in injuries or [] if i.slug == player.slug), None)
    leg = {"game_id": f"statz-{game.game_id}", "game_date": game.date.isoformat(), "tip_off": tip.isoformat(),
           "player": player.name, "statz_slug": player.slug, "team": team, "statz_team": team, "opponent": opponent,
           "stat": stat, "line": line, "ask": None, "fee": None, "cost": None, "p_raw": None, "p_adj": None,
           "edge_raw": None, "edge_adj": None, "comfort": None, "streak": None, "hits": None, "games": None,
           "injury": inj.status if inj else ("Healthy" if injuries is not None else "Unknown"),
           "dnp_rule": "", "market_slug": "", "market_url": "", "flag_text": "manual"}
    if game_started(game, now) or log is None:
        leg["flag_text"] = "manual, game started: no p" if game_started(game, now) else "manual, game log failed: no p"
        return leg
    xs = stat_values(log, stat)
    s, n, h = streak(xs, line), len(xs), sum(x >= line for x in xs)
    return {**leg, "p_raw": 1.0 if s > 0 else None, "p_adj": p_adjusted(h, n, k, m), "streak": s,
            "streak_label": streak_label(s, n, config.STREAK_CAP), "hits": h, "games": n}


def find_game(games: list[Game], team: str) -> Game | None:
    return next((g for g in games if team in (g.away.abbr, g.home.abbr)), None)


def pick_player(found: list[StatzPlayer], name: str, slug: str | None) -> StatzPlayer:
    if slug:
        hit = [p for p in found if p.slug == slug]
        if hit:
            return hit[0]
        raise ManualLegError(f"no Statz player {slug!r} for {name!r}")
    if len(found) == 1:
        return found[0]
    if not found:
        raise ManualLegError(f"Statz has no player named {name!r}")
    raise ManualLegError(f"{name!r} matches {len(found)} players: "
                         + ", ".join(f"{p.name} ({p.team}, {p.slug})" for p in found) + "; pick one")


def resolve_manual_leg(name: str, stat: str, line: int, day: date, slug: str | None = None,
                       now: datetime | None = None) -> dict:
    """Look the player and his game up in Statz and build the manual leg. Raises ManualLegError for the user."""
    import asyncio
    from spi.sources.statz import Statz

    if stat not in config.STATS:
        raise ManualLegError(f"stat must be one of {', '.join(config.STATS)}")
    if line < 1:
        raise ManualLegError("line is the number needed (N or more), at least 1")
    now = now or datetime.now(timezone.utc)

    async def go():
        async with Statz() as s:
            found = (await s.search([name]))[name]
            if isinstance(found, str):
                raise ManualLegError(f"Statz search failed: {found}")
            player = pick_player(found, name, slug)
            games = await s.games(day)
            game = find_game(games, player.team)
            if game is None:
                raise ManualLegError(f"{player.name} ({player.team}) has no game on {day.isoformat()}")
            logs = await s.game_logs([player.slug])
            inj = await s.injuries([player.team])
            log, injuries = logs[player.slug], inj[player.team]
            return manual_leg(player, game, None if isinstance(log, str) else log,
                              None if isinstance(injuries, str) else injuries, stat, line, now)

    try:
        return asyncio.run(go())
    except ManualLegError:
        raise
    except BaseException as e:
        if isinstance(e, (KeyboardInterrupt, SystemExit)):
            raise
        while isinstance(e, BaseExceptionGroup) and len(e.exceptions) == 1:
            e = e.exceptions[0]
        if isinstance(e, ManualLegError):
            raise e
        raise ManualLegError(f"Statz failed: {type(e).__name__}: {e}") from e


# --- browser prompt: hand the ticked legs to a browser agent to fill the venue's combo slip (never to place it) ---

POLY_STAT_WORD = {"PTS": "points", "REB": "total rebounds", "AST": "assists", "3PM": "three-point field goals made"}
KALSHI_STAT_WORD = {"PTS": "points", "REB": "rebounds", "AST": "assists", "3PM": "threes"}
PRICE_TOLERANCE = 0.02  # report a leg whose live YES price moved more than this from the board's


class PromptError(ValueError):
    """The prompt can't be built for this venue (a leg isn't listed there). Message is for the user."""


def _when(leg: Mapping) -> str:
    tip = leg["tip_off"]
    tip = datetime.fromisoformat(tip) if isinstance(tip, str) else tip
    t = tip.astimezone(ET)
    return f"{t:%a %b} {t.day}, {t:%I:%M %p}".replace(" 0", " ") + " ET"


def _leg_block(i: int, leg: Mapping, venue: str) -> str:
    from spi.tracker import matchup  # (away, home) from the event slug
    away, home = matchup(str(leg.get("game_id", "")), [leg])
    n, stat = int(leg["line"]), leg["stat"]
    game = f"   Game: {away} @ {home}, {_when(leg)} ({leg['player']} plays for {leg['team']})"
    if venue == "kalshi":
        return "\n".join([
            f"{i}. {leg['player']}: {n}+ {KALSHI_STAT_WORD[stat]} (Kalshi line: over {n - 0.5}), side YES", game,
            f"   Market ticker: {leg['kalshi_ticker']}",
            f"   Page: {leg['kalshi_url']} (the game's {KALSHI_STAT_WORD[stat]} page; find the ticker's row)",
            f"   Board price (best YES ask): ${float(leg['kalshi_ask']):.2f}"])
    return "\n".join([
        f"{i}. {leg['player']} {n}+ {POLY_STAT_WORD[stat]} (rules: records {n} or more {POLY_STAT_WORD[stat]}), side YES", game,
        f"   Market id: {leg['market_slug']}",
        f"   Page: {leg['market_url']} (the game's page; open the player props and find this exact market)",
        f"   Board price (best YES ask): ${float(leg['ask']):.2f}"])


def browser_prompt(legs: list[Mapping], venue: str) -> str:
    """A prompt for a browser agent (e.g. Claude in Chrome) to put exactly these legs, YES side, on the venue's
    combo slip and stop before any stake or confirmation. Only legs the user ticked; never chooses legs."""
    if venue not in ("polymarket", "kalshi"):
        raise PromptError("venue must be polymarket or kalshi")
    if len(legs) < 2:
        raise PromptError("tick at least 2 legs")
    listed = (lambda l: l.get("kalshi_status") == "matched" and l.get("kalshi_ticker") and l.get("kalshi_url")) \
        if venue == "kalshi" else (lambda l: l.get("market_slug") and l.get("market_url") and _p(l.get("ask")) is not None)
    missing = [f"{l['player']} {l['stat']} {int(l['line'])}+" for l in legs if not listed(l)]
    if missing:
        where = "Kalshi (no exact match)" if venue == "kalshi" else "Polymarket US (manual leg, no market)"
        raise PromptError(f"not on {where}: {', '.join(missing)}")
    name = "Kalshi" if venue == "kalshi" else "Polymarket US"
    return "\n".join([
        f"Help me set up a combo (parlay) on {name} in my browser. Do NOT place, submit or confirm any order.",
        "",
        "For each leg below, in order:",
        "1. Open the page given for the leg.",
        "2. Find the exact market: the player, stat and line must match exactly as written, on the YES side.",
        "   If the player, stat or line is different, or the market is missing or closed, skip that leg and",
        "   tell me why. Never substitute a different line, player or stat.",
        "3. Add that market's YES side to the combo/parlay slip.",
        f"4. Read the current YES price. If it differs from the board price below by more than {round(PRICE_TOLERANCE * 100)}¢,",
        "   report it with both prices.",
        "",
        "Then STOP. Do not enter a stake or amount, do not confirm, and do not submit the order. Leave the slip for",
        "me to review. Report: legs added, legs skipped (and why), and any price that moved more than",
        f"{round(PRICE_TOLERANCE * 100)}¢.",
        "",
        f"Legs ({len(legs)}):",
        "\n\n".join(_leg_block(i + 1, l, venue) for i, l in enumerate(legs)),
    ])
