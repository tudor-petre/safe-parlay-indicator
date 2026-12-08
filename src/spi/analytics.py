"""Per-prop metrics from SPEC.md "Per-prop metrics". Pure functions: plain data in, plain data out."""

from statistics import mean, pstdev

from spi.models import GameLog

STAT_FIELD = {"PTS": "pts", "REB": "reb", "AST": "ast", "3PM": "fg3m"}


def stat_values(log: GameLog, stat: str) -> list[int]:
    """The stat in each game played, newest first. 0-minute rows (DNPs) are dropped."""
    return [getattr(g, STAT_FIELD[stat]) for g in log.games if g.minutes > 0]


def streak(xs: list[int], t: int) -> int:
    """Consecutive most-recent games with x >= t."""
    s = 0
    for x in xs:
        if x < t:
            break
        s += 1
    return s


def streak_label(s: int, n: int, cap: int) -> str:
    """'30+' when every one of the `cap` games Statz returns hit: the streak may be longer."""
    return f"{s}+" if s == n == cap else str(s)


def p_adjusted(h: int, n: int, k: float, m: float) -> float | None:
    """Beta-binomial posterior mean (h + k*m') / (n + k), prior mean m' = min(m, h/n).

    Capping the prior at the player's own hit rate means it can only shrink p_adj, never inflate it.
    None when there are no games.
    """
    if n == 0:
        return None
    m = min(m, h / n)
    return (h + k * m) / (n + k)


def taker_fee(ask: float, theta: float) -> float:
    """Polymarket US taker fee per contract, theta * p * (1 - p), unrounded (rounding is per order)."""
    return theta * ask * (1 - ask)


def kalshi_fee(ask: float, multiplier: float = 1.0) -> float:
    """Kalshi taker fee per contract, 0.07 * multiplier * p * (1 - p), unrounded (Kalshi rounds fee + cost up to
    $0.0001 per order: fee schedule, July 2026, 7.7.26 update). Display only: Kalshi never feeds edge."""
    return 0.07 * multiplier * ask * (1 - ask)


SAME_GAP = 0.001  # $ per contract: a smaller gap between the venues' all-in prices counts as the same price


def cheaper(poly_cost: float | None, kalshi_cost: float | None, tol: float = SAME_GAP) -> str | None:
    """Which venue's all-in price per contract is lower: "kalshi", "polymarket", or "same" when the gap is under
    `tol`. None when either price is missing."""
    if poly_cost is None or kalshi_cost is None or poly_cost != poly_cost or kalshi_cost != kalshi_cost:
        return None
    if abs(poly_cost - kalshi_cost) < tol:
        return "same"
    return "kalshi" if kalshi_cost < poly_cost else "polymarket"


def unit_prices(poly_ask: float, theta: float, kalshi_ask: float, multiplier: float = 1.0) -> dict:
    """Unrounded all-in price of one contract on each venue: Polymarket ask + theta*p*(1-p) (the cost edge uses),
    Kalshi ask + 0.07*M*p*(1-p). Venues round fees per order; this compares the underlying rates."""
    poly, kalshi = poly_ask + taker_fee(poly_ask, theta), kalshi_ask + kalshi_fee(kalshi_ask, multiplier)
    return {"polymarket": poly, "kalshi": kalshi, "cheaper": cheaper(poly, kalshi)}


def comfort_score(avg_margin: float, std: float) -> float:
    """0-100: how far the streak's games cleared the line on average, in window standard deviations.

    100 * min(avg_margin / std, 2) / 2: averaging exactly the line -> 0, clearing it by 2 std or
    more on average -> 100. With std == 0 (every game identical) it's 100 if avg_margin > 0, else 0.
    A display aid only; it does not feed edge.
    """
    if std == 0:
        return 100.0 if avg_margin > 0 else 0.0
    return 100 * min(max(avg_margin / std, 0), 2) / 2


def prop_metrics(xs: list[int], t: int, ask: float, stat: str, *, k: float, m: float, theta: float,
                 near_miss: dict[str, int], cap: int, safer: int) -> dict:
    """All metrics for one prop. xs = the stat in games played, newest first; t = value needed."""
    n = len(xs)
    s = streak(xs, t)
    h = sum(x >= t for x in xs)
    fee = taker_fee(ask, theta)
    cost = ask + fee
    p_raw = 1.0 if s > 0 else None  # hit rate over the active streak; undefined without one
    p_adj = p_adjusted(h, n, k, m)
    in_streak = xs[:s]
    return {
        "streak": s,
        "streak_label": streak_label(s, n, cap),
        "safer": s >= safer,
        "hits": h,
        "games": n,
        "hit_rate": h / n if n else None,
        "fee": fee,
        "cost": cost,
        "p_raw": p_raw,
        "p_adj": p_adj,
        "edge_raw": p_raw - cost if p_raw is not None else None,
        "edge_adj": p_adj - cost if p_adj is not None else None,
        "min_margin": min(in_streak) - t if s else None,
        "avg_margin": mean(x - t for x in in_streak) if s else None,
        "std": pstdev(xs) if n else None,
        "near_misses": sum(x - t <= near_miss[stat] for x in in_streak),
        "comfort": comfort_score(mean(x - t for x in in_streak), pstdev(xs)) if s else None,
    }
