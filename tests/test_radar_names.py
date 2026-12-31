"""The radar's name overlay: one name per state or province, however many label points Natural Earth gives it."""
import json

import pytest

from livemap_helper import radar

PIL = pytest.importorskip("PIL")


def test_a_state_is_named_once(data_dir, monkeypatch):
    borders = data_dir / "borders"
    borders.mkdir()
    monkeypatch.setattr(radar, "BORDERS", borders)
    pts = [{"type": "Feature", "properties": {"name": "Washington", "admin": "United States of America", "scalerank": 2},
            "geometry": {"type": "Point", "coordinates": [-122.0 + i * 0.4, 47.0 + (i % 3) * 0.3]}} for i in range(6)]
    pts.append({"type": "Feature", "properties": {"name": "Oregon", "admin": "United States of America", "scalerank": 2},
                "geometry": {"type": "Point", "coordinates": [-121.0, 44.5]}})
    (borders / "ne_10m_admin_1_label_points.geojson").write_text(json.dumps({"type": "FeatureCollection", "features": pts}))
    (borders / "ne_10m_populated_places_simple.geojson").write_text(json.dumps({"type": "FeatureCollection", "features": []}))
    drawn = []
    real = PIL.ImageDraw.ImageDraw.text

    def spy(self, xy, text, *a, **k):
        drawn.append(text)
        return real(self, xy, text, *a, **k)
    monkeypatch.setattr(PIL.ImageDraw.ImageDraw, "text", spy)
    radar._names(-125.0, 42.0, -117.0, 50.0, 512)
    assert drawn.count("WASHINGTON") == 1 and drawn.count("OREGON") == 1
