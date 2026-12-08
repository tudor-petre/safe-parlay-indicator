"""Shared test setup: no test reaches Kalshi over the network (it returns no markets unless a test patches it)."""

import pytest

import spi.board as bd


@pytest.fixture(autouse=True)
def no_kalshi_network(monkeypatch):
    monkeypatch.setattr(bd, "fetch_kalshi", lambda day: ([], []))
    monkeypatch.setattr(bd, "fetch_combo_events", lambda: set())
