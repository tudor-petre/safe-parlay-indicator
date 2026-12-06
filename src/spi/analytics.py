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


def fill_for_stake(asks: list[tuple[float, float]], stake: float, theta: float) -> dict:
    """Buy `stake` dollars of YES by walking the ask levels (price, contracts), cheapest first.

    Returns avg_price (dollars per contract, before fees), contracts, spent (dollars, at most stake),
    fee_per_contract (taker fee theta*p*(1-p) charged per fill at each level's price, on top of the
    stake) and filled (False when the whole book is worth less than the stake: "thin").
    Contract amounts are not rounded to the exchange's 0.01 step.
    """
    spent = contracts = fee = 0.0
    for px, qty in sorted(asks):
        left = stake - spent
        if left <= 1e-9:
            break
        if px <= 0 or qty <= 0:
            continue
        take = min(qty, left / px)
        spent += take * px
        contracts += take
        fee += taker_fee(px, theta) * take
    if contracts == 0:
        return {"avg_price": None, "contracts": 0.0, "spent": 0.0, "fee_per_contract": None, "filled": False}
    return {"avg_price": spent / contracts, "contracts": contracts, "spent": spent,
            "fee_per_contract": fee / contracts, "filled": spent >= stake - 1e-6}
