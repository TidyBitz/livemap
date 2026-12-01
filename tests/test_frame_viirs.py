"""The daily satellite picture: the first satellite with a picture is used, a black layer or day is skipped."""
import io

import pytest
from PIL import Image

from livemap_helper import fetch


def _jpeg(colour):
    im = Image.new("RGB", (256, 128), colour)
    buf = io.BytesIO()
    im.save(buf, "JPEG")
    return buf.getvalue()


def _fake_http(answers):
    """answers: {(layer, day): colour}; anything else is black (what GIBS serves for a retired layer)."""
    def http(url, timeout=None, limit=None):
        layer = url.split("LAYERS=")[1].split("&")[0]
        day = url.split("TIME=")[1].split("&")[0] if "TIME=" in url else ""
        return 200, {}, _jpeg(answers.get((layer, day), (0, 0, 0))), "image/jpeg"
    return http


N21, N20 = fetch.GIBS_LAYERS["viirs"]


def test_primary_satellite_with_the_day_wins(monkeypatch):
    monkeypatch.setattr(fetch, "_http", _fake_http({(N21, "2026-11-29"): (90, 120, 160), (N20, "2026-11-29"): (90, 120, 160)}))
    assert fetch.pick_daily_layer(fetch.GIBS_LAYERS["viirs"], -180, 180, "2026-11-29", log=lambda *a: None) == (N21, "2026-11-29")


def test_second_satellite_when_the_first_is_black(monkeypatch):
    monkeypatch.setattr(fetch, "_http", _fake_http({(N20, "2026-11-29"): (90, 120, 160)}))
    assert fetch.pick_daily_layer(fetch.GIBS_LAYERS["viirs"], -180, 180, "2026-11-29", log=lambda *a: None) == (N20, "2026-11-29")


def test_the_day_before_when_the_day_is_not_there_yet(monkeypatch):
    monkeypatch.setattr(fetch, "_http", _fake_http({(N21, "2026-11-28"): (90, 120, 160)}))
    assert fetch.pick_daily_layer(fetch.GIBS_LAYERS["viirs"], -180, 180, "2026-11-29", log=lambda *a: None) == (N21, "2026-11-28")


def test_all_black_is_a_plain_failure_not_a_black_map(monkeypatch):
    monkeypatch.setattr(fetch, "_http", _fake_http({}))
    with pytest.raises(SystemExit) as e:
        fetch.pick_daily_layer(fetch.GIBS_LAYERS["viirs"], -180, 180, "2026-11-29", log=lambda *a: None)
    assert "no satellite picture" in str(e.value)


def test_a_frame_without_a_satellite_is_stale(tmp_path, monkeypatch):
    monkeypatch.setattr(fetch, "FRAMES", tmp_path)
    (tmp_path / "k").mkdir()
    (tmp_path / "k" / "base.jpg").write_bytes(_jpeg((0, 0, 0)))
    import json, time
    (tmp_path / "k" / "frame.json").write_text(json.dumps({"style": "viirs", "day": "2026-11-29", "at": int(time.time())}))
    st = fetch.frame_state("viirs", "k")
    assert st["ready"] and st["stale"]                       # built before 0.53 (Suomi NPP): rebuilt from the new satellites
    (tmp_path / "k" / "frame.json").write_text(json.dumps({"style": "viirs", "day": "2026-11-29", "satellite": "NOAA-21", "at": int(time.time())}))
    st = fetch.frame_state("viirs", "k")
    assert st["ready"] and not st["stale"] and st["satellite"] == "NOAA-21"


def test_polar_night_is_filled_from_the_month_map(tmp_path, monkeypatch):
    monkeypatch.setattr(fetch, "DATA", tmp_path)
    (tmp_path / "base").mkdir()
    Image.new("RGB", (720, 360), (120, 100, 60)).save(tmp_path / "base" / "11.jpg")      # November's map: a brown world
    pic = Image.new("RGB", (800, 400), (40, 90, 140))                                       # the satellite picture: blue sea
    pic.paste((0, 0, 0), (0, 0, 800, 120))                                                  # black polar night across the top
    out, share = fetch.fill_polar_night(pic, 72, -56, -180, 180, "2026-11-29", log=lambda *a: None)
    assert 0.25 < share < 0.35
    top = out.getpixel((400, 40))
    assert top[0] > 40 and top != (0, 0, 0)                                                # brown-ish, darkened, not black
    assert out.getpixel((400, 300)) == (40, 90, 140)                                        # daylight untouched
    mid = out.getpixel((400, 120))                                                          # the join is a blend, not a step
    assert mid != (0, 0, 0) and mid != (40, 90, 140)


def test_a_daylight_picture_is_left_alone(tmp_path, monkeypatch):
    monkeypatch.setattr(fetch, "DATA", tmp_path)
    pic = Image.new("RGB", (800, 400), (40, 90, 140))
    out, share = fetch.fill_polar_night(pic, 72, -56, -180, 180, "2026-06-15", log=lambda *a: None)
    assert share == 0 and out is pic
