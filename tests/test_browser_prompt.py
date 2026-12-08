"""Combo checker's "Copy browser prompt": the text a browser agent gets. Offline. Kalshi tickers are invented."""

import pytest
from fastapi.testclient import TestClient

import api
from spi import combos as cb
from spi.sources.kalshi import event_url


def leg(player="Jalen Johnson", stat="REB", line=6, team="ATL", game="nba-bos-atl-2026-12-08", ask=0.89,
        kstatus="matched", kticker="KXNBAREB-26DEC08BOSATL-ATLJDOE1-6", kask=0.88, slug="astatc-nba-bos-atl-2026-12-08-reb-jaljoh-gte6"):
    return {"player": player, "stat": stat, "line": line, "team": team, "opponent": "BOS", "game_id": game,
            "tip_off": "2026-12-09T00:00:00+00:00", "market_slug": slug,
            "market_url": f"https://polymarket.us/sports/nba/{game}", "ask": ask, "kalshi_status": kstatus,
            "kalshi_ticker": kticker, "kalshi_url": event_url(kticker) if kticker else None, "kalshi_ask": kask}


TWO = [leg(), leg(player="Devin Vassell", stat="3PM", line=2, team="SAS", game="nba-sas-mem-2026-12-08", ask=0.70,
                  kticker="KXNBA3PT-26DEC08SASMEM-SASDVASSELL24-2", kask=0.69, slug="astatc-nba-sas-mem-2026-12-08-3pm-devvas-gte2")]


def test_kalshi_event_url():
    assert event_url("KXNBAREB-26DEC08BOSATL-ATLJDOE1-6") == "https://kalshi.com/markets/kxnbareb/nba-player-rebounds/kxnbareb-26dec08bosatl"
    assert event_url("KXNBAPRA-26DEC08BOSATL-X-6") is None  # not a series we compare


def test_polymarket_prompt_lists_each_leg_in_venue_wording_and_stops_before_staking():
    p = cb.browser_prompt(TWO, "polymarket")
    assert "Jalen Johnson 6+ total rebounds (rules: records 6 or more total rebounds), side YES" in p
    assert "Devin Vassell 2+ three-point field goals made" in p
    assert "Game: BOS @ ATL, Tue Dec 8, 7:00 PM ET" in p and "Game: SAS @ MEM, Tue Dec 8, 7:00 PM ET" in p
    assert "Market id: astatc-nba-bos-atl-2026-12-08-reb-jaljoh-gte6" in p
    assert "Page: https://polymarket.us/sports/nba/nba-bos-atl-2026-12-08" in p
    assert "Board price (best YES ask): $0.89" in p and "$0.70" in p
    assert "Do NOT place, submit or confirm any order." in p
    assert "Then STOP. Do not enter a stake or amount, do not confirm, and do not submit the order." in p
    assert "skip that leg" in p and "more than 2¢" in p and "Never substitute" in p


def test_kalshi_prompt_uses_ticker_event_page_and_kalshi_price():
    p = cb.browser_prompt(TWO, "kalshi")
    assert "Jalen Johnson: 6+ rebounds (Kalshi line: over 5.5), side YES" in p
    assert "Devin Vassell: 2+ threes (Kalshi line: over 1.5)" in p
    assert "Market ticker: KXNBAREB-26DEC08BOSATL-ATLJDOE1-6" in p
    assert "Page: https://kalshi.com/markets/kxnbareb/nba-player-rebounds/kxnbareb-26dec08bosatl" in p
    assert "Board price (best YES ask): $0.88" in p and "$0.69" in p and "on Kalshi in my browser" in p


@pytest.mark.parametrize("legs, venue, msg", [
    ([leg(), leg(kstatus="no market", kticker=None, kask=None)], "kalshi", "not on Kalshi (no exact match): Jalen Johnson REB 6+"),
    ([leg(), leg(kstatus="?", kticker=None, kask=None)], "kalshi", "not on Kalshi"),
    ([leg(), {**leg(player="J. Doe"), "market_slug": "", "ask": None}], "polymarket", "not on Polymarket US (manual leg, no market): J. Doe"),
    ([leg()], "polymarket", "at least 2 legs"),
    (TWO, "fanduel", "venue must be"),
])
def test_prompt_refuses_rather_than_guessing(legs, venue, msg):
    with pytest.raises(cb.PromptError, match=msg.replace("(", r"\(").replace(")", r"\)")):
        cb.browser_prompt(legs, venue)


def test_endpoint():
    client = TestClient(api.app)
    ok = client.post("/api/browser-prompt", json={"legs": TWO, "venue": "kalshi"})
    assert ok.status_code == 200 and ok.json()["prompt"].startswith("Help me set up a combo (parlay) on Kalshi")
    bad = client.post("/api/browser-prompt", json={"legs": TWO[:1], "venue": "kalshi"})
    assert bad.status_code == 422 and "at least 2 legs" in bad.json()["detail"]
