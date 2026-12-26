"""Styles: JSON snapshots of the wallpaper's settings in buckets."""
import json
import os
import re
import sys
import time
from pathlib import Path

# Python tries a host's addresses one after another and waits for each to time out. On a network
# where IPv6 is advertised but does not actually work, that turned every download into a ~50 s
# wait (seen in the field). Trying IPv4 first fixes that; IPv6 stays available as the fallback.
from .common import DATA, PKG, emit, write_json


# ----------------------------------------------------------------------------------------------------------------
# Styles: a style is a JSON snapshot of some of the wallpaper's settings. Every setting sits in one of four buckets:
# base (what the map is), look (how every object is drawn), layers (what is on), machine (this computer - never in
# a style). Built-in styles ship with the package as the keys that differ from main.xml's defaults; the helper fills
# in the rest so applying one resets the whole base and look. User styles are full snapshots of the buckets they
# include, in ~/.local/share/livemap/styles/. "previous" is written before every apply so nothing is lost.
STYLES = DATA / "styles"


BUILTIN_STYLES = PKG / "styles"


MAIN_XML = PKG / "config" / "main.xml"


BASE_KEYS = {"MapStyle", "MapTone", "Seasonal", "SeasonalBlend", "SeasonalHires", "FillMode", "LandColor", "OceanColor", "MapDim",
             "ShowDayNight", "ShowCityLights", "NightDarkness", "Twilight", "LightsBrightness",
             "CloudTone",                       # white cloud or shadow: a property of how light the base map is, so it resets with the base
             "NameHalo"}                        # how thick the country-name outline is: Matrix thins it, the others want the default back


LAYER_KEYS = {"SatIss", "SatHubble", "SatTiangong", "SatTrack", "InfraPlatforms", "InfraRefineries", "InfraMode", "CityMinPop",
              "FireMinLevel", "FireMinArea", "FireFocus", "HotspotTier", "LaunchWindow", "VolcanoDetail", "QuakeFeed",
              "NetLabels", "NetShowProcess", "FlagFastRtt", "ShowLatency", "NewWindow", "ShowStormCone"}


MACHINE_KEYS = {"BaseImage", "DataDir", "FrameNorth", "FrameSouth", "FrameWest", "FrameEast", "HomeCity", "HomeLat", "HomeLon",
                "DistanceUnits", "StormUnits", "StaleHours", "HintCorner", "AnimationFps", "GuardEnabled", "GuardPause", "GuardPlain",
                "Profile", "CacheStill", "OnBattery", "LightsGpu", "CloudSource", "FireSource", "NetInterval", "NetLinger", "NetMaxPlaces",
                "ShowProxyNote", "HotspotMinCount", "BorderDetail", "SatTrackLength", "ArcAnimation", "QuakePulseMode", "VolcanoPulseMode",
                "StormPulseMode", "FirePulseMode", "PacketSpeed"}


# The night side is the user's: whether the terminator and the city lights show, and how dark, is a choice about
# the desk, not about the picture under it. A built-in style never fills these in (a style file may still set
# one on purpose: Atlas and Ice soften NightDarkness and LightsBrightness for their pale oceans).
NIGHT_KEYS = {"ShowDayNight", "ShowCityLights", "NightDarkness", "Twilight", "LightsBrightness", "SeasonalBlend", "SeasonalHires"}


BUCKET_BIT = {"base": 1, "look": 2, "layers": 4}


def bucket_of(key):
    if key in MACHINE_KEYS:
        return "machine"
    if key in BASE_KEYS:
        return "base"
    if key in LAYER_KEYS or key.startswith("Show"):
        return "layers"
    return "look"


def config_defaults():
    """{key: typed default} from main.xml, in the file's order."""
    out = {}
    text = MAIN_XML.read_text(encoding="utf-8")
    for m in re.finditer(r'<entry name="(\w+)" type="(\w+)">\s*<default>([^<]*)</default>', text):
        key, typ, val = m.group(1), m.group(2), m.group(3).strip()
        if typ == "Int":
            val = int(val)
        elif typ == "Bool":
            val = val.lower() == "true"
        elif typ == "Double":
            val = float(val)
        out[key] = val
    return out


SLUG_RE = re.compile(r"[a-z0-9][a-z0-9-]*")      # the only shape a style id's stem can have (a stem is part of a shell command)


def _slug(name):
    s = re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-")
    return s or "style"


SNAPS = STYLES / "history"


SNAPS_KEEP = 20


