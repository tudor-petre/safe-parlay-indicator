"""Combos the user placed himself: a pre-bet checker, the combo log, and combo settlement. SPEC.md "Combos".

Never suggests, ranks or picks combos: every function here works on legs the user chose.

Payout rule (Polymarket US Combos FAQ, docs/DATA_SOURCES.md): payout = cost x multiplier x the value of
every leg, where a hit = 1, a miss = 0 and a void leg (player didn't play) = its last fair market price
(LFMP). So one miss -> 0, and a void leg's LFMP must be known (confirmed by the user) before a combo
with a void leg and no miss can be settled; until then it "needs review".

Files: data/combos.csv (one row per combo) + data/combo_legs.csv (one row per leg, joined on combo_id).
"""

import math
import os
import uuid
from collections import Counter
from collections.abc import Iterable, Mapping
from datetime import date, datetime, time, timezone
from pathlib import Path

import pandas as pd

from spi import config, picks
from spi.analytics import p_adjusted, stat_values, streak, streak_label
from spi.models import Game, GameLog, Injury, StatzPlayer
from spi.picks import HIT, MISS, PENDING, VOID
from spi.sources.polymarket import ET

_DATA = Path(__file__).resolve().parents[2] / "data"
# SPI_COMBOS_DIR lets a test session use scratch files instead of the real ones.
COMBOS_DIR = Path(os.environ.get("SPI_COMBOS_DIR") or _DATA)

WON, LOST, REVIEW, LFMP_SETTLED = "won", "lost", "needs review", "settled (LFMP)"
DONE = (WON, LOST, LFMP_SETTLED)

COMBO_COLS = ["combo_id", "placed_at", "cost", "multiplier", "status", "payout", "pnl", "settled_at", "note"]
COMBO_NUM = ["cost", "multiplier", "payout", "pnl"]
LEG_INFO = [c for c in picks.LOGGED if c != "logged_at"]  # the leg as it was when logged
LEG_COLS = ["combo_id", "leg_no", "source", *LEG_INFO, "status", "actual", "minutes", "settled_at", "note",
            "settlement_px", "lfmp"]
LEG_NUM = [c for c in picks.NUMERIC if c in LEG_COLS] + ["leg_no", "settlement_px", "lfmp"]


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


def check(legs: list[Mapping], multiplier: float | None) -> dict:
    """The pre-bet checker for the legs the user ticked: P(all hit), fair multiplier, EV per $1."""
    p = p_all(legs)
    return {"p_all": p, "fair_multiplier": fair_multiplier(legs),
            "ev_per_dollar": p * multiplier - 1 if p is not None and multiplier else None,
            "same_game": same_game(legs), "missing_p": sum(_p(l.get("p_adj")) is None for l in legs)}


# --- settlement (pure) ---


def outcome(cost: float, multiplier: float, legs: list[Mapping]) -> dict:
    """Combo status, payout and P&L from its legs' statuses (and a void leg's confirmed `lfmp`)."""
    statuses = [l["status"] for l in legs]
    if MISS in statuses:
        return {"status": LOST, "payout": 0.0, "pnl": -cost}
    if not legs or PENDING in statuses:
        return {"status": PENDING, "payout": None, "pnl": None}
    voids = [l for l in legs if l["status"] == VOID]
    if not voids:
        return {"status": WON, "payout": cost * multiplier, "pnl": cost * multiplier - cost}
    lfmps = [_p(l.get("lfmp")) for l in voids]
    if any(x is None for x in lfmps):
        return {"status": REVIEW, "payout": None, "pnl": None}
    payout = cost * multiplier * math.prod(lfmps)
    return {"status": LFMP_SETTLED, "payout": payout, "pnl": payout - cost}


def rescore(combos: pd.DataFrame, legs: pd.DataFrame, now: datetime) -> pd.DataFrame:
    """Recompute every combo's status, payout and P&L from its legs (after settlement or an edit)."""
    combos = combos.copy()
    for i, c in combos.iterrows():
        mine = legs[legs.combo_id == c.combo_id].to_dict("records")
        out = outcome(float(c.cost), float(c.multiplier), mine)
        if out["status"] != c.status:
            out["settled_at"] = now.isoformat() if out["status"] in DONE else None
        for k, v in out.items():
            combos.loc[i, k] = v
    return combos


