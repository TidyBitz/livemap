"""The widget's feed fetches NASA FIRMS hotspots (5-20 MB every three hours) only when the wallpaper shows wildfires
with the hotspot source on. It used to fetch them with Wildfires off, which is what the README's "a few hundred KB
an hour" could not survive."""
import json
import types

import pytest

from livemap_helper import common, feed


@pytest.fixture
def quiet_feed(monkeypatch):
    """Every fetch in the feed answers empty, except the one being watched."""
    calls = []

    def watched(*a, **k):
        calls.append("hotspots")
        return []
    monkeypatch.setattr(feed, "fetch_hotspots", watched)
    monkeypatch.setattr(feed, "rate_hotspots", lambda *a, **k: [])
    monkeypatch.setattr(feed, "cluster_hotspots", lambda *a, **k: [])
    monkeypatch.setattr(feed, "last_good", lambda name, fn, *a, **k: (None, None, None))
    monkeypatch.setattr(feed, "quakes_cached", lambda *a, **k: ([], []))
    import socket
    import urllib.request

    def offline(*a, **k):
        raise OSError("no network in tests")
    monkeypatch.setattr(common, "_http", offline)
    monkeypatch.setattr(urllib.request, "urlopen", offline)
    monkeypatch.setattr(socket, "create_connection", offline)
    monkeypatch.setattr(feed, "emit", lambda obj: None)
    return calls


def _layers(shown, fire_sources=29, fire_focus=1):
    common.LAYERS.write_text(json.dumps({"shown": shown, "fire_sources": fire_sources, "fire_focus": fire_focus}))


def _run():
    feed.cmd_feed(types.SimpleNamespace(feed="4.5_day", limit=50, range=0, past=False, since=None, until=None))


def test_no_hotspots_with_wildfires_off(quiet_feed):
    _layers(["quakes", "storms"], fire_sources=31)
    _run()
    assert quiet_feed == []


def test_no_hotspots_without_the_hotspot_source(quiet_feed):
    _layers(["quakes", "fires"], fire_sources=29)              # bit 2 (hotspots) off: the default
    _run()
    assert quiet_feed == []


def test_no_hotspots_before_the_wallpaper_has_spoken(quiet_feed):
    common.LAYERS.unlink(missing_ok=True)                        # a fresh install: no layers.json yet
    _run()
    assert quiet_feed == []


def test_hotspots_when_fires_and_the_source_are_on(quiet_feed):
    _layers(["quakes", "fires"], fire_sources=31)
    _run()
    assert quiet_feed == ["hotspots"]
