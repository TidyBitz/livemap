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
_LABELS = None
INK, WATER_INK = (214, 222, 236), (150, 176, 210)
FONTS = ("/usr/share/fonts/dejavu-sans-fonts/DejaVuSans.ttf", "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
         "/usr/share/fonts/dejavu/DejaVuSans.ttf", "/usr/share/fonts/TTF/DejaVuSans.ttf",
         "/usr/share/fonts/google-noto/NotoSans-Regular.ttf", "/usr/share/fonts/truetype/noto/NotoSans-Regular.ttf")
FONTS_ITALIC = ("/usr/share/fonts/dejavu-sans-fonts/DejaVuSans-Oblique.ttf", "/usr/share/fonts/truetype/dejavu/DejaVuSans-Oblique.ttf",
                "/usr/share/fonts/dejavu/DejaVuSans-Oblique.ttf", "/usr/share/fonts/TTF/DejaVuSans-Oblique.ttf")


def placed(it):
    """True when the item has a numeric position; a report without one is listed but cannot be charted."""
    try:
        float(it["lat"]); float(it["lon"])          # noqa: E702
        return True
    except (KeyError, TypeError, ValueError):
        return False


def _font(size, italic=False):
    from PIL import ImageFont
    for f in (FONTS_ITALIC if italic else ()) + FONTS:
        try:
            return ImageFont.truetype(f, size)
        except OSError:
            continue
    return ImageFont.load_default()


def _labels():
    """Country names at Natural Earth's label points, and sea, gulf and strait names at their polygons' centres."""
    global _LABELS
    if _LABELS is not None:
        return _LABELS
    out = {"country": [], "water": []}
    for name in ("ne_50m_admin_0_countries", "ne_110m_admin_0_countries"):
        f = BORDERS / (name + ".geojson")
        if not f.exists():
            continue
        try:
            for feat in json.loads(f.read_text(encoding="utf-8")).get("features", []):
                pr = feat.get("properties") or {}
                if pr.get("LABEL_X") is not None and pr.get("LABEL_Y") is not None:
                    out["country"].append((float(pr["LABEL_Y"]), float(pr["LABEL_X"]), str(pr.get("NAME_EN") or pr.get("NAME") or ""), int(pr.get("LABELRANK") or 5)))
        except (OSError, ValueError):
            pass
        break
    f = BORDERS / "ne_50m_geography_marine_polys.geojson"
    if f.exists():
        try:
            for feat in json.loads(f.read_text(encoding="utf-8")).get("features", []):
                pr = feat.get("properties") or {}
                g = feat.get("geometry") or {}
                polys = g.get("coordinates", []) if g.get("type") == "MultiPolygon" else [g.get("coordinates", [])] if g.get("type") == "Polygon" else []
                pts = [p for poly in polys for p in (poly[0] if poly else [])]
                nm = str(pr.get("name") or pr.get("NAME") or "")
                if pts and nm:
                    out["water"].append((sum(p[1] for p in pts) / len(pts), sum(p[0] for p in pts) / len(pts), nm, int(pr.get("scalerank") or 5)))
        except (OSError, ValueError):
            pass
    _LABELS = out
    return out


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
            pr = feat.get("properties") or {}
            nm = str(pr.get("NAME_EN") or pr.get("NAME") or "")
            for poly in polys:
                if poly:
                    rings.append((nm, poly[0]))                     # the outer ring; islands' lakes are below this scale
        break
    _LAND = rings
    return rings


TEXT_SCALE = (0.88, 1.0, 1.18, 1.36)        # the widget's Text size steps (compact, normal, large, larger)


