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
    assert setup.needed(["nonsense"], {"first": 1}) == []


def test_hires_is_an_opt_in_item_the_queue_knows(monkeypatch, data_dir):
    """The Essentials tick: wanted only when the wallpaper says so, never on the first start by itself."""
    monkeypatch.setattr(setup, "running", lambda: set())
    monkeypatch.setattr(setup, "missing", lambda w: w in ("hires", "maps", "borders"))
    assert "hires" not in setup.needed([], {})                       # first start: maps and borders, not 330 MB
    assert setup.needed(["hires"], {"first": 1}) == ["hires"]
    # missing() asks have_hires: twelve files on disk and it is not missing
    monkeypatch.undo()
    monkeypatch.setattr(setup, "running", lambda: set())
    assert setup.missing("hires") is True
    base = setup.DATA / "base"; base.mkdir(parents=True, exist_ok=True)
    for i in range(1, 13):
        (base / ("hires%02d.jpg" % i)).write_bytes(b"x")
    assert setup.missing("hires") is False                            # have_hires() looks at the files themselves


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


def test_the_queue_records_done_failed_and_took(monkeypatch, data_dir):
    """cmd_setup runs the queue: each item is stamped tried, timed, and ends in done or failed; the lock is released."""
    import types
    from livemap_helper import setup
    outputs = []
    monkeypatch.setattr(setup, "emit", lambda obj: outputs.append(obj))
    arrived = set()

    def fetch(what):
        if what == "geoip":
            raise OSError("no network")
        arrived.add(what)
    monkeypatch.setattr(setup, "fetch", fetch)
    monkeypatch.setattr(setup, "missing", lambda w: w not in arrived)
    setup.cmd_setup(types.SimpleNamespace(check=False, what="maps,borders,geoip"))
    out = outputs[-1]
    assert out["done"] == ["maps", "borders"] and list(out["failed"]) == ["geoip"] and "no network" in out["failed"]["geoip"]
    assert set(out["took"]) == {"maps", "borders", "geoip"} and all(isinstance(v, int) for v in out["took"].values())
    state = setup.read_state()
    assert state["running"] == [] and set(state["tried"]) == {"maps", "borders", "geoip"} and state["first"] > 0
    assert setup.running() == set()
    # the check that follows says what is still needed, carries the failure and the times
    setup.cmd_setup(types.SimpleNamespace(check=True, what="maps,borders,geoip"))
    chk = outputs[-1]
    assert chk["needed"] == [] and chk["failed"] == {"geoip": chk["failed"]["geoip"]} and chk["took"]["maps"] >= 0   # geoip cools for RETRY
