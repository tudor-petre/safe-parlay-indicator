from datetime import datetime, timezone

import pytest

from spi import matching
from spi.matching import confirm_teams, match_props, needs_search, normalize, resolve
from spi.models import Prop, StatzPlayer

# Invented players; each one carries a naming quirk the matcher must handle.


def P(name, slug, team):
    return StatzPlayer(name=name, slug=slug, team=team)


ROSTERS = {
    "LAL": [P("Tomas Vidovic", "tomas-vidovic", "LAL"), P("Rory Vance", "rory-vance", "LAL")],
    "MEM": [P("Dane Holt Jr.", "dane-holt-jr", "MEM")],
    "NOP": [P("Benjamin Osei", "benjamin-osei", "NOP")],
    "DAL": [P("R.J. Calder", "rj-calder", "DAL")],
    "DEN": [P("Petar Marković", "petar-markovic", "DEN"), P("Edward Marsh", "edward-marsh", "DEN")],
    "OKC": [P("Kaden Rowe", "kaden-rowe", "OKC"), P("Kayden Rowe", "kayden-rowe", "OKC")],
    "ATL": [P("Simeon Hart-Lowry", "simeon-hart-lowry", "ATL")],
    "SAS": [P("De'Shaun Mabry", "deshaun-mabry", "SAS")],
}


@pytest.fixture
def alias(monkeypatch):
    """An invented nickname that isn't a first-name prefix ("Teddy" for "Edward")."""
    monkeypatch.setitem(matching.ALIASES, "teddy marsh", "edward marsh")


def prop(name, team):
    return Prop(player_name=name, team=team, opponent="XXX", game_id="g", tip_off=datetime(2026, 12, 5, tzinfo=timezone.utc),
                stat="PTS", line=10, yes_best_ask=0.9, yes_best_bid=0.88, spread=0.02, market_slug=f"m-{name}",
                market_url="u", rules_text="r", dnp_rule="LFMP")


@pytest.mark.parametrize("raw, key", [
    ("Tomas Vidović", "tomas vidovic"),
    ("Dane Holt Jr.", "dane holt"),
    ("Owen Price III", "owen price"),
    ("R.J. Calder", "rj calder"),
    ("RJ Calder", "rj calder"),
    ("De'Shaun Mabry", "deshaun mabry"),
    ("Simeon Hart-Lowry", "simeon hart lowry"),
])
def test_normalize(raw, key):
    assert normalize(raw) == key


def test_normalize_applies_aliases(alias):
    assert normalize("Teddy Marsh") == "edward marsh"


@pytest.mark.parametrize("name, team, slug, method", [
    ("Tomas Vidović", "LAL", "tomas-vidovic", "exact"),          # accent on Polymarket side
    ("Petar Markovic", "DEN", "petar-markovic", "exact"),        # accent on Statz side
    ("Dane Holt", "MEM", "dane-holt-jr", "exact"),               # suffix only on one side
    ("RJ Calder", "DAL", "rj-calder", "exact"),                  # dots
    ("De'Shaun Mabry", "SAS", "deshaun-mabry", "exact"),
    ("Simeon Hart-Lowry", "ATL", "simeon-hart-lowry", "exact"),
    ("Ben Osei", "NOP", "benjamin-osei", "first-name prefix"),   # nickname
    ("Teddy Marsh", "DEN", "edward-marsh", "alias"),             # nickname that isn't a prefix
    ("Kaden Rowe", "OKC", "kaden-rowe", "exact"),                # near-namesake on the same team
])
def test_resolve_tricky_names(alias, name, team, slug, method):
    player, how = resolve(name, team, ROSTERS)
    assert (player.slug, how) == (slug, method)


def test_name_on_another_team_is_a_team_mismatch():
    matched, unmatched = match_props([prop("Tomas Vidovic", "DAL")], ROSTERS)
    assert unmatched == [] and matched[0].method == "other team"
    assert matched[0].team_mismatch and matched[0].player.team == "LAL"


def test_search_fallback_for_players_not_on_rosters():
    props = [prop("Ezra Quaid", "DAL"), prop("Nobody Atall", "DAL")]
    assert needs_search(props, ROSTERS) == ["Ezra Quaid", "Nobody Atall"]
    searched = {"Ezra Quaid": [P("Ezra Quaid", "ezra-quaid", "DAL")], "Nobody Atall": []}
    matched, unmatched = match_props(props, ROSTERS, searched)
    assert [(m.player.slug, m.method, m.team_mismatch) for m in matched] == [("ezra-quaid", "search", False)]
    assert unmatched[0].prop.player_name == "Nobody Atall"
    assert unmatched[0].reason == "no Statz player named 'Nobody Atall' on the DAL roster or Statz search"


def test_same_name_on_two_teams_in_search():
    searched = [P("Kaden Rowe", "kaden-rowe", "OKC"), P("Kaden Rowe", "kaden-rowe-2", "PHX")]
    player, how = resolve("Kaden Rowe", "PHX", {}, searched)
    assert (player.slug, how) == ("kaden-rowe-2", "search")
    player, reason = resolve("Kaden Rowe", "BOS", {}, searched)
    assert player is None and "ambiguous in search" in reason


def test_confirm_teams_uses_game_log_team():
    # Polymarket still lists a traded player on his old team; roster agrees, game log doesn't
    matched, _ = match_props([prop("Benjamin Osei", "NOP")], ROSTERS)
    assert not matched[0].team_mismatch
    confirmed = confirm_teams(matched, {"benjamin-osei": "MIA"})
    assert confirmed[0].team_mismatch and confirmed[0].player.team == "MIA"
    assert not confirm_teams(matched, {})[0].team_mismatch  # no log: keep roster team
