"""status.py: the page never waits for one slow source, and knows whether a wallpaper is running."""
import json
import os
import time
import types

from livemap_helper import common, status


def _run_status(monkeypatch, capsys, jobs, offline=True):
    monkeypatch.setattr(status, "status_jobs", lambda offline, feed: jobs)
    monkeypatch.setattr(status, "wallpaper_log", lambda: [])
    monkeypatch.setattr(status, "_exit", lambda code: None)
    status.cmd_status(types.SimpleNamespace(offline=offline, feed="4.5_day", names=False))
    return json.loads(capsys.readouterr().out.strip().splitlines()[-1])


def test_a_stuck_check_does_not_hold_the_page(monkeypatch, capsys):
    monkeypatch.setattr(status, "DEADLINE", 1)

    def stuck():
        time.sleep(30)
        return "ok", "never"

    jobs = [("Quick", lambda: ("ok", "fine")), ("Stuck", stuck), ("After", lambda: ("warn", "note"))]
    t = time.monotonic()
    r = _run_status(monkeypatch, capsys, jobs)
    assert time.monotonic() - t < 5
    by_name = {c["name"]: c for c in r["checks"]}
    assert by_name["Quick"]["state"] == "ok"
    assert by_name["After"]["state"] == "warn" and by_name["After"]["detail"] == "note"
    assert by_name["Stuck"]["state"] == "warn" and "no answer within 1 s" in by_name["Stuck"]["detail"]


def test_running_version_comes_from_the_heartbeat(monkeypatch, capsys, data_dir):
    jobs = [("Quick", lambda: ("ok", "fine"))]
    # no layers.json: nothing is running
    assert _run_status(monkeypatch, capsys, jobs)["running"] == ""
    # a wallpaper that says its version
    common.write_layers("quakes", running="0.51")
    assert _run_status(monkeypatch, capsys, jobs)["running"] == "0.51"
    # one from before 0.51 never says: a fresh heartbeat with no version is "an older version"
    common.LAYERS.write_text(json.dumps({"shown": ["quakes"]}), encoding="utf-8")
    assert _run_status(monkeypatch, capsys, jobs)["running"] == "an older version"
    # and a stale file is a wallpaper that is not running at all
    old = time.time() - 600
    os.utime(common.LAYERS, (old, old))
    assert _run_status(monkeypatch, capsys, jobs)["running"] == ""


def test_unchanged_heartbeat_touches_the_file(data_dir):
    common.write_layers("quakes,storms", running="0.52")
    old = time.time() - 600
    os.utime(common.LAYERS, (old, old))
    before = common.LAYERS.read_text(encoding="utf-8")
    common.write_layers("quakes,storms", running="0.52")        # nothing changed
    assert common.LAYERS.read_text(encoding="utf-8") == before   # no rewrite
    assert common.wallpaper_alive()                               # but a fresh mtime
