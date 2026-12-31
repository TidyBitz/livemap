"""The maritime locator chart: drawn from the borders on disk, the incident as a bright pin, the window's other
incidents as dots, cached by incident and neighbours, pruned."""
import json

import pytest

from livemap_helper import charts

PIL = pytest.importorskip("PIL")


def _land_file():
    # a crude Arabian peninsula and Iran, enough to show a coast around Hormuz
    arabia = [[39, 20], [56, 26], [60, 22], [55, 17], [44, 12], [39, 20]]
    iran = [[45, 39], [62, 37], [62, 25], [56, 26.5], [50, 30], [45, 39]]
    return {"type": "FeatureCollection", "features": [
        {"type": "Feature", "properties": {"NAME": "Saudi Arabia", "LABEL_X": 45, "LABEL_Y": 24, "LABELRANK": 2}, "geometry": {"type": "Polygon", "coordinates": [arabia]}},
        {"type": "Feature", "properties": {"NAME": "Iran", "LABEL_X": 54, "LABEL_Y": 32, "LABELRANK": 2}, "geometry": {"type": "MultiPolygon", "coordinates": [[iran]]}}]}


@pytest.fixture
def land(data_dir, monkeypatch):
    charts.BORDERS.mkdir(parents=True, exist_ok=True)
    (charts.BORDERS / "ne_110m_admin_0_countries.geojson").write_text(json.dumps(_land_file()))
    (charts.BORDERS / "ne_50m_geography_marine_polys.geojson").write_text(json.dumps({"type": "FeatureCollection", "features": [
        {"type": "Feature", "properties": {"name": "Gulf of Oman", "scalerank": 3}, "geometry": {"type": "Polygon", "coordinates": [[[57, 23], [60, 25], [58, 26], [56.5, 25], [57, 23]]]}}]}))
    monkeypatch.setattr(charts, "_LAND", None)
    monkeypatch.setattr(charts, "_LABELS", None)
    return charts.BORDERS


