"""The feeds that write UTC without saying so (GDACS, EFFIS, CWFIS) must give the same ages on every desktop.
A naive strptime().timestamp() read them in the desktop's zone: -6 h in Seattle for an event two hours old,
+11 h in Tokyo. Each parser is run under three zones and must agree with UTC to the minute."""
import os
import time
from datetime import datetime, timezone

import pytest

from livemap_helper import fires, floods, storms
from livemap_helper.common import utc_epoch

ZONES = ("UTC", "America/Los_Angeles", "Asia/Tokyo")


def _in_zone(tz, fn):
    old = os.environ.get("TZ")
    os.environ["TZ"] = tz
    time.tzset()
    try:
        return fn()
    finally:
        if old is None:
            del os.environ["TZ"]
        else:
            os.environ["TZ"] = old
        time.tzset()


def _stamp(ago_h):
    return datetime.fromtimestamp(time.time() - ago_h * 3600, timezone.utc).strftime("%Y-%m-%dT%H:%M:%S")


def test_utc_epoch_ignores_the_desktop_zone():
    for tz in ZONES:
        assert _in_zone(tz, lambda: utc_epoch("2026-12-22T12:00:00")) == 1797940800
        assert _in_zone(tz, lambda: utc_epoch("2026-12-22", "%Y-%m-%d", 10)) == 1797897600
    with pytest.raises(ValueError):
        utc_epoch("not a date")
    with pytest.raises((ValueError, TypeError)):
        utc_epoch(None)


def test_gdacs_storm_age_is_the_same_everywhere(monkeypatch):
    feature = {"type": "Feature", "geometry": {"type": "Point", "coordinates": [150.0, 15.0]},
               "properties": {"eventtype": "TC", "eventid": 1, "episodeid": 1, "name": "TEST-26", "alertlevel": "Green",
                              "datemodified": _stamp(2), "fromdate": _stamp(50), "todate": _stamp(2), "severitydata": {"severity": 60}}}
    monkeypatch.setattr(storms, "gdacs_list", lambda: {"type": "FeatureCollection", "features": [feature]})
    monkeypatch.setattr(storms, "remember_events", lambda *a, **k: None)
    hours = {tz: _in_zone(tz, lambda: storms.fetch_storms()[0]["hours"]) for tz in ZONES}
    assert all(abs(h - 2) < 0.1 for h in hours.values()), hours


def test_gdacs_flood_and_fire_ages_are_the_same_everywhere(monkeypatch):
    def feature(kind):
        return {"type": "Feature", "geometry": {"type": "Point", "coordinates": [10.0, 50.0]},
                "properties": {"eventtype": kind, "eventid": 2, "episodeid": 1, "name": "Somewhere", "alertlevel": "Orange", "country": "X",
                               "datemodified": _stamp(3), "fromdate": _stamp(75), "todate": _stamp(3), "severitydata": {"severity": 1, "severitytext": "x"}}}
    monkeypatch.setattr(floods, "gdacs_list", lambda: {"type": "FeatureCollection", "features": [feature("FL")]})
    monkeypatch.setattr(floods, "remember_events", lambda *a, **k: None)
    monkeypatch.setattr(fires, "gdacs_list", lambda: {"type": "FeatureCollection", "features": [feature("WF")]})
    monkeypatch.setattr(fires, "remember_events", lambda *a, **k: None)
    for tz in ZONES:
        fl = _in_zone(tz, floods.fetch_floods)[0]
        assert abs(fl["hours"] - 3) < 0.1 and abs(fl["days"] - 75 / 24) < 0.05, (tz, fl["hours"], fl["days"])
        wf = _in_zone(tz, fires.fetch_fires)[0]
        assert abs(wf["hours"] - 3) < 0.1, (tz, wf["hours"])
