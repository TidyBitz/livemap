"""The smaller audit items: the frames cache is pruned, events.json is locked across processes, a crashing
command still prints one JSON object, and the sun position no longer needs the deprecated utcfromtimestamp."""
import json
import os
import sys
import threading
import time

from livemap_helper import common, fetch


def test_frames_are_pruned_to_the_newest_few(data_dir):
    fetch.FRAMES.mkdir(parents=True)
    for i, name in enumerate(["a", "b", "c", "d", "e"]):
        d = fetch.FRAMES / name
        d.mkdir()
        (d / "frame.json").write_text("{}")
        os.utime(d, (time.time() - 1000 + i * 10, time.time() - 1000 + i * 10))
    gone = fetch.prune_frames(keep="c", limit=3)
    left = sorted(p.name for p in fetch.FRAMES.iterdir())
    assert "c" in left and len(left) == 3 and "a" in gone and "b" in gone


def test_remember_events_keeps_both_kinds_under_concurrency(data_dir):
    """Two kinds remembered from two threads at the same moment: neither write loses the other."""
    go = threading.Barrier(2)

    def run(kind):
        go.wait()
        for _ in range(30):
            common.remember_events(kind, [{"id": kind + "-1", "x": 1}], key_of=lambda it: it["id"], keep_hours=1)
    ts = [threading.Thread(target=run, args=(k,)) for k in ("storm", "volcano")]
    for t in ts:
        t.start()
    for t in ts:
        t.join()
    mem = json.loads(common.EVENTS.read_text(encoding="utf-8"))
    assert "storm" in mem and "volcano" in mem


def test_main_catches_an_unexpected_exception(monkeypatch, capsys):
    from livemap_helper import cli
    monkeypatch.setattr(sys, "argv", ["livemap-helper", "status", "--offline"])
    parser = cli.build_parser()

    def boom(args):
        raise KeyError("surprise")
    monkeypatch.setattr(cli, "build_parser", lambda: _Patched(parser, boom))
    monkeypatch.setattr(cli, "arm_watchdog", lambda cmd: None)
    import pytest
    with pytest.raises(SystemExit) as e:
        cli.main()
    assert e.value.code == 1
    out = capsys.readouterr()
    assert json.loads(out.out)["error"].startswith("KeyError") and "LIVEMAP_DEBUG" in out.err


class _Patched:
    def __init__(self, parser, fn):
        self.parser, self.fn = parser, fn

    def parse_args(self):
        args = self.parser.parse_args()
        args.fn = self.fn
        return args


def test_sun_position_matches_the_old_formula():
    from livemap_helper import passes
    lat, lon = passes.sun_position(1797940800)       # 2026-12-22 12:00 UTC: sun near the Tropic of Capricorn, over Greenwich
    assert -23.6 < lat < -23.3 and abs(lon) < 2