def summary(combos: pd.DataFrame) -> dict:
    """Record and money over settled combos (won, lost, settled at LFMP); review and pending counted apart."""
    done = combos[combos.status.isin(DONE)]
    cost, payout = float(done.cost.sum()), float(done.payout.sum())
    return {"won": int((combos.status == WON).sum()), "lost": int((combos.status == LOST).sum()),
            "lfmp": int((combos.status == LFMP_SETTLED).sum()), "review": int((combos.status == REVIEW).sum()),
            "pending": int((combos.status == PENDING).sum()), "cost": cost, "payout": payout,
            "pnl": payout - cost, "roi": (payout - cost) / cost if cost else None}


def all_legs(legs: pd.DataFrame, single: pd.DataFrame) -> pd.DataFrame:
    """Every leg ever logged for calibration: combo legs and old single picks, with a `source` column."""
    parts = [df.assign(source=src)[["source", "status", "p_raw", "p_adj"]]
             for df, src in ((legs, "combo"), (single, "single")) if len(df)]
    return pd.concat(parts, ignore_index=True) if parts else pd.DataFrame(columns=["source", "status", "p_raw", "p_adj"])


def leg_calibration(legs: pd.DataFrame, single: pd.DataFrame, col: str, source: str = "all") -> pd.DataFrame:
    """picks.calibration over combo legs + single picks; `source` = all / combo / single."""
    df = all_legs(legs, single)
    return picks.calibration(df if source == "all" else df[df.source == source], col)


def view(combos: pd.DataFrame, legs: pd.DataFrame) -> list[dict]:
    """Each combo (newest placed first) with its legs, fair multiplier, P(all hit) and same-game games."""
    out = []
    for _, c in combos.sort_values("placed_at", ascending=False).iterrows():
        mine = legs[legs.combo_id == c.combo_id].sort_values("leg_no").to_dict("records")
        out.append({**c.to_dict(), "legs": mine, "p_all": p_all(mine), "fair_multiplier": fair_multiplier(mine),
                    "same_game": same_game(mine)})
    return out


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
           "injury": inj.status if inj else ("Healthy" if injuries is not None else "unknown"),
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


# --- the CSV log ---


def combos_path() -> Path:
    return COMBOS_DIR / "combos.csv"


def legs_path() -> Path:
    return COMBOS_DIR / "combo_legs.csv"


def load() -> tuple[pd.DataFrame, pd.DataFrame]:
    return (picks.load_csv(combos_path(), COMBO_COLS, COMBO_NUM), picks.load_csv(legs_path(), LEG_COLS, LEG_NUM))


def save(combos: pd.DataFrame, legs: pd.DataFrame, now: datetime) -> None:
    """Rescore, then write legs first: a crash between the two writes leaves no combo without its legs."""
    combos = rescore(combos, legs, now)
    picks.save_csv(legs, legs_path(), LEG_COLS)
    picks.save_csv(combos, combos_path(), COMBO_COLS)


def leg_row(leg: Mapping, combo_id: str, leg_no: int, source: str) -> dict:
    """A combo leg frozen as it was at logging time. `leg` is a board row (after add_flags) or a manual leg."""
    row = {c: leg.get(c) for c in LEG_INFO}
    tip = leg["tip_off"]
    return {**row, "combo_id": combo_id, "leg_no": leg_no, "source": source, "game_date": game_date(leg),
            "tip_off": tip if isinstance(tip, str) else tip.isoformat(),
            "flags": leg.get("flag_text", leg.get("flags", "")) or "",
            "status": PENDING, "actual": None, "minutes": None, "settled_at": None, "note": "",
            "settlement_px": None, "lfmp": None}


def _validate(cost: float, multiplier: float) -> None:
    if not (cost > 0 and multiplier > 1):
        raise ValueError("cost must be > 0 and the multiplier > 1")


def add_combo(legs: list[tuple[Mapping, str]], cost: float, multiplier: float, placed_at: datetime,
              now: datetime | None = None, note: str = "") -> str:
    """Log a placed combo: `legs` = (leg, source) pairs, source 'board' or 'manual'. Returns its combo_id."""
    _validate(cost, multiplier)
    if len(legs) < 2:
        raise ValueError("a combo has at least 2 legs")
    now = now or datetime.now(timezone.utc)
    combos, all_l = load()
    cid = uuid.uuid4().hex[:10]
    new_legs = pd.DataFrame([leg_row(l, cid, i + 1, src) for i, (l, src) in enumerate(legs)])
    combo = {"combo_id": cid, "placed_at": placed_at.isoformat(), "cost": cost, "multiplier": multiplier,
             "status": PENDING, "payout": None, "pnl": None, "settled_at": None, "note": note}
    save(pd.concat([combos, pd.DataFrame([combo])], ignore_index=True),
         pd.concat([all_l, new_legs], ignore_index=True), now)
    return cid