def maritime_chart(it, neighbours, days, text=2):
    """Draw (or reuse) the chart for incident `it` with `neighbours` (the other incidents of the window) as dots.
    Returns the PNG's path, or None without Pillow or land data."""
    try:
        from PIL import Image, ImageDraw
    except ImportError:
        return None
    land = _land()
    if not land:
        return None
    if not placed(it):
        return None                                                  # a report with no position (some UKMTO advisories) has no chart
    lat0, lon0 = float(it["lat"]), float(it["lon"])
    others = [(float(n["lat"]), float(n["lon"]), int(n.get("level") or 1)) for n in neighbours
              if n is not it and placed(n) and abs(float(n["lat"]) - lat0) < SPAN_LAT and abs((float(n["lon"]) - lon0 + 180) % 360 - 180) < SPAN_LON]
    k = TEXT_SCALE[max(0, min(3, int(text)))]
    key = hashlib.sha1(json.dumps([it["id"], days, sorted(others), k], sort_keys=True).encode()).hexdigest()[:12]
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
    visible = {}                                                     # country -> the points of it inside the frame (for a label when its own label point is off the chart)
    for name, ring in land:
        if not any(south <= p[1] <= north and west <= ((p[0] - lon0 + 180) % 360 - 180) + lon0 <= east for p in ring[::max(1, len(ring) // 200)]):
            continue
        pts = [xy(p[1], p[0]) for p in ring]
        if len(pts) >= 3:
            d.polygon(pts, fill=LAND, outline=COAST)
            inside_pts = [q for q in pts if 0 <= q[0] <= W and 0 <= q[1] <= H]
            if name and len(inside_pts) >= 4:
                visible.setdefault(name, []).extend(inside_pts)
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
    # names: countries at their label points, waters at their centres; the small ones only when the chart has room
    labels = _labels()
    font_c, font_w = _font(round(15 * k)), _font(round(13 * k), italic=True)
    inside = lambda lat, lon: abs(lat - lat0) < SPAN_LAT / 2 * 0.92 and abs((lon - lon0 + 180) % 360 - 180) < SPAN_LON / 2 * 0.92   # noqa: E731
    boxes = []
    def place(x, y, text, font, fill):
        box = d.textbbox((x, y), text, font=font, anchor="mm")
        if any(not (box[2] < b[0] or b[2] < box[0] or box[3] < b[1] or b[3] < box[1]) for b in boxes):
            return
        if box[0] < 2 or box[2] > W - 2 or box[1] < 2 or box[3] > H - 40:
            return
        d.text((x, y), text, font=font, fill=fill, anchor="mm", stroke_width=2, stroke_fill=SEA)
        boxes.append(box)
    named = set()
    for lat, lon, name, rank in sorted(labels["country"], key=lambda r: r[3]):
        if inside(lat, lon):
            x, y = xy(lat, lon)
            place(x, y, name.upper(), font_c, INK)
            named.add(name)
    for name, pts in visible.items():                                 # a country mostly off the chart: its name on the part that is on it
        if name in named or len(pts) < 6:
            continue
        cx, cy = sum(q[0] for q in pts) / len(pts), sum(q[1] for q in pts) / len(pts)
        place(cx, cy, name.upper(), font_c, INK)
    for lat, lon, name, rank in sorted(labels["water"], key=lambda r: r[3]):
        if inside(lat, lon):
            x, y = xy(lat, lon)
            place(x, y, name, font_w, WATER_INK)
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
    small = _font(round(12 * k))
    d.line([(16, H - 18), (16 + nm100, H - 18)], fill=INK, width=2)
    d.text((16, H - 34), "100 nm", fill=INK, font=small)
    # the key: what the colours mean, and how many are on the chart
    x = W - 16
    for level, word in ((1, "suspicious"), (2, "attack, boarding"), (3, "hijack, kidnap")):
        tw = d.textlength(word, font=small)
        x -= tw
        d.text((x, H - 22), word, fill=INK, font=small, anchor="lm")
        x -= 14
        d.ellipse([x - 5, H - 27, x + 5, H - 17], fill=TONE[level])
        x -= 16
    d.text((W - 16, H - 42), "%d other%s in the last %d days" % (len(others), "" if len(others) == 1 else "s", days), fill=INK, font=small, anchor="rm")
    img.save(out, "PNG")
    # keep the folder from growing: the oldest maritime charts beyond sixty go
    charts = sorted(PICTURES.glob("maritime-*.png"), key=lambda p: p.stat().st_mtime)
    for old in charts[:-60]:
        old.unlink(missing_ok=True)
    return out