def _style_path(sid):
    """The file behind a style id. The slug part must be a slug: an id is typed into nothing, but it names a file in a
    folder the user can write to, so "../x" or a name with a quote is refused here as well as in list_styles."""
    kind, _, slug = sid.partition(":")
    if not SLUG_RE.fullmatch(slug):
        raise ValueError("not a style id: %r" % sid)
    if kind == "builtin":
        return BUILTIN_STYLES / (slug + ".json")
    if kind == "history":
        return SNAPS / (slug + ".json")
    return STYLES / (slug + ".json")


def _is_colour_key(key):
    return key.endswith("Color") or key.endswith("TextFollows") or key in ("StormIntensityColors", "StormTrackColors", "VolcanoAlertColors", "FireAlertColors")


def _load_style(path):
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None


# the base map's own ocean and land by MapStyle, for the tiles: 0 Seasonal, 1 Satellite today, 2 Relief,
# 3 flat (the style's own colours), 4 Dark Matter, 5 Matrix, 6 Classic Blue Marble. The picture bases are drawn
# from the classic picture with a tint that tells them apart.
BASE_TILE = {0: ("#2d5f8a", "#3b6b3a", True, "#ffffff", 0.14), 1: ("#0a2a4a", "#15528f", True, "#9ec5ff", 0.18),
             2: ("#d9c9a3", "#7f9a62", True, "#c9b27a", 0.38), 3: ("#0b1119", "#2b3542", False, "#000000", 0),
             4: ("#0d0d0d", "#2b2b2b", False, "#000000", 0), 5: ("#000000", "#0b3b1f", False, "#000000", 0),
             6: ("#0a1a33", "#3f6b2e", True, "#000000", 0)}


# The picture styles' tiles: a real cut of the same window (25 W-65 E, 62 N-10 N) from each style's own imagery,
# written by `styles tiles` - Seasonal from this month's Blue Marble on disk, Satellite today and Relief from one
# small GIBS request each, Classic from the shipped picture - so the tiles show what the desktop will. Until a
# cut exists the tile falls back to cropping the shipped picture itself, which Qt does not reliably draw.
TILES = DATA / "tiles"
TILE_W, TILE_H = 280, 162
TILE_BOX = (62.0, 10.0, -25.0, 65.0)                     # north, south, west, east
TILE_PICTURE = {0: "seasonal", 1: "viirs", 2: "relief", 6: "classic"}


def tile_picture(base):
    """The cut picture for a base map when it has been made, as a path with its mtime, else None."""
    name = TILE_PICTURE.get(base)
    if not name:
        return None
    f = TILES / (name + ".jpg")
    if not f.exists():
        return None
    return str(f) + "#" + str(int(f.stat().st_mtime))


def tile_for(values):
    """What the settings draw as a style's tile: the same small map in the style's colours."""
    base = values.get("MapStyle", 0)
    ocean, land, imagery, tint, tint_opacity = BASE_TILE.get(base, BASE_TILE[3])
    if base == 3:
        ocean, land = values.get("OceanColor", ocean), values.get("LandColor", land)
    picture = tile_picture(base) if imagery else None
    if picture:
        tint, tint_opacity = "#000000", 0                 # the real picture needs no telling apart
    return {"ocean": ocean, "land": land, "imagery": imagery, "tint": tint, "tintOpacity": tint_opacity,
            "picture": picture or "",
            "border": values.get("BorderColor", "#ffffff"), "text": values.get("NameTextColor", "#ffffff"),
            "quake": values.get("QuakeColor", "#ff5500")}


def _cut(img):
    """The tile window out of a whole-world 2:1 picture, at tile size."""
    from PIL import Image
    w, h = img.size
    n, so, we, e = TILE_BOX
    box = (int((we + 180) / 360 * w), int((90 - n) / 180 * h), int((e + 180) / 360 * w), int((90 - so) / 180 * h))
    return img.crop(box).resize((TILE_W, TILE_H), Image.LANCZOS)


