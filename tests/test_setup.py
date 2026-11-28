"""setup.py: what the switched-on layers lack, fetched by itself."""
import time

from livemap_helper import setup


def test_first_start_fetches_maps_and_borders_whatever_is_on(monkeypatch):
    monkeypatch.setattr(setup, "missing", lambda w: True)
    monkeypatch.setattr(setup, "running", lambda: set())
    assert setup.needed(["geoip"], {}) == ["maps", "borders", "geoip"]
    # once anything was fetched, only what is wanted
    assert setup.needed(["geoip"], {"first": 1}) == ["geoip"]


def test_present_running_and_cooling_are_skipped(monkeypatch):
    monkeypatch.setattr(setup, "missing", lambda w: w != "borders")
    monkeypatch.setattr(setup, "running", lambda: {"geoip"})
    state = {"first": 1, "tried": {"infrastructure": time.time() - 60}}
    assert setup.needed(["borders", "geoip", "infrastructure", "maps"], state) == ["maps"]
    state["tried"]["infrastructure"] = time.time() - setup.RETRY - 1
    assert setup.needed(["infrastructure"], state) == ["infrastructure"]


def test_unknown_names_are_ignored(monkeypatch):
    monkeypatch.setattr(setup, "missing", lambda w: True)
    monkeypatch.setattr(setup, "running", lambda: set())
    assert setup.needed(["hires", "nonsense"], {"first": 1}) == []
