"""Small locator charts for the widget's bubbles, drawn by the helper with Pillow from data already on disk.

The maritime one: the reports leave the ships out on purpose (the crews), so there is no photograph to show;
what there is, is the pattern - 29 attacks in a week string through one strait. The chart shows the coast around
the incident (Natural Earth's countries, from the borders download), the incident as a bright pin, and every
other incident of the same window - the map's own "last N days" setting, so the bubble never shows a dot the map
does not - as a faint dot in its own colour. Cached under pictures/ by incident and by the set of neighbours.
"""
import hashlib
import json
import math
import os
import re
import time

from .common import clock, BORDERS, DATA, write_json

PICTURES = DATA / "pictures"
W, H = 720, 432                                                     # 5:3; the bubble scales it
CHART_V = 16                                                         # part of every cache key: a new drawing routine redraws, an install shows at once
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


_DETAIL = None


def _detail():
    """For close windows: state and province lines, their names, and towns with their population (Natural Earth,
    from the borders download; whichever files are there)."""
    global _DETAIL
    if _DETAIL is not None:
        return _DETAIL
    out = {"state_lines": [], "state_names": [], "towns": [], "roads": []}
    try:
        for feat in json.loads((BORDERS / "ne_10m_roads_major.geojson").read_text(encoding="utf-8")).get("features", []):
            pr, g = feat.get("properties") or {}, feat.get("geometry") or {}
            major = pr.get("type") in ("Major Highway", "Beltway") or pr.get("expressway") == 1
            for part in g.get("coordinates", []) if g.get("type") == "MultiLineString" else []:
                if len(part) >= 2:
                    out["roads"].append((major, part, str(pr.get("label") or "").strip()))
    except (OSError, ValueError):
        pass
    try:
        for feat in json.loads((BORDERS / "ne_50m_admin_1_states_provinces_lines.geojson").read_text(encoding="utf-8")).get("features", []):
            g = feat.get("geometry") or {}
            parts = g.get("coordinates", []) if g.get("type") == "MultiLineString" else [g.get("coordinates", [])] if g.get("type") == "LineString" else []
            out["state_lines"].extend(part for part in parts if len(part) >= 2)
    except (OSError, ValueError):
        pass
    try:
        for feat in json.loads((BORDERS / "ne_10m_admin_1_label_points.geojson").read_text(encoding="utf-8")).get("features", []):
            pr, g = feat.get("properties") or {}, feat.get("geometry") or {}
            if g.get("type") == "Point" and pr.get("name") and "(" not in pr["name"] and not re.match(r"^[A-Z]{2,3}-\d", pr["name"]):   # not "GUM-00 (GUAM AGGREGATION)"
                out["state_names"].append((float(g["coordinates"][1]), float(g["coordinates"][0]), str(pr["name"]), int(pr.get("scalerank") or 10)))
    except (OSError, ValueError):
        pass
    try:
        for feat in json.loads((BORDERS / "ne_10m_populated_places_simple.geojson").read_text(encoding="utf-8")).get("features", []):
            pr, g = feat.get("properties") or {}, feat.get("geometry") or {}
            if g.get("type") == "Point" and pr.get("name"):
                out["towns"].append((float(g["coordinates"][1]), float(g["coordinates"][0]), str(pr["name"]), float(pr.get("pop_max") or 0)))
    except (OSError, ValueError):
        pass
    _DETAIL = out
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


_FLAT = None