def _find(combos: pd.DataFrame, combo_id: str) -> int:
    hit = combos.index[combos.combo_id == combo_id]
    if not len(hit):
        raise KeyError(f"no combo {combo_id}")
    return hit[0]


def edit_combo(combo_id: str, *, cost: float | None = None, multiplier: float | None = None,
               note: str | None = None, now: datetime | None = None) -> None:
    combos, legs = load()
    i = _find(combos, combo_id)
    new_cost = float(combos.loc[i, "cost"]) if cost is None else cost
    new_mult = float(combos.loc[i, "multiplier"]) if multiplier is None else multiplier
    _validate(new_cost, new_mult)
    combos.loc[i, ["cost", "multiplier"]] = [new_cost, new_mult]
    if note is not None:
        combos.loc[i, "note"] = note
    save(combos, legs, now or datetime.now(timezone.utc))


def delete_combo(combo_id: str, now: datetime | None = None) -> None:
    combos, legs = load()
    _find(combos, combo_id)
    save(combos[combos.combo_id != combo_id], legs[legs.combo_id != combo_id], now or datetime.now(timezone.utc))


def remove_leg(combo_id: str, leg_no: int, now: datetime | None = None) -> None:
    combos, legs = load()
    _find(combos, combo_id)
    mine = legs[(legs.combo_id == combo_id)]
    if leg_no not in set(mine.leg_no):
        raise KeyError(f"combo {combo_id} has no leg {leg_no}")
    if len(mine) <= 2:
        raise ValueError("a combo keeps at least 2 legs; delete the combo instead")
    save(combos, legs[~((legs.combo_id == combo_id) & (legs.leg_no == leg_no))], now or datetime.now(timezone.utc))


def add_leg(combo_id: str, leg: Mapping, source: str, now: datetime | None = None) -> None:
    combos, legs = load()
    _find(combos, combo_id)
    mine = legs[legs.combo_id == combo_id]
    n = int(mine.leg_no.max()) + 1 if len(mine) else 1
    save(combos, pd.concat([legs, pd.DataFrame([leg_row(leg, combo_id, n, source)])], ignore_index=True),
         now or datetime.now(timezone.utc))


def set_lfmp(combo_id: str, leg_no: int, lfmp: float | None, now: datetime | None = None) -> None:
    """The user confirms (or clears) a void leg's last fair market price, 0..1."""
    if lfmp is not None and not 0 <= lfmp <= 1:
        raise ValueError("LFMP is a price between 0 and 1")
    combos, legs = load()
    _find(combos, combo_id)
    j = legs.index[(legs.combo_id == combo_id) & (legs.leg_no == leg_no)]
    if not len(j):
        raise KeyError(f"combo {combo_id} has no leg {leg_no}")
    if legs.loc[j[0], "status"] != VOID:
        raise ValueError("only a void leg (player didn't play) settles at an LFMP")
    legs.loc[j[0], "lfmp"] = lfmp
    save(combos, legs, now or datetime.now(timezone.utc))


# --- settlement (I/O) ---


def settle_pending(now: datetime | None = None) -> tuple[int, dict[str, str]]:
    """Settle due combo legs from Statz, look up a void leg's settlementPx as a suggestion, rescore combos."""
    from spi.sources.polymarket import fetch_settlement_px  # I/O only here

    now = now or datetime.now(timezone.utc)
    combos, legs = load()
    if legs.empty:
        return 0, {}
    new, settled, errors = picks.settle_legs(legs, now)
    for i, leg in new[(new.status == VOID) & new.settlement_px.isna()].iterrows():
        if leg.market_slug:
            try:
                new.loc[i, "settlement_px"] = fetch_settlement_px(leg.market_slug)
            except Exception as e:  # stays blank; the user types the LFMP
                errors[f"settlement price {leg.market_slug}"] = f"{type(e).__name__}: {e}"
    if not new.equals(legs) or not rescore(combos, new, now).equals(combos):
        save(combos, new, now)
    return settled, errors