def make_tiles(log=print):
    """Cut the picture styles' tiles: Seasonal whenever the month's picture is newer than the tile, Relief once,
    Satellite today once a day. Each on its own, so one failing (no network) leaves the others. Returns what
    exists, and the failures."""
    from datetime import date
    from .fetch import month_source, pick_daily_layer, gibs_image, GIBS_LAYERS
    from PIL import Image
    TILES.mkdir(parents=True, exist_ok=True)
    out, failed = {}, {}
    n, so, w, e = TILE_BOX
    # Seasonal: this month's picture, from disk - no network
    target = TILES / "seasonal.jpg"
    try:
        src = month_source(date.today().month)
        if src and (not target.exists() or src.stat().st_mtime > target.stat().st_mtime
                    or date.fromtimestamp(target.stat().st_mtime).month != date.today().month):
            with Image.open(src) as im:
                im.draft("RGB", (im.size[0] // 4, im.size[1] // 4))           # a quarter-size decode is plenty for 280 px
                _cut(im.convert("RGB")).save(target, quality=88)
            log("tile seasonal: cut from %s" % src.name)
    except Exception as exc:                                               # noqa: BLE001 - reported, not fatal
        failed["seasonal"] = str(exc)
    # Classic: the shipped picture, cut once - the settings cannot crop the 5 400 px file themselves
    target = TILES / "classic.jpg"
    try:
        from .fetch import classic_source
        src = classic_source()
        if not target.exists() or src.stat().st_mtime > target.stat().st_mtime:
            with Image.open(src) as im:
                im.draft("RGB", (im.size[0] // 4, im.size[1] // 4))
                _cut(im.convert("RGB")).save(target, quality=88)
            log("tile classic: cut from %s" % src.name)
    except Exception as exc:                                               # noqa: BLE001
        failed["classic"] = str(exc)
    # Relief: one GIBS request, kept for good
    target = TILES / "relief.jpg"
    try:
        if not target.exists():
            gibs_image(GIBS_LAYERS["relief"][0], n, so, w, e, TILE_W, TILE_H, "", log).save(target, quality=88)
    except Exception as exc:                                               # noqa: BLE001
        failed["relief"] = str(exc)
    # Satellite today: yesterday's complete picture, once a day
    target = TILES / "viirs.jpg"
    try:
        if not target.exists() or time.time() - target.stat().st_mtime > 20 * 3600:
            day = date.today().isoformat()
            layer, day = pick_daily_layer(GIBS_LAYERS["viirs"], w, e, day, log)
            gibs_image(layer, n, so, w, e, TILE_W, TILE_H, day, log).save(target, quality=88)
    except SystemExit as exc:                                              # pick_daily_layer's "no picture" exit
        failed["viirs"] = str(exc)
    except Exception as exc:                                               # noqa: BLE001
        failed["viirs"] = str(exc)
    for base, name in TILE_PICTURE.items():
        pic = tile_picture(base)
        if pic:
            out[name] = pic
    return {"tiles": out, "failed": failed}


def list_styles():
    """Built-ins in their declared order, then the user's styles by name, then Previous when it exists."""
    out = []
    for p in sorted(BUILTIN_STYLES.glob("*.json")):
        s = _load_style(p)
        if s:
            v = s.get("values", {})
            row = {"id": "builtin:" + p.stem, "name": s.get("name", p.stem), "builtin": True, "order": s.get("order", 99),
                   "includes": 3, "base": v.get("MapStyle", 0)}
            row["tile"] = tile_for(v)
            out.append(row)
    out.sort(key=lambda s: s["order"])
    users = []
    for p in sorted(STYLES.glob("*.json")):
        if not SLUG_RE.fullmatch(p.stem):          # a file dropped into the folder by hand: only slug names become ids
            continue
        s = _load_style(p)
        if not s:
            continue
        row = {"id": "user:" + p.stem, "name": s.get("name", p.stem), "builtin": False, "includes": int(s.get("includes", 3)),
               "base": s.get("values", {}).get("MapStyle", -1), "saved": s.get("at", 0), "tile": tile_for(s.get("values", {}))}
        if p.stem in ("previous", "original"):
            continue
        users.append(row)
    users.sort(key=lambda s: s["name"].lower())
    out += users
    # the snapshots taken before every apply, newest first, after "original" (the settings before styles were first used)
    orig = STYLES / "original.json"
    if orig.exists():
        o = _load_style(orig) or {}
        out.append({"id": "user:original", "name": o.get("name", "Original"), "builtin": False, "includes": 7, "base": -1, "saved": o.get("at", 0), "history": True})
    snaps = []
    for p in SNAPS.glob("*.json"):
        if not SLUG_RE.fullmatch(p.stem):
            continue
        s = _load_style(p)
        if s:
            snaps.append({"id": "history:" + p.stem, "name": s.get("name", p.stem), "builtin": False, "includes": 7, "base": -1, "saved": s.get("at", 0), "history": True})
    snaps.sort(key=lambda s: -s["saved"])
    return out + snaps


def read_style(sid):
    """The style with every value it sets. A built-in is completed with main.xml's defaults for the base and look."""
    try:
        path = _style_path(sid)
    except ValueError:
        return None
    s = _load_style(path)
    if not s:
        return None
    values = dict(s.get("values", {}))
    if sid.startswith("builtin:"):
        # a built-in recommends colours: it is completed with the colour defaults so applying one resets every colour,
        # and never touches sizes, widths, opacities or label styles - those are the user's (and their screen's)
        for key, val in config_defaults().items():
            if (bucket_of(key) == "base" and key not in NIGHT_KEYS) or (bucket_of(key) == "look" and _is_colour_key(key)):
                values.setdefault(key, val)
        includes = 3
    else:
        includes = int(s.get("includes", 3))
    return {"id": sid, "name": s.get("name", path.stem), "builtin": sid.startswith("builtin:"), "includes": includes,
            "at": s.get("at", 0), "values": values}


def cmd_styles(args):
    """`styles keys` - which setting is in which bucket; `styles list`; `styles read --id user:x`;
    `styles save --name N --includes 3 --values <base64 JSON>` (a snapshot the settings page took; `--id user:previous`
    for the dated one taken before every apply, kept as history/<epoch>.json, the last SNAPS_KEEP; `--id user:original`
    for the one taken the first time the page opens, never overwritten); `styles delete --id`; `styles export --id --path`;
    `styles import --path`."""
    act = args.action
    if act == "keys":
        buckets = {"base": [], "look": [], "layers": [], "machine": []}
        for key in config_defaults():
            buckets[bucket_of(key)].append(key)
        buckets["dir"] = str(STYLES)
        emit(buckets)
    elif act == "list":
        emit(list_styles())
    elif act == "tiles":
        emit(make_tiles(log=lambda m: print(m, file=sys.stderr)))
    elif act == "read":
        s = read_style(args.id or "")
        if s is None:
            emit({"error": "no such style: " + (args.id or "")})
        else:
            emit(s)
    elif act == "save":
        import base64
        values = json.loads(base64.b64decode(args.values or "e30=").decode("utf-8"))
        includes = int(args.includes or 3)
        keep = {b for b, bit in BUCKET_BIT.items() if includes & bit}
        values = {k: v for k, v in values.items() if bucket_of(k) in keep}
        sid = args.id or ("user:" + _slug(args.name or "style"))
        if sid.startswith("builtin:"):
            emit({"error": "built-in styles cannot be overwritten; save as a new one"})
            return
        if sid == "user:previous":                       # a snapshot before an apply: dated, kept with the last SNAPS_KEEP
            if SNAPS.exists() and not SNAPS.is_dir():    # something else (a file) in the way: move it aside, say so
                SNAPS.rename(SNAPS.with_name("history.not-a-folder"))
            os.makedirs(SNAPS, exist_ok=True)           # two saves can race here (the original and a previous): both tolerate it
            now = int(time.time())
            sid = "history:" + str(now)
            stamp = time.strftime("%a %H:%M", time.localtime(now))
            args.name = (args.name or "Before an apply") + " \u00b7 " + stamp
            old = sorted(SNAPS.glob("*.json"))
            for p in old[:max(0, len(old) - SNAPS_KEEP + 1)]:
                p.unlink()
        if sid == "user:original" and (STYLES / "original.json").exists():
            emit({"id": sid, "kept": True})               # taken once, the first time the page opens with styles: never overwritten
            return
        os.makedirs(STYLES, exist_ok=True)
        try:
            path = _style_path(sid)
        except ValueError as e:
            emit({"error": str(e)})
            return
        name = args.name or path.stem.replace("-", " ").title()
        write_json(path, {"name": name, "includes": includes, "at": int(time.time()), "version": 1, "values": values}, indent=1)
        emit({"id": sid, "name": name, "includes": includes, "count": len(values)})
    elif act == "delete":
        sid = args.id or ""
        if not (sid.startswith("user:") or sid.startswith("history:")):
            emit({"error": "only your own styles can be deleted"})
            return
        try:
            _style_path(sid).unlink()
            emit({"deleted": sid})
        except (OSError, ValueError) as e:
            emit({"error": str(e)})
    elif act == "export":
        s = read_style(args.id or "")
        if s is None:
            emit({"error": "no such style"})
            return
        try:
            Path(args.path).write_text(json.dumps({"name": s["name"], "includes": s["includes"], "version": 1, "at": s["at"],
                                                   "values": s["values"]}, indent=1), encoding="utf-8")
            emit({"exported": args.path})
        except OSError as e:
            emit({"error": str(e)})
    elif act == "import":
        s = _load_style(Path(args.path))
        if not s or not isinstance(s.get("values"), dict):
            emit({"error": "not a Live World Map style file"})
            return
        os.makedirs(STYLES, exist_ok=True)
        name = s.get("name") or Path(args.path).stem
        slug = _slug(name)
        if slug == "previous":
            slug = "previous-imported"
        path = STYLES / (slug + ".json")
        s["name"] = name
        s.setdefault("includes", 3)
        s["at"] = int(time.time())
        write_json(path, s, indent=1)
        emit({"id": "user:" + slug, "name": name})
