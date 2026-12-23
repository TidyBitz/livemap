"""Small locator charts for the widget's bubbles, drawn by the helper with Pillow from data already on disk.

The maritime one: the reports leave the ships out on purpose (the crews), so there is no photograph to show;
what there is, is the pattern - 29 attacks in a week string through one strait. The chart shows the coast around
the incident (Natural Earth's countries, from the borders download), the incident as a bright pin, and every
other incident of the same window - the map's own "last N days" setting, so the bubble never shows a dot the map
does not - as a faint dot in its own colour. Cached under pictures/ by incident and by the set of neighbours.
"""
import hashlib
import json

from .common import BORDERS, DATA

PICTURES = DATA / "pictures"
W, H = 720, 432                                                     # 5:3; the bubble scales it
SPAN_LON, SPAN_LAT = 14.0, 8.4                                      # degrees across the chart
SEA, LAND, COAST, GRID = (10, 20, 40), (44, 52, 64), (92, 104, 124), (26, 38, 60)
TONE = {3: (255, 59, 59), 2: (255, 140, 0), 1: (255, 210, 63)}      # hijack and worse, attack, information - the map's own colours
_LAND = None


def _land():
    """Country rings (lon, lat lists), from the 50 m file when it is there, else the 110 m one; [] without either."""
    global _LAND
    if _LAND is not None:
        return _LAND
    rings = []
    for name in ("ne_50m_admin_0_countries", "ne_110m_admin_0_countries"):
        f = BORDERS / (name + ".geojson")
        if not f.exists():
            continue
        try:
            doc = json.loads(f.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        for feat in doc.get("features", []):
            g = feat.get("geometry") or {}
            polys = g.get("coordinates", []) if g.get("type") == "MultiPolygon" else [g.get("coordinates", [])] if g.get("type") == "Polygon" else []
            for poly in polys:
                if poly:
                    rings.append(poly[0])                           # the outer ring; islands' lakes are below this scale
        break
    _LAND = rings
    return rings


def maritime_chart(it, neighbours, days):
    """Draw (or reuse) the chart for incident `it` with `neighbours` (the other incidents of the window) as dots.
    Returns the PNG's path, or None without Pillow or land data."""
    try:
        from PIL import Image, ImageDraw
    except ImportError:
        return None
    land = _land()
    if not land:
        return None
    lat0, lon0 = float(it["lat"]), float(it["lon"])
    others = [(float(n["lat"]), float(n["lon"]), int(n.get("level") or 1)) for n in neighbours
              if n is not it and abs(float(n["lat"]) - lat0) < SPAN_LAT and abs((float(n["lon"]) - lon0 + 180) % 360 - 180) < SPAN_LON]
    key = hashlib.sha1(json.dumps([it["id"], days, sorted(others)], sort_keys=True).encode()).hexdigest()[:12]
    PICTURES.mkdir(parents=True, exist_ok=True)
    out = PICTURES / ("maritime-%s.png" % key)
    if out.exists():
        return out

    def xy(lat, lon):
        dlon = (lon - lon0 + 180) % 360 - 180
        return (W / 2 + dlon / SPAN_LON * W, H / 2 - (lat - lat0) / SPAN_LAT * H)

    img = Image.new("RGB", (W, H), SEA)
    d = ImageDraw.Draw(img)
    west, east, south, north = lon0 - SPAN_LON / 2 - 1, lon0 + SPAN_LON / 2 + 1, lat0 - SPAN_LAT / 2 - 1, lat0 + SPAN_LAT / 2 + 1
    for ring in land:
        if not any(south <= p[1] <= north and west <= ((p[0] - lon0 + 180) % 360 - 180) + lon0 <= east for p in ring[::max(1, len(ring) // 200)]):
            continue
        pts = [xy(p[1], p[0]) for p in ring]
        if len(pts) >= 3:
            d.polygon(pts, fill=LAND, outline=COAST)
    # a graticule every two degrees, faint
    import math
    for lon in range(int(math.floor(lon0 - SPAN_LON / 2)), int(math.ceil(lon0 + SPAN_LON / 2)) + 1):
        if lon % 2 == 0:
            x = xy(lat0, lon)[0]
            d.line([(x, 0), (x, H)], fill=GRID, width=1)
    for lat in range(int(math.floor(lat0 - SPAN_LAT / 2)), int(math.ceil(lat0 + SPAN_LAT / 2)) + 1):
        if lat % 2 == 0:
            y = xy(lat, lon0)[1]
            d.line([(0, y), (W, y)], fill=GRID, width=1)
    # the week's other incidents: faint dots in the map's colours
    for lat, lon, level in others:
        x, y = xy(lat, lon)
        tone = TONE.get(level, TONE[1])
        soft = tuple(int(c * 0.55 + s * 0.45) for c, s in zip(tone, SEA))
        d.ellipse([x - 5, y - 5, x + 5, y + 5], fill=soft, outline=tone)
    # this one: a ring and a bright pin
    x, y = xy(lat0, lon0)
    tone = TONE.get(int(it.get("level") or 1), TONE[1])
    d.ellipse([x - 16, y - 16, x + 16, y + 16], outline=tone, width=2)
    d.ellipse([x - 7, y - 7, x + 7, y + 7], fill=tone, outline=(255, 255, 255))
    # a scale bar: 100 nautical miles at this latitude
    nm100 = 100 / 60 / max(0.2, math.cos(math.radians(lat0))) / SPAN_LON * W
    d.line([(16, H - 18), (16 + nm100, H - 18)], fill=(200, 210, 230), width=2)
    d.text((16, H - 34), "100 nm", fill=(200, 210, 230))
    d.text((W - 150, H - 34), "%d other%s, %d days" % (len(others), "" if len(others) == 1 else "s", days), fill=(200, 210, 230))
    img.save(out, "PNG")
    # keep the folder from growing: the oldest maritime charts beyond sixty go
    charts = sorted(PICTURES.glob("maritime-*.png"), key=lambda p: p.stat().st_mtime)
    for old in charts[:-60]:
        old.unlink(missing_ok=True)
    return out