def _flat_land(land):
    """A 1440 x 720 px equirectangular mask for the globe to sample: 255 land, 192 a country border, 128 a state
    or province line (where the borders download has them), 0 sea. Drawn once from the chart's own rings."""
    global _FLAT
    if _FLAT is None:
        from PIL import Image, ImageDraw
        img = Image.new("L", (1440, 720), 0)
        d = ImageDraw.Draw(img)
        for _name, ring in land:
            pts = [((p[0] + 180) * 4, (90 - p[1]) * 4) for p in ring[::max(1, len(ring) // 600)]]
            if len(pts) >= 3:
                d.polygon(pts, fill=255)
        for part in _detail()["state_lines"]:
            d.line([((p[0] + 180) * 4, (90 - p[1]) * 4) for p in part], fill=128, width=2)
        for _name, ring in land:                                    # country borders over the state lines, stronger
            pts = [((p[0] + 180) * 4, (90 - p[1]) * 4) for p in ring[::max(1, len(ring) // 600)]]
            if len(pts) >= 3:
                d.line(pts + pts[:1], fill=192, width=2)
        _FLAT = img.load(), img
    return _FLAT[0]


def _inset(img, lat0, lon0, span_lon, span_lat, land, corner="tr"):
    """A little globe in a corner, turned to face the chart, with a box where the chart sits - so a reader who does
    not know the Bab el-Mandeb from the Bosporus is oriented at a glance. A close chart (a county's flood, a
    stadium's airspace) gets a closer globe: the disc shows a cap of the sphere rather than the whole hemisphere,
    with state and province lines, so the state can be told. Drawn from the chart's own country rings (an
    orthographic view sampled from a flat mask), so nothing is fetched; a few milliseconds. On every chart: the
    top-right corner is the one each of them leaves empty."""
    from PIL import Image, ImageDraw
    r = 45
    pad = 10
    size = 2 * r + 4
    # zoom 1: the whole hemisphere; up to 3.5: a cap of ~25 degrees round the chart (a wide chart stays at 1)
    zoom = 1.0 if span_lon >= 24 else max(1.0, min(3.5, 24.0 / span_lon))
    mask = _flat_land(land)
    layer = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    px = layer.load()
    la0, lo0 = math.radians(lat0), math.radians(lon0)
    sin0, cos0 = math.sin(la0), math.cos(la0)
    cx = cy = size / 2
    sea, ground, line, border = SEA + (235,), (74, 84, 100, 255), (100, 110, 128, 255), (150, 162, 184, 255)
    for j in range(size):
        for i in range(size):
            x, y = (i + 0.5 - cx) / r, (cy - j - 0.5) / r
            if x * x + y * y > 1:
                continue
            x, y = x / zoom, y / zoom
            z = math.sqrt(1 - x * x - y * y)                           # the inverse orthographic projection
            lat = math.asin(z * sin0 + y * cos0)
            lon = lo0 + math.atan2(x, z * cos0 - y * sin0)
            u = int(((math.degrees(lon) + 180) % 360) * 4)
            v = min(719, max(0, int((90 - math.degrees(lat)) * 4)))
            m = mask[u, v]
            px[i, j] = ground if m == 255 else border if m == 192 and zoom > 1 else line if m == 128 and zoom > 1 else ground if m else sea
    d = ImageDraw.Draw(layer)
    d.ellipse([cx - r - 0.5, cy - r - 0.5, cx + r + 0.5, cy + r + 0.5], outline=COAST + (255,), width=1)

    def fwd(lat, lon):                                               # the chart frame onto the globe (None on the far side)
        la, lo = math.radians(lat), math.radians(lon)
        c = sin0 * math.sin(la) + cos0 * math.cos(la) * math.cos(lo - lo0)
        if c < 0.05:
            return None
        return (cx + r * zoom * math.cos(la) * math.sin(lo - lo0), cy - r * zoom * (cos0 * math.sin(la) - sin0 * math.cos(la) * math.cos(lo - lo0)))
    half_w, half_h = span_lon / 2, span_lat / 2
    corners = [(lat0 + half_h, lon0 - half_w), (lat0 + half_h, lon0 + half_w), (lat0 - half_h, lon0 + half_w), (lat0 - half_h, lon0 - half_w)]
    pts = [fwd(la, lo) for la, lo in corners]
    if all(pts):
        box = [min(q[0] for q in pts), min(q[1] for q in pts), max(q[0] for q in pts), max(q[1] for q in pts)]
        if box[2] - box[0] < 6:
            box[0], box[2] = (box[0] + box[2]) / 2 - 3, (box[0] + box[2]) / 2 + 3
        if box[3] - box[1] < 6:
            box[1], box[3] = (box[1] + box[3]) / 2 - 3, (box[1] + box[3]) / 2 + 3
        d.rectangle(box, outline=TONE[1] + (255,), width=1)
    x = img.width - pad - size if corner == "tr" else pad
    img.paste(layer, (x, pad), layer)


def globe_on_snapshot(im, url):
    """The globe inset on a Worldview satellite crop (the most disorienting picture in the app: mountains or open
    sea with nothing named), placed from the BBOX in its URL. Returns the image (RGB) or the one given."""
    m = re.search(r"BBOX=(-?[\d.]+),(-?[\d.]+),(-?[\d.]+),(-?[\d.]+)", url)
    land = _land()
    if not m or not land:
        return im
    s_, w, n, e = (float(v) for v in m.groups())
    im = im.convert("RGB")
    _inset(im, (s_ + n) / 2, (w + e) / 2, e - w, n - s_, land)
    return im


def _base(lat0, lon0, span_lon, span_lat, k, land, water_names=True, detail=True):
    """The chart under every event picture: sea, land, a faint graticule, country and water names.
    Returns (img, draw, xy) with xy(lat, lon) -> pixel."""
    from PIL import Image, ImageDraw
    SPAN_LON, SPAN_LAT = span_lon, span_lat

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
    # a graticule, faint: every two degrees on a wide chart, one on a region, half on a close one
    step = 2 if SPAN_LON >= 7 else 1 if SPAN_LON >= 3 else 0.5
    g = lon0 - SPAN_LON / 2
    g = math.floor(g / step) * step
    while g <= lon0 + SPAN_LON / 2:
        x = xy(lat0, g)[0]
        d.line([(x, 0), (x, H)], fill=GRID, width=1)
        g += step
    g = math.floor((lat0 - SPAN_LAT / 2) / step) * step
    while g <= lat0 + SPAN_LAT / 2:
        y = xy(g, lon0)[1]
        d.line([(0, y), (W, y)], fill=GRID, width=1)
        g += step
    if SPAN_LON < 10 and detail:                                       # close in: state lines and the major roads, so a region reads as a region
        det = _detail()
        near = lambda line: any(abs(p[1] - lat0) < SPAN_LAT and abs((p[0] - lon0 + 180) % 360 - 180) < SPAN_LON for p in line[::max(1, len(line) // 30)])   # noqa: E731
        for line in det["state_lines"]:
            if near(line):
                d.line([xy(p[1], p[0]) for p in line], fill=COAST, width=1)
        for major, line, _num in det["roads"]:
            if (major or SPAN_LON < 4) and near(line):
                d.line([xy(p[1], p[0]) for p in line], fill=ROAD if major else ROAD_MINOR, width=2 if major else 1)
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
        if name in named or len(pts) < 6 or SPAN_LON < 10:               # (not close in: the state names say where this is)
            continue
        cx, cy = sum(q[0] for q in pts) / len(pts), sum(q[1] for q in pts) / len(pts)
        place(cx, cy, name.upper(), font_c, INK)
    for lat, lon, name, rank in sorted(labels["water"], key=lambda r: r[3]):
        if inside(lat, lon):
            x, y = xy(lat, lon)
            place(x, y, name, font_w, WATER_INK)
    if SPAN_LON < 10 and detail:                                       # close in: state names and the largest towns in view
        font_s, font_t = _font(round(12 * k)), _font(round(12 * k))
        det = _detail()
        seen_states = set()
        # state and province names: the big ones only (Natural Earth ranks US states 2, Argentine provinces 3, Mexican
        # states 4; Surinamese districts and Uruguayan departments 6 - those crowded the coast), one name per state
        # at the label point nearest the centre, and no more than six, so towns and water keep their room
        for lat, lon, name, rank in sorted(det["state_names"], key=lambda t: (t[0] - lat0) ** 2 + (t[1] - lon0) ** 2):
            if rank > 4 or not inside(lat, lon) or name in seen_states:
                continue
            seen_states.add(name)
            x, y = xy(lat, lon)
            place(x, y, name.upper(), font_s, (170, 182, 200))
            if len(seen_states) >= 6:
                break
        # highway numbers, close in only: one small plate per numbered major highway, where its run on the chart is
        # longest; dropped when it would sit on another label. Natural Earth's numbers are bare ("5", "101") and
        # patchy outside the US, so a chart may show a few or none.
        if SPAN_LON < 4:
            font_r = _font(round(11 * k))
            seen_num, runs = set(), {}
            for major, line, num in det["roads"]:
                if not (major and num) or num in seen_num:
                    continue
                pts = [xy(p[1], p[0]) for p in line]
                run = [q for q in pts if 10 <= q[0] <= W - 10 and 10 <= q[1] <= H - 50]
                if len(run) >= 2 and len(run) > len(runs.get(num, ())):
                    runs[num] = run
            for num, run in sorted(runs.items(), key=lambda kv: -len(kv[1]))[:8]:
                mx, my = run[len(run) // 2]
                tw = d.textlength(num, font=font_r)
                box = (mx - tw / 2 - 4, my - 8 * k, mx + tw / 2 + 4, my + 8 * k)
                if any(not (box[2] < b[0] or b[2] < box[0] or box[3] < b[1] or b[3] < box[1]) for b in boxes):
                    continue
                d.rounded_rectangle(box, radius=3, fill=(52, 58, 70), outline=ROAD)
                d.text((mx, my), num, font=font_r, fill=INK, anchor="mm")
                boxes.append(box)
                seen_num.add(num)
        towns = sorted((t for t in det["towns"] if inside(t[0], t[1])), key=lambda t: -t[3])[:10]
        for lat, lon, name, _pop in towns:
            x, y = xy(lat, lon)
            d.ellipse([x - 2.5, y - 2.5, x + 2.5, y + 2.5], fill=INK)
            box = d.textbbox((x + 6, y), name, font=font_t, anchor="lm")
            if not any(not (box[2] < b[0] or b[2] < box[0] or box[3] < b[1] or b[3] < box[1]) for b in boxes) and box[2] < W - 2 and box[3] < H - 40:
                d.text((x + 6, y), name, font=font_t, fill=INK, anchor="lm", stroke_width=2, stroke_fill=SEA)
                boxes.append(box)
    return img, d, xy


def maritime_chart(it, neighbours, days, text=2):
    """Draw (or reuse) the chart for incident `it` with `neighbours` (the other incidents of the window) as dots.
    Returns the PNG's path, or None without Pillow or land data."""
    try:
        import PIL  # noqa: F401
    except ImportError:
        return None
    land = _land()
    if not land:
        return None
    if not placed(it):
        return None                                                  # a report with no position (some UKMTO advisories) has no chart
    lat0, lon0 = float(it["lat"]), float(it["lon"])
    now = time.time()
    # the neighbours fade with age: yesterday's bright, last week's faint, so the chart shows where the trouble is moving
    others = [(float(n["lat"]), float(n["lon"]), int(n.get("level") or 1), min(days, max(0, int((now - float(n.get("when") or now)) // 86400)))) for n in neighbours
              if n is not it and placed(n) and abs(float(n["lat"]) - lat0) < SPAN_LAT and abs((float(n["lon"]) - lon0 + 180) % 360 - 180) < SPAN_LON]
    k = TEXT_SCALE[max(0, min(3, int(text)))]
    key = hashlib.sha1(json.dumps([CHART_V, _distance_unit()[0], it["id"], days, sorted(others), k], sort_keys=True).encode()).hexdigest()[:12]
    PICTURES.mkdir(parents=True, exist_ok=True)
    out = PICTURES / ("maritime-%s.png" % key)
    if out.exists():
        return out


    img, d, xy = _base(lat0, lon0, SPAN_LON, SPAN_LAT, k, land)
    # the week's other incidents: faint dots in the map's colours
    for lat, lon, level, age in sorted(others, key=lambda o: -o[3]):      # oldest first, so a fresh dot lies on top
        x, y = xy(lat, lon)
        tone = TONE.get(level, TONE[1])
        keep = 0.85 - 0.6 * age / max(1, days)                           # today 85 % of the colour, the window's end 25 %
        soft = tuple(int(c * keep + s * (1 - keep)) for c, s in zip(tone, SEA))
        edge = tuple(int(c * (keep + 0.15) + s * (0.85 - keep)) for c, s in zip(tone, SEA))
        d.ellipse([x - 5, y - 5, x + 5, y + 5], fill=soft, outline=edge)
    # this one: a ring and a bright pin
    x, y = xy(lat0, lon0)
    tone = TONE.get(int(it.get("level") or 1), TONE[1])
    d.ellipse([x - 16, y - 16, x + 16, y + 16], outline=tone, width=2)
    d.ellipse([x - 7, y - 7, x + 7, y + 7], fill=tone, outline=(255, 255, 255))
    # a scale bar: 100 nautical miles at this latitude
    small = _font(round(12 * k))
    scale_bar(d, lat0, SPAN_LON, small, 185)                           # 100 nm, or its nearest round number in the chosen unit
    # the key: what the colours mean, and how many are on the chart
    x = W - 16
    for level, word in ((1, "suspicious"), (2, "attack, boarding"), (3, "hijack, kidnap")):
        tw = d.textlength(word, font=small)
        x -= tw
        d.text((x, H - 22), word, fill=INK, font=small, anchor="lm")
        x -= 14
        d.ellipse([x - 5, H - 27, x + 5, H - 17], fill=TONE[level])
        x -= 16
    d.text((W - 16, H - 42), "%d other%s in the last %d days, fading with age" % (len(others), "" if len(others) == 1 else "s", days), fill=INK, font=small, anchor="rm")
    _inset(img, lat0, lon0, SPAN_LON, SPAN_LAT, land)
    tmp = out.with_name(out.name + ".%d.part" % os.getpid())      # whole or not at all, and the other feed's write cannot collide
    img.save(tmp, "PNG")
    os.replace(tmp, out)
    _prune("maritime-")
    return out


_UNIT = None


def _distance_unit():
    """The wallpaper's distance unit (Units page): ("km", 1.0), ("mi", 1.609344) or ("nm", 1.852) km per unit."""
    global _UNIT
    if _UNIT is None:
        from .common import read_units
        u = read_units()[0] if read_units() else 0
        _UNIT = ("mi", 1.609344) if u == 1 else ("nm", 1.852) if u == 2 else ("km", 1.0)
    return _UNIT


def scale_bar(d, lat0, span_lon, font, km_wanted):
    """A scale bar bottom-left, in the wallpaper's distance unit: the round number of units nearest the length
    wanted (given in km), so a 100 km bar becomes "60 mi" or "50 nm"."""
    unit, km_per = _distance_unit()
    steps = (1, 2, 5, 10, 20, 50, 100, 200, 500, 1000)
    n = min(steps, key=lambda v: abs(v * km_per - km_wanted))
    px = n * km_per / 1.852 / 60.0 / span_lon * W * math.cos(math.radians(lat0))
    d.line([(16, H - 18), (16 + px, H - 18)], fill=INK, width=2)
    d.text((16, H - 34), "%d %s" % (n, unit), fill=INK, font=font)


def _prune(prefix, keep=60):
    """Keep the folder from growing: the oldest charts of a kind beyond `keep` go, with their side notes. Two feeds
    run at once (the list and the past list) and both prune, so a file the other one has just removed is no error."""
    aged = []
    for f in PICTURES.glob(prefix + "*.png"):
        try:
            aged.append((f.stat().st_mtime, f))
        except OSError:
            pass
    for _t, old in sorted(aged)[:-keep]:
        try:
            old.unlink(missing_ok=True)
            old.with_suffix(".json").unlink(missing_ok=True)
        except OSError:
            pass


# ---- floods ------------------------------------------------------------------------------------------------------

FLOOD_SPAN_LON, FLOOD_SPAN_LAT = 7.0, 4.2                            # the widest flood window: a river basin, not a sea
FLOOD_SPAN_MIN = 1.6                                                 # the closest: a county's river reach


def flood_span(it):
    """The chart's width in degrees for this flood: two and a half times its area's extent, within the limits,
    so a county warning is seen as a shape and a basin-wide one as a region."""
    rings = [pairs(r) for r in (it.get("area") or [])]
    pts = [p for r in rings for p in r]
    if not pts:
        return FLOOD_SPAN_MIN * 2
    lon0 = float(it["lon"])
    lons = [((p[0] - lon0 + 180) % 360 - 180) for p in pts]
    lats = [p[1] for p in pts]
    extent = max(max(lons) - min(lons), (max(lats) - min(lats)) / 0.6, 0.2)
    return max(FLOOD_SPAN_MIN, min(FLOOD_SPAN_LON, 2.5 * extent))
# the map's own flood colours: red and orange for the warnings in the alert colours, the map's default flood blue
# for the watch tier ("green" in the sources' own words - GDACS's seasonal high water, a watch or advisory)
FLOOD_TONE = {"red": (255, 59, 59), "orange": (255, 140, 0), "green": (74, 163, 255)}   # #4aa3ff: the map's default FloodColor
FLOOD_RANK = {"green": 0, "orange": 1, "red": 2}
FLOOD_WORD = {"red": "severe", "orange": "warning", "green": "watch"}
RIVER, LAKE = (70, 120, 170), (30, 60, 95)
ROAD, ROAD_MINOR = (150, 140, 120), (100, 96, 88)                   # warm greys: a highway reads against the blue-grey land without shouting
RADAR_ALPHA = 0.42
RADAR_ZOOM = 5
_RIVERS = None


def pairs(ring):
    """A ring as [(lon, lat), ...] whether it came flat ([lon, lat, lon, lat, ...], the wallpaper's format) or as pairs."""
    if ring and not isinstance(ring[0], (list, tuple)):
        return [(float(ring[i]), float(ring[i + 1])) for i in range(0, len(ring) - 1, 2)]
    return [(float(p[0]), float(p[1])) for p in ring]


def _rivers():
    """Natural Earth's rivers and lakes (the border download), as (name, [(lon, lat)...]) lines and lake rings."""
    global _RIVERS
    if _RIVERS is not None:
        return _RIVERS
    lines, lakes = [], []
    rivers = "ne_10m_rivers_lake_centerlines" if (BORDERS / "ne_10m_rivers_lake_centerlines.geojson").exists() else "ne_50m_rivers_lake_centerlines"
    try:
        for feat in json.loads((BORDERS / (rivers + ".geojson")).read_text(encoding="utf-8")).get("features", []):
            g = feat.get("geometry") or {}
            parts = g.get("coordinates", []) if g.get("type") == "MultiLineString" else [g.get("coordinates", [])] if g.get("type") == "LineString" else []
            for part in parts:
                if len(part) >= 2:
                    lines.append((str((feat.get("properties") or {}).get("name") or ""), part))
    except (OSError, ValueError):
        pass
    try:
        for feat in json.loads((BORDERS / "ne_50m_lakes.geojson").read_text(encoding="utf-8")).get("features", []):
            g = feat.get("geometry") or {}
            polys = g.get("coordinates", []) if g.get("type") == "MultiPolygon" else [g.get("coordinates", [])] if g.get("type") == "Polygon" else []
            for poly in polys:
                if poly:
                    lakes.append(poly[0])
    except (OSError, ValueError):
        pass
    _RIVERS = (lines, lakes)
    return _RIVERS


def _radar_layer(lat0, lon0, frame, xy, span_lon=FLOOD_SPAN_LON, span_lat=FLOOD_SPAN_LAT):
    """RainViewer's composite for the chart's window, as an RGBA layer in the chart's own projection (the tiles are
    Mercator; each chart row is resampled from the tile row it falls on). Returns (layer, echoes) or (None, 0)."""
    from PIL import Image
    import io
    from . import radar
    when, path = frame
    index = radar.read_index()
    host = str(index.get("host") or "https://tilecache.rainviewer.com")
    FLOOD_SPAN_LON, FLOOD_SPAN_LAT = span_lon, span_lat
    z = RADAR_ZOOM if span_lon >= 5 else RADAR_ZOOM + 1 if span_lon >= 2.5 else RADAR_ZOOM + 2   # about the chart's own resolution
    n = 2 ** z
    xw, yn = radar.tile_of(lat0 + FLOOD_SPAN_LAT / 2, lon0 - FLOOD_SPAN_LON / 2, z)
    xe, ys = radar.tile_of(lat0 - FLOOD_SPAN_LAT / 2, lon0 + FLOOD_SPAN_LON / 2, z)
    tx0, tx1, ty0, ty1 = int(math.floor(xw)), int(math.floor(xe)), max(0, int(math.floor(yn))), min(n - 1, int(math.floor(ys)))
    cols = list(range(tx0, tx1 + 1))
    if len(cols) * (ty1 - ty0 + 1) > 12:
        return None, 0                                                # a window at a pole would want too many tiles
    mosaic = Image.new("RGBA", (len(cols) * radar.TILE_SIZE, (ty1 - ty0 + 1) * radar.TILE_SIZE), (0, 0, 0, 0))
    from concurrent.futures import ThreadPoolExecutor
    wanted = [(cx, ty) for ty in range(ty0, ty1 + 1) for cx in cols]
    with ThreadPoolExecutor(max_workers=6) as pool:
        bodies = list(pool.map(lambda w: radar.fetch_tile(host, path, z, w[0] % n, w[1]), wanted))
    for (cx, ty), body in zip(wanted, bodies):
        mosaic.paste(Image.open(io.BytesIO(body)).convert("RGBA"), ((cx - tx0) * radar.TILE_SIZE, (ty - ty0) * radar.TILE_SIZE))
    echoes = sum(1 for a in mosaic.getchannel("A").getdata() if a > 0) / float(mosaic.width * mosaic.height)
    layer = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    for r in range(H):
        lat = lat0 + (H / 2 - r) / H * FLOOD_SPAN_LAT
        _x, ty = radar.tile_of(lat, lon0, z)
        py = int((ty - ty0) * radar.TILE_SIZE)
        if not 0 <= py < mosaic.height:
            continue
        px_w = (radar.tile_of(lat, lon0 - FLOOD_SPAN_LON / 2, z)[0] - tx0) * radar.TILE_SIZE
        px_e = (radar.tile_of(lat, lon0 + FLOOD_SPAN_LON / 2, z)[0] - tx0) * radar.TILE_SIZE
        row = mosaic.crop((int(px_w), py, max(int(px_w) + 1, int(px_e)), py + 1)).resize((W, 1), Image.BILINEAR)
        layer.paste(row, (0, r))
    a = layer.getchannel("A").point(lambda v: int(v * RADAR_ALPHA))
    layer.putalpha(a)
    return layer, echoes


def flood_chart_cached(it):
    """Whether some chart for this flood is already on disk (any frame): the feed draws a few new ones per run."""
    key = str(it.get("id") or it.get("key") or "")
    try:
        marks = json.loads((PICTURES / "flood-index.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        marks = {}
    return key in marks and (PICTURES / marks[key]).exists()


def _note_cached(it, out):
    try:
        marks = json.loads((PICTURES / "flood-index.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        marks = {}
    marks[str(it.get("id") or it.get("key") or "")] = out.name
    if len(marks) > 200:
        marks = dict(list(marks.items())[-200:])
    try:
        write_json(PICTURES / "flood-index.json", marks)
    except OSError:
        pass


def flood_chart(it, neighbours, radar_frame=None, text=2):
    """The flood's affected area over the coast, rivers and lakes, with the latest rain radar where RainViewer
    has one. `radar_frame` is (time, path) from radar.frames_of, or None. Returns (png path, note) or (None, "")."""
    try:
        from PIL import Image, ImageDraw
    except ImportError:
        return None, ""
    land = _land()
    if not land or not placed(it):
        return None, ""
    lat0, lon0 = float(it["lat"]), float(it["lon"])
    k = TEXT_SCALE[max(0, min(3, int(text)))]
    rings = [r for r in (pairs(r) for r in (it.get("area") or [])) if len(r) >= 3]
    span_lon = flood_span(it)
    span_lat = span_lon * 0.6
    near = [(float(n["lat"]), float(n["lon"]), str(n.get("alert") or "green")) for n in neighbours
            if n is not it and placed(n) and abs(float(n["lat"]) - lat0) < span_lat and abs((float(n["lon"]) - lon0 + 180) % 360 - 180) < span_lon]
    key = hashlib.sha1(json.dumps([CHART_V, _distance_unit()[0], it.get("id") or it.get("key"), it.get("alert"), len(rings), [len(e.get("area") or []) for e in it.get("events") or []], round(span_lon, 2), sorted(near), radar_frame[0] if radar_frame else 0, k], sort_keys=True).encode()).hexdigest()[:12]
    PICTURES.mkdir(parents=True, exist_ok=True)
    out = PICTURES / ("flood-%s.png" % key)
    note_radar = ""
    if out.exists():
        try:
            note_radar = json.loads(out.with_suffix(".json").read_text(encoding="utf-8")).get("note", "")
        except (OSError, ValueError):
            pass
        return out, note_radar
    img, d, xy = _base(lat0, lon0, span_lon, span_lat, k, land)
    lines, lakes = _rivers()
    inside = lambda lon, lat: abs(lat - lat0) < span_lat and abs((lon - lon0 + 180) % 360 - 180) < span_lon   # noqa: E731
    for ring in lakes:
        if any(inside(p[0], p[1]) for p in ring[::max(1, len(ring) // 50)]):
            pts = [xy(p[1], p[0]) for p in ring]
            if len(pts) >= 3:
                d.polygon(pts, fill=LAKE, outline=RIVER)
    for _name, part in lines:
        if any(inside(p[0], p[1]) for p in part[::max(1, len(part) // 50)]):
            d.line([xy(p[1], p[0]) for p in part], fill=RIVER, width=1)
    # the flood's areas: filled in their alert colours, outlined; the rivers show through. An office's folded
    # alerts carry an area per level, drawn watches first and the worst on top, each in its own colour; a single
    # alert's area is drawn in the item's colour
    tone = FLOOD_TONE.get(str(it.get("alert") or "green"), FLOOD_TONE["green"])
    levels = [(str(e.get("alert") or "green"), [r for r in (pairs(r) for r in e.get("area") or []) if len(r) >= 3])
              for e in it.get("events") or [] if e.get("area")]
    levels = [(lv, rs) for lv, rs in levels if rs] or ([(str(it.get("alert") or "green"), rings)] if rings else [])
    levels.sort(key=lambda lr: FLOOD_RANK.get(lr[0], 0))
    if levels:
        fill_layer = Image.new("RGBA", (W, H), (0, 0, 0, 0))
        fd = ImageDraw.Draw(fill_layer)
        for lv, rs in levels:
            t = FLOOD_TONE.get(lv, FLOOD_TONE["green"])
            for ring in rs:
                pts = [xy(p[1], p[0]) for p in ring]
                if len(pts) >= 3:
                    fd.polygon(pts, fill=t + (70,), outline=t + (230,))
        img.paste(fill_layer, (0, 0), fill_layer)
        d = ImageDraw.Draw(img)
    # rain now
    echoes = 0.0
    if radar_frame:
        try:
            layer, echoes = _radar_layer(lat0, lon0, radar_frame, xy, span_lon, span_lat)
            if layer is not None:
                img.paste(layer, (0, 0), layer)
                d = ImageDraw.Draw(img)
                note_radar = "Radar: RainViewer, %s UTC%s" % (time.strftime("%H:%M", time.gmtime(radar_frame[0])), "" if echoes > 0.002 else " (no echoes in view: dry, or no radar shared here)")
        except Exception as e:                                       # a tile that failed is a chart without radar, not no chart
            note_radar = "radar not drawn this time" + (" (the feed ran out of time; the next refresh)" if "budget" in str(e) else " (%s)" % str(e)[:50])
    # the other floods in view, as small marks; this one: a ring and a pin
    for lat, lon, alert in near:
        x, y = xy(lat, lon)
        t = FLOOD_TONE.get(alert, FLOOD_TONE["green"])
        d.ellipse([x - 5, y - 5, x + 5, y + 5], fill=tuple(int(c * 0.55 + s * 0.45) for c, s in zip(t, SEA)), outline=t)
    x, y = xy(lat0, lon0)
    r = 16 if not rings else 10                                       # with the area drawn, the pin must not cover it
    d.ellipse([x - r, y - r, x + r, y + r], outline=tone, width=2)
    d.ellipse([x - r // 2, y - r // 2, x + r // 2, y + r // 2], fill=tone, outline=(255, 255, 255))
    # the scale bar (100 km on a wide chart, 20 km close in) and the key
    small = _font(round(12 * k))
    scale_bar(d, lat0, span_lon, small, 100 if span_lon >= 4 else 50 if span_lon >= 2.5 else 20)
    x = W - 16
    this_level = str(it.get("alert") or "green")
    entries = [((150, 190, 240), "rain now", "box")]
    if len(levels) > 1:                                               # a box per level drawn, worst first
        for lv, _rs in sorted(levels, key=lambda lr: -FLOOD_RANK.get(lr[0], 0)):
            entries.append((FLOOD_TONE[lv], {"red": "severe warning", "orange": "warning", "green": "watch"}[lv] + " area", "box"))
    else:
        entries.append((tone, "this %s's area" % {"red": "warning", "orange": "warning", "green": "watch"}.get(this_level, "flood"), "box"))
    if near:                                                          # the other floods in view: a dot per tier that is there
        for lvl in ("red", "orange", "green"):
            if any(a == lvl for _la, _lo, a in near):
                entries.append((FLOOD_TONE[lvl], {"red": "severe flood warnings", "orange": "flood warnings", "green": "flood watches"}[lvl], "dot"))
    for colour, word, shape in entries:
        tw = d.textlength(word, font=small)
        x -= tw
        d.text((x, H - 22), word, fill=INK, font=small, anchor="lm")
        x -= 14
        if shape == "box":
            d.rectangle([x - 6, H - 27, x + 4, H - 17], fill=colour)
        else:
            d.ellipse([x - 6, H - 27, x + 4, H - 17], fill=tuple(int(c * 0.55 + sc * 0.45) for c, sc in zip(colour, SEA)), outline=colour)
        x -= 16
    if note_radar:
        d.text((W - 16, H - 42), note_radar.split(" (")[0], fill=INK, font=small, anchor="rm")
    _inset(img, lat0, lon0, span_lon, span_lat, land)
    tmp = out.with_name(out.name + ".%d.part" % os.getpid())
    img.save(tmp, "PNG")
    os.replace(tmp, out)
    try:
        write_json(out.with_suffix(".json"), {"note": note_radar})
    except OSError:
        pass
    _note_cached(it, out)
    _prune("flood-")
    return out, note_radar


# ---- flight restrictions --------------------------------------------------------------------------------------

TFR_TONE = (199, 125, 255)                                          # #c77dff: the layer's default colour
AIRPORT = (255, 220, 120)
_AIRPORTS = None


def _airports():
    """Natural Earth's airports (ne_10m_airports, the border download): [(lat, lon, code, name, rank)], rank 2 the biggest."""
    global _AIRPORTS
    if _AIRPORTS is not None:
        return _AIRPORTS
    out = []
    try:
        for feat in json.loads((BORDERS / "ne_10m_airports.geojson").read_text(encoding="utf-8")).get("features", []):
            g, pr = feat.get("geometry") or {}, feat.get("properties") or {}
            if g.get("type") != "Point" or not pr.get("iata_code"):
                continue
            lon, lat = g["coordinates"][:2]
            out.append((float(lat), float(lon), str(pr["iata_code"]), str(pr.get("name") or ""), int(pr.get("scalerank") or 9)))
    except (OSError, ValueError, TypeError, KeyError):
        pass
    _AIRPORTS = out
    return out


def tfr_span(it):
    """The chart's width in degrees: two and a half times the restriction's extent, between 0.6° (a stadium's
    3-mile ring still shows as a ring) and 7° (a wildfire's airspace or a state-wide closure)."""
    pts = [p for a in (it.get("areas") or []) for p in (a.get("ring") or [])]
    if not pts:
        return 1.6
    lon0 = float(it["lon"])
    lons = [((p[1] - lon0 + 180) % 360 - 180) for p in pts]
    lats = [p[0] for p in pts]
    extent = max(max(lons) - min(lons), (max(lats) - min(lats)) / 0.6, 0.1)
    return max(0.6, min(7.0, 2.5 * extent))


def tfr_chart(it, now=None, text=2, budget=None):
    """The restriction's airspace over the roads, towns and airports around it: every area's polygon in the layer's
    colour (full while in force, fainter before), the airports in view marked by their codes. Returns the png path
    or None. Cached until the record, its state or the drawing changes; `budget` is a one-item list of how many new
    charts this run may still draw (a cached one is free), so the feed never spends its whole time here."""
    try:
        from PIL import Image, ImageDraw
    except ImportError:
        return None
    land = _land()
    if not land or not placed(it):
        return None
    now = now or time.time()
    lat0, lon0 = float(it["lat"]), float(it["lon"])
    k = TEXT_SCALE[max(0, min(3, int(text)))]
    areas = [a for a in (it.get("areas") or []) if len(a.get("ring") or []) >= 3]
    live = any(w[0] <= now <= w[1] for a in areas for w in (a.get("windows") or []))
    span_lon = tfr_span(it)
    span_lat = span_lon * 0.6
    key = hashlib.sha1(json.dumps([CHART_V, _distance_unit()[0], it.get("id"), it.get("first"), it.get("last"), [a["ring"] for a in areas], live, k], sort_keys=True).encode()).hexdigest()[:12]
    PICTURES.mkdir(parents=True, exist_ok=True)
    out = PICTURES / ("tfr-%s.png" % key)
    if out.exists():
        return out
    if budget is not None:
        if budget[0] <= 0:
            return None
        budget[0] -= 1
    img, d, xy = _base(lat0, lon0, span_lon, span_lat, k, land)
    lines, lakes = _rivers()
    inside = lambda lon, lat: abs(lat - lat0) < span_lat and abs((lon - lon0 + 180) % 360 - 180) < span_lon   # noqa: E731
    for ring in lakes:
        if any(inside(p[0], p[1]) for p in ring[::max(1, len(ring) // 50)]):
            pts = [xy(p[1], p[0]) for p in ring]
            if len(pts) >= 3:
                d.polygon(pts, fill=LAKE, outline=RIVER)
    for _name, part in lines:
        if any(inside(p[0], p[1]) for p in part[::max(1, len(part) // 50)]):
            d.line([xy(p[1], p[0]) for p in part], fill=RIVER, width=1)
    # the airports in view: a small diamond and the code (the busiest first when they crowd)
    small = _font(round(12 * k))
    tiny = _font(round(10 * k))
    taken = []
    for lat, lon, code, _name, rank in sorted(_airports(), key=lambda a: a[4]):
        if not inside(lon, lat):
            continue
        x, y = xy(lat, lon)
        if any(abs(x - tx) < 34 * k and abs(y - ty) < 14 * k for tx, ty in taken):
            continue
        taken.append((x, y))
        d.polygon([(x, y - 5), (x + 5, y), (x, y + 5), (x - 5, y)], fill=AIRPORT, outline=(40, 30, 10))
        d.text((x + 7, y), code, fill=AIRPORT, font=tiny, anchor="lm")
        if len(taken) >= 40:
            break
    # the restricted airspace: filled and outlined, the label letter when there is more than one area
    fill_layer = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    fd = ImageDraw.Draw(fill_layer)
    for a in areas:
        pts = [xy(p[0], p[1]) for p in a["ring"]]
        fd.polygon(pts, fill=TFR_TONE + (70 if live else 40,), outline=TFR_TONE + (240 if live else 150,))
    img.paste(fill_layer, (0, 0), fill_layer)
    d = ImageDraw.Draw(img)
    if len(areas) > 1:
        for a in areas:
            cx = sum(xy(p[0], p[1])[0] for p in a["ring"]) / len(a["ring"])
            cy = sum(xy(p[0], p[1])[1] for p in a["ring"]) / len(a["ring"])
            d.text((cx, cy), a.get("label") or "", fill=INK, font=small, anchor="mm")
    # the scale bar and the key
    scale_bar(d, lat0, span_lon, small, 100 if span_lon >= 4 else 50 if span_lon >= 2.5 else 20 if span_lon >= 1 else 10)
    x = W - 16
    entries = [(AIRPORT, "airports", "diamond"), (TFR_TONE, "restricted airspace" + ("" if live else " (not yet in force)"), "box")]
    for colour, word, shape in entries:
        tw = d.textlength(word, font=small)
        x -= tw
        d.text((x, H - 22), word, fill=INK, font=small, anchor="lm")
        x -= 14
        if shape == "box":
            d.rectangle([x - 6, H - 27, x + 4, H - 17], fill=colour)
        else:
            d.polygon([(x - 1, H - 27), (x + 4, H - 22), (x - 1, H - 17), (x - 6, H - 22)], fill=colour)
        x -= 16
    alt = next((a.get("altitude") for a in areas if a.get("altitude")), "")
    if alt:
        d.text((W - 16, H - 42), alt[0].upper() + alt[1:], fill=INK, font=small, anchor="rm")
    _inset(img, lat0, lon0, span_lon, span_lat, land)
    tmp = out.with_name(out.name + ".%d.part" % os.getpid())
    img.save(tmp, "PNG")
    os.replace(tmp, out)
    _prune("tfr-")
    return out


# ---- space debris -------------------------------------------------------------------------------------------------

DEBRIS_TONE = (255, 179, 71)                                         # #ffb347: the launch layer's default zone colour


def debris_span(z):
    """The chart's width in degrees: twice the hazard areas' extent, between 6° and 40° (a stage's re-entry strip
    can run a thousand miles)."""
    pts = [p for a in (z.get("areas") or []) for p in (a.get("ring") or [])]
    if not pts:
        return SPAN_LON
    lon0 = sum(p[1] for p in pts) / len(pts)
    lons = [((p[1] - lon0 + 180) % 360 - 180) for p in pts]
    lats = [p[0] for p in pts]
    extent = max(max(lons) - min(lons), (max(lats) - min(lats)) / 0.6, 1.0)
    return max(6.0, min(40.0, 2.0 * extent))


def debris_chart(z, now=None, text=2, budget=None):
    """The sea around a space-debris hazard area (an unclaimed re-entry notice): every area's strip in the launch
    layer's colour, full while live and fainter before, over the coast, like the maritime chart. Returns the png
    path or None; cached by the record and its state, `budget` as for tfr_chart."""
    try:
        from PIL import Image, ImageDraw
    except ImportError:
        return None
    land = _land()
    areas = [a for a in (z.get("areas") or []) if len(a.get("ring") or []) >= 3]
    if not land or not areas:
        return None
    now = now or time.time()
    pts = [p for a in areas for p in a["ring"]]
    lon0 = sum(p[1] for p in pts) / len(pts)
    lon0 = sum(((p[1] - lon0 + 180) % 360 - 180) for p in pts) / len(pts) + lon0   # the mean on the circle (a strip across the date line)
    lon0 = (lon0 + 180) % 360 - 180
    lat0 = sum(p[0] for p in pts) / len(pts)
    k = TEXT_SCALE[max(0, min(3, int(text)))]
    windows = [w for a in areas for w in (a.get("windows") or [])]
    live = any(w[0] <= now <= w[1] for w in windows)
    span_lon = debris_span(z)
    span_lat = span_lon * 0.6
    nxt_key = min((w[0] for w in windows if w[0] > now), default=0)
    key = hashlib.sha1(json.dumps([CHART_V, _distance_unit()[0], z.get("id"), [a["ring"] for a in areas], live, nxt_key, k], sort_keys=True).encode()).hexdigest()[:12]
    PICTURES.mkdir(parents=True, exist_ok=True)
    out = PICTURES / ("debris-%s.png" % key)
    if out.exists():
        return out
    if budget is not None:
        if budget[0] <= 0:
            return None
        budget[0] -= 1
    img, d, xy = _base(lat0, lon0, span_lon, span_lat, k, land, detail=span_lon < 12)
    fill_layer = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    fd = ImageDraw.Draw(fill_layer)
    for a in areas:
        fd.polygon([xy(p[0], p[1]) for p in a["ring"]], fill=DEBRIS_TONE + (70 if live else 40,), outline=DEBRIS_TONE + (240 if live else 150,))
    img.paste(fill_layer, (0, 0), fill_layer)
    d = ImageDraw.Draw(img)
    small = _font(round(12 * k))
    # a scale bar: nautical miles, as on the maritime chart
    scale_bar(d, lat0, span_lon, small, (500 if span_lon >= 20 else 200 if span_lon >= 10 else 100) * 1.852)
    nxt = min((w[0] for w in windows if w[0] > now), default=None)
    word = "space debris area" + (" (in force now)" if live else " (next window %s)" % clock(nxt, "%a") if nxt
                                  else " (over)" if windows else "")
    tw = d.textlength(word, font=small)
    x = W - 16 - tw
    d.text((x, H - 22), word, fill=INK, font=small, anchor="lm")
    d.rectangle([x - 20, H - 27, x - 10, H - 17], fill=DEBRIS_TONE)
    _inset(img, lat0, lon0, span_lon, span_lat, land)
    if windows:
        lo, hi = min(w[0] for w in windows), max(w[1] for w in windows)
        span = "%s \u2013 %s" % (clock(lo, "%a %d %b"), clock(hi, "%a %d %b"))
        if len(windows) > 1:
            span += " \u00b7 %d windows" % len(windows)
        d.text((W - 16, H - 42), span, fill=INK, font=small, anchor="rm")
    tmp = out.with_name(out.name + ".%d.part" % os.getpid())
    img.save(tmp, "PNG")
    os.replace(tmp, out)
    _prune("debris-")
    return out


# ---- air raid alerts --------------------------------------------------------------------------------------------

ALERT_ON, ALERT_CLEAR = (200, 64, 58), (96, 104, 118)
UA_SPAN_LON = 7.0


def alert_chart(region, regions, alerts, since=None, now=None, text=2):
    """The oblast under alert, filled, with every oblast around it drawn and the ones under alert at this moment
    shaded too - so the bubble shows whether this is one oblast or half the country. `region` and `regions` are
    ua_regions() records (code, name, lat, lon, rings, flat); `alerts` is {code: {status, since, ...}}."""
    try:
        from PIL import Image, ImageDraw
    except ImportError:
        return None
    land = _land()
    if not land or not placed(region):
        return None
    now = now or time.time()
    lat0, lon0 = float(region["lat"]), float(region["lon"])
    k = TEXT_SCALE[max(0, min(3, int(text)))]
    on = sorted(c for c, a in (alerts or {}).items() if a.get("status") in ("A", "P"))
    key = hashlib.sha1(json.dumps([CHART_V, _distance_unit()[0], "alert", region["code"], on, k], sort_keys=True).encode()).hexdigest()[:12]
    PICTURES.mkdir(parents=True, exist_ok=True)
    out = PICTURES / ("alert-%s.png" % key)
    if out.exists():
        return out
    span_lon = UA_SPAN_LON
    span_lat = span_lon * 0.6
    img, d, xy = _base(lat0, lon0, span_lon, span_lat, k, land, detail=False)   # the oblasts are the detail here
    layer = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    ld = ImageDraw.Draw(layer)
    for r in regions:
        rings = [pairs(x) for x in (r.get("rings") or [])]
        is_this = r["code"] == region["code"]
        under = r["code"] in on
        for ring in rings:
            pts = [xy(p[1], p[0]) for p in ring]
            if len(pts) < 3:
                continue
            if is_this:
                ld.polygon(pts, fill=ALERT_ON + (110,), outline=ALERT_ON + (255,))
            elif under:
                ld.polygon(pts, fill=ALERT_ON + (45,), outline=ALERT_ON + (140,))
            else:
                ld.polygon(pts, fill=(0, 0, 0, 0), outline=ALERT_CLEAR + (160,))
    img.paste(layer, (0, 0), layer)
    d = ImageDraw.Draw(img)
    # every oblast's name, small, at its centre; this one's bolder
    font_r = _font(round(11 * k)); font_b = _font(round(12 * k))
    boxes = []
    for r in sorted(regions, key=lambda r: r["code"] != region["code"]):
        if not placed(r):
            continue
        x, y = xy(float(r["lat"]), float(r["lon"]))
        if not (6 < x < W - 6 and 6 < y < H - 56):
            continue
        f = font_b if r["code"] == region["code"] else font_r
        box = d.textbbox((x, y), r["name"], font=f, anchor="mm")
        if any(not (box[2] < b[0] or b[2] < box[0] or box[3] < b[1] or b[3] < box[1]) for b in boxes):
            continue
        d.text((x, y), r["name"], font=f, fill=INK if r["code"] in on or r["code"] == region["code"] else (150, 158, 172), anchor="mm", stroke_width=2, stroke_fill=SEA)
        boxes.append(box)
    # the key
    small = _font(round(12 * k))
    scale_bar(d, lat0, span_lon, small, 100)
    x = W - 16
    mix = lambda c, a: tuple(int(cc * a + sc * (1 - a)) for cc, sc in zip(c, SEA))   # noqa: E731
    for fill, outline, word in ((SEA, ALERT_CLEAR, "clear"), (mix(ALERT_ON, 0.4), ALERT_ON, "under alert now"), (mix(ALERT_ON, 0.9), ALERT_ON, "this oblast")):
        tw = d.textlength(word, font=small)
        x -= tw
        d.text((x, H - 22), word, fill=INK, font=small, anchor="lm")
        x -= 14
        d.rectangle([x - 6, H - 27, x + 4, H - 17], fill=fill, outline=outline)
        x -= 16
    d.text((W - 16, H - 42), "%d of %d oblasts under alert" % (len(on), len(regions)), fill=INK, font=small, anchor="rm")
    _inset(img, lat0, lon0, span_lon, span_lat, land)
    tmp = out.with_name(out.name + ".%d.part" % os.getpid())
    img.save(tmp, "PNG")
    os.replace(tmp, out)
    _prune("alert-", keep=30)
    return out