def test_chart_has_the_pin_the_dots_and_land(land):
    it = {"id": "ukmto:1", "lat": 26.3, "lon": 56.4, "level": 2}
    others = [{"id": "ukmto:2", "lat": 26.0, "lon": 56.9, "level": 3}, {"id": "ukmto:3", "lat": 25.6, "lon": 57.3, "level": 1},
              {"id": "far", "lat": 5.0, "lon": 3.0, "level": 2}]                      # Gulf of Guinea: not on this chart
    out = charts.maritime_chart(it, [it] + others, 7)
    assert out and out.exists() and out.name.startswith("maritime-")
    img = PIL.Image.open(out).convert("RGB")
    assert img.size == (charts.W, charts.H)
    px = img.load()
    assert px[charts.W // 2, charts.H // 2] == charts.TONE[2]                       # the pin, in the attack colour
    assert px[10, 10] == charts.LAND or px[10, 10] == charts.SEA                    # the corner is land or sea, never garbage
    colours = {px[x, y] for x in range(0, charts.W, 3) for y in range(0, charts.H, 3)}
    assert charts.LAND in colours and charts.SEA in colours                         # both drawn
    # the same incident with the same neighbours reuses the file; a different window makes a new one
    again = charts.maritime_chart(it, [it] + others, 7)
    assert again == out
    other = charts.maritime_chart(it, [it] + others[:1], 14)
    assert other != out and other.exists()


def test_labels_are_read_from_the_files(land):
    L = charts._labels()
    assert ("Gulf of Oman" in [w[2] for w in L["water"]]) and ("Iran" in [c[2] for c in L["country"]])


def test_unplaced_reports_neither_chart_nor_crash(land):
    it = {"id": "u1", "lat": None, "lon": None, "level": 2}
    assert charts.maritime_chart(it, [it, {"id": "u2", "lat": 26, "lon": 56, "level": 1}], 7) is None
    ok = {"id": "u3", "lat": 26.4, "lon": 56.6, "level": 2}
    assert charts.maritime_chart(ok, [ok, it], 7) is not None      # a neighbour without a position is simply left out


def test_nearby_words_sum_the_window():
    from livemap_helper.feed import nearby_words
    near = [{"type": "Attack", "vessel_type": "tanker"}, {"type": "Attack", "vessel_type": "Tanker"}, {"type": "Boarding", "vessel_type": "bulk carrier"},
            {"type": "Suspicious approach", "vessel_type": "vessel"}, {"type": "Attack", "vessel_type": ""}]
    words = nearby_words(near, 7)
    assert words.startswith("5 in 7 days \u00b7 3 attacks, 1 boarding, 1 suspicious approach") and "tanker \u00d72" in words and "bulk carrier" in words
    assert nearby_words([], 7) == ""


def test_no_land_file_means_no_chart(data_dir, monkeypatch):
    monkeypatch.setattr(charts, "_LAND", None)
    assert charts.maritime_chart({"id": "x", "lat": 0, "lon": 0, "level": 1}, [], 7) is None


def test_old_charts_are_pruned(land):
    it = {"id": "p", "lat": 26.3, "lon": 56.4, "level": 2}
    for i in range(65):
        charts.maritime_chart(dict(it, id="p%d" % i), [], 7)
    assert len(list(charts.PICTURES.glob("maritime-*.png"))) <= 61


def test_flood_chart_draws_the_area_and_lists_the_neighbour(land, monkeypatch):
    area = [[(55.0, 25.5), (56.5, 25.4), (57.0, 26.2), (55.5, 26.4), (55.0, 25.5)]]
    it = {"id": "gdacs:FL1", "lat": 25.9, "lon": 56.0, "alert": "red", "area": area}
    nb = {"id": "gdacs:FL2", "lat": 26.8, "lon": 57.5, "alert": "green", "area": []}
    path, note = charts.flood_chart(it, [it, nb], None)             # no radar frame: a chart all the same
    assert path and path.exists() and note == ""
    from PIL import Image
    im = Image.open(path).convert("RGB")
    px = im.getpixel((charts.W // 2, charts.H // 2 - 30))             # inside the area, above the pin: red-tinted land
    assert px[0] > px[2] + 20                                         # the fill is a 70/255 wash over sea or land
    again, _ = charts.flood_chart(it, [it, nb], None)
    assert again == path                                              # cached
    moved, _ = charts.flood_chart(it, [it, nb], (1700000000, "/v2/radar/x"))
    assert moved != path                                              # a radar frame is part of the key


def test_flood_chart_takes_the_wallpapers_flat_rings(land):
    flat = [[55.0, 25.5, 56.5, 25.4, 57.0, 26.2, 55.5, 26.4, 55.0, 25.5]]         # floods.py stores rings flat
    it = {"id": "nws:1", "lat": 25.9, "lon": 56.0, "alert": "orange", "area": flat}
    path, _ = charts.flood_chart(it, [it], None)
    assert path and path.exists()
    assert charts.pairs(flat[0]) == charts.pairs([(55.0, 25.5), (56.5, 25.4), (57.0, 26.2), (55.5, 26.4), (55.0, 25.5)])


def test_flood_chart_survives_a_failing_radar(land, monkeypatch):
    from livemap_helper import radar
    monkeypatch.setattr(radar, "read_index", lambda now=None: {"host": "https://x", "radar": {"past": []}})
    def boom(*a, **k):
        raise RuntimeError("tile 5/1/1: HTTP 503")
    monkeypatch.setattr(radar, "fetch_tile", boom)
    it = {"id": "gdacs:FL9", "lat": 25.9, "lon": 56.0, "alert": "orange", "area": []}
    path, note = charts.flood_chart(it, [it], (1700000000, "/v2/radar/x"))
    assert path and "radar not drawn" in note


def test_a_country_centred_warning_gets_a_note_not_a_chart(land):
    from livemap_helper.feed import flood_picture
    out = flood_picture({"id": "ma:de:1", "lat": 51.2, "lon": 10.4, "alert": "green", "area": [], "approx": True}, [], 0)
    assert "image" not in out and "country's centre" in out["picture_note"]
    it = {"id": "nws:x", "lat": 25.9, "lon": 56.0, "alert": "green", "area": []}
    assert not charts.flood_chart_cached(it)
    charts.flood_chart(it, [it], None)
    assert charts.flood_chart_cached(it)


def test_alert_chart_fills_the_oblast_and_counts_the_others(land):
    import json
    import pathlib
    regions = json.load(open(pathlib.Path(__file__).resolve().parents[1] / "livemap/contents/data/ukraine-regions.json"))["regions"]
    alerts = {"UA-05": {"status": "A"}, "UA-32": {"status": "A"}}
    r = next(x for x in regions if x["code"] == "UA-05")
    path = charts.alert_chart(r, regions, alerts, now=1700000000)
    assert path and path.exists()
    from PIL import Image
    px = Image.open(path).convert("RGB").getpixel((charts.W // 2, charts.H // 2 + 10))
    assert px[0] > px[2] + 40                                         # this oblast: filled red
    assert charts.alert_chart(r, regions, alerts, now=1700000000) == path   # cached by the set under alert
    assert charts.alert_chart(r, regions, {"UA-05": {"status": "A"}}, now=1700000000) != path


def test_debris_chart_draws_the_strip_and_keeps_to_its_budget(land):
    """An unclaimed re-entry notice gets a sea chart like a maritime incident's: the strip in the launch layer's
    colour, cached by record and state, and the per-run budget counts only new drawings."""
    import time
    now = time.time()
    z = {"id": "nga:3836/26", "kind": "reentry", "areas": [{"ring": [[-30.0, 70.0], [-37.0, 86.0], [-41.0, 95.5], [-35.0, 79.5]],
                                                            "windows": [[now - 3600, now + 7200]]}]}
    budget = [1]
    out = charts.debris_chart(z, now, budget=budget)
    assert out and out.name.startswith("debris-") and budget == [0]
    img = PIL.Image.open(out).convert("RGB")
    assert any(abs(px[0] - 255) < 60 and px[2] < 120 and px[0] > px[2] + 60 for px in [img.getpixel((x, y)) for x in range(100, 620, 20) for y in range(80, 340, 20)])
    assert charts.debris_chart(z, now, budget=[0]) == out            # cached: free
    assert charts.debris_chart({"id": "x", "areas": [{"ring": [[-30.0, 70.0], [-37.0, 86.0], [-41.0, 95.5]], "windows": []}]}, now, budget=[0]) is None
    assert charts.debris_chart({"id": "y", "areas": []}, now) is None
    assert 6.0 <= charts.debris_span(z) <= 40.0


def test_maritime_neighbours_fade_with_age_and_the_globe_sits_in_the_corner(land):
    """Yesterday's incident is a bright dot, the window's last day a faint one (the hue kept), and the little globe
    in the top-right corner shows sea and land with the chart's box."""
    import time
    now = time.time()
    it = {"id": "u:1", "lat": 24.5, "lon": 58.0, "level": 2, "when": now}
    fresh = {"id": "u:2", "lat": 24.5, "lon": 56.5, "level": 3, "when": now - 3600}
    old = {"id": "u:3", "lat": 24.5, "lon": 59.5, "level": 3, "when": now - 13 * 86400}
    out = charts.maritime_chart(it, [it, fresh, old], 14)
    img = PIL.Image.open(out).convert("RGB")
    xf = charts.W / 2 + (56.5 - 58.0) / charts.SPAN_LON * charts.W
    xo = charts.W / 2 + (59.5 - 58.0) / charts.SPAN_LON * charts.W
    f, o = img.getpixel((int(xf), charts.H // 2)), img.getpixel((int(xo), charts.H // 2))
    assert f[0] > o[0] + 60 and f[0] > f[1] + 80 and o[0] > o[2] + 20          # the fresh one brighter; both still red
    corner = [img.getpixel((charts.W - 10 - 47 + dx, 10 + 47 + dy)) for dx in range(-30, 31) for dy in range(-30, 31)]
    assert any(px == charts.SEA or px == (74, 84, 100) for px in corner)        # the globe's sea or land
    assert any(abs(px[0] - 255) < 40 and px[1] > 150 and px[2] < 120 for px in corner)   # the chart's box


def test_globe_lands_on_a_satellite_crop_from_its_bbox(land):
    """A Worldview crop gets the globe from the BBOX in its URL; a URL without one is left alone."""
    im = PIL.Image.new("RGB", (560, 400), (30, 30, 30))
    url = "https://wvs.earthdata.nasa.gov/api/v1/snapshot?REQUEST=GetSnapshot&TIME=2026-12-30&BBOX=19.50,51.00,29.50,65.00&CRS=EPSG:4326"
    out = charts.globe_on_snapshot(im, url)
    corner = {out.getpixel((560 - 10 - 47 + dx, 10 + 47 + dy)) for dx in range(-30, 31) for dy in range(-30, 31)}
    assert (74, 84, 100) in corner
    assert charts.globe_on_snapshot(im, "https://example.org/x.jpg") is im


def test_a_close_chart_gets_a_closer_globe(land):
    """Under 24 degrees of span the globe zooms in (a cap of the sphere) and the chart's box grows with it."""
    import PIL.Image
    def box_width(span):
        im = PIL.Image.new("RGB", (720, 432), (0, 0, 0))
        charts._inset(im, 24.5, 58.0, span, span * 0.6, charts._land())
        xs = [x for x in range(720 - 10 - 94, 720 - 10) for y in range(10, 10 + 94) if im.getpixel((x, y))[0] > 200 and im.getpixel((x, y))[2] < 120]
        return max(xs) - min(xs) if xs else 0
    assert box_width(7.0) > 12                                       # 7 degrees at zoom 1 would be a 5 px box
    assert 6 <= box_width(1.6) < box_width(7.0)


def test_scale_bar_follows_the_distance_unit(land, monkeypatch):
    """A 100 km bar becomes "60 mi" or "50 nm" when the Units page says so, and the unit is in the cache key."""
    import PIL.ImageDraw
    monkeypatch.setattr(charts, "_UNIT", None)
    monkeypatch.setattr(charts, "read_units", lambda: [1, 1, 1, 2], raising=False)
    import livemap_helper.common as common
    monkeypatch.setattr(common, "read_units", lambda: [1, 1, 1, 2])
    drawn = []
    real = PIL.ImageDraw.ImageDraw.text

    def spy(self, xy, text, *a, **k):
        drawn.append(text)
        return real(self, xy, text, *a, **k)
    monkeypatch.setattr(PIL.ImageDraw.ImageDraw, "text", spy)
    im = PIL.Image.new("RGB", (charts.W, charts.H), charts.SEA)
    charts.scale_bar(PIL.ImageDraw.Draw(im), 40.0, 7.0, charts._font(12), 100)
    assert "50 mi" in drawn                                                 # 100 km = 62 mi; 50 is the nearest round number
    monkeypatch.setattr(charts, "_UNIT", None)
    monkeypatch.setattr(common, "read_units", lambda: [2, 2, 0, 0])
    charts.scale_bar(PIL.ImageDraw.Draw(im), 40.0, 7.0, charts._font(12), 100)
    assert "50 nm" in drawn


def test_nearby_floods_line_follows_the_distance_unit(monkeypatch):
    """The widget's "Nearby" fact says 500 km, 310 mi or 270 nm as the Units page chooses (feed.py builds it the same way)."""
    import livemap_helper.common as common
    for units, want in (([0, 0, 0, 0], "500 km"), ([1, 1, 1, 2], "310 mi"), ([2, 2, 0, 0], "270 nm")):
        monkeypatch.setattr(charts, "_UNIT", None)
        monkeypatch.setattr(common, "read_units", lambda u=units: u)
        unit, km_per = charts._distance_unit()
        assert "%d %s" % (round(500 / km_per, -1), unit) == want
