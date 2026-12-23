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


def test_a_dead_run_releases_the_lock_and_a_live_one_keeps_it(data_dir):
    import os
    import time
    from livemap_helper import setup
    setup.write_state({"running": ["maps"], "running_since": time.time(), "running_pid": os.getpid()})
    assert setup.running() == {"maps"}
    setup.write_state({"running": ["maps"], "running_since": time.time(), "running_pid": 2 ** 22 + 12345})   # no such process
    assert setup.running() == set()
    setup.write_state({"running": ["maps"], "running_since": time.time() - 3700, "running_pid": os.getpid()})  # silent an hour
    assert setup.running() == set()
