"""Downloads and image work: NASA maps, city lights, GIBS frames, GeoIP."""
import gzip
import os
import json
import re
import shutil
import sys
import time
from datetime import date

# Python tries a host's addresses one after another and waits for each to time out. On a network
# where IPv6 is advertised but does not actually work, that turned every download into a ~50 s
# wait (seen in the field). Trying IPv4 first fixes that; IPv6 stays available as the fallback.
from .common import BORDERS, DATA, PKG, GEOIP, MAX_DOWNLOAD, MONTHS, NASA, NIGHT_URL, _http, download, emit, have_hires, write_json


def cmd_fetch_geoip(_args):
    today = date.today()
    tries = [(today.year, today.month),
             (today.year - (today.month == 1), (today.month - 2) % 12 + 1)]   # this month, else last
    gz = DATA / "geoip.mmdb.gz"
    for y, m in tries:
        try:
            download("https://download.db-ip.com/free/dbip-city-lite-%d-%02d.mmdb.gz" % (y, m), gz)
            break
        except Exception as e:
            print("  not available (%s)" % e)
    else:
        sys.exit("Could not download. Get the MMDB by hand from https://db-ip.com/db/download/ip-to-city-lite\n"
                 "and save it, unzipped, as %s" % GEOIP)
    # unpacked next to the final name and moved into place whole: a crash half-way used to leave a short .mmdb
    # that counted as "present" until a purge. The unpacked size is capped too (a gzip can grow a thousandfold).
    part = GEOIP.with_suffix(".mmdb.%d.part" % os.getpid())
    try:
        with gzip.open(gz, "rb") as src, open(part, "wb") as dst:
            total = 0
            while True:
                chunk = src.read(1 << 20)
                if not chunk:
                    break
                total += len(chunk)
                if total > 500 * 1048576:
                    raise ValueError("GeoIP file unpacks to more than 500 MB, stopped")
                dst.write(chunk)
        part.replace(GEOIP)
    finally:
        part.unlink(missing_ok=True)
        gz.unlink(missing_ok=True)
    print("Saved %s  (IP Geolocation by DB-IP, https://db-ip.com, CC BY 4.0)" % GEOIP)


def darken_ocean(monthly_path, ref):
    """Replace the blue NASA ocean with the near-black ocean of a reference image.

    Ocean = where the reference is dark navy AND the monthly image is not bright
    (so sea ice and snow survive). Edges are feathered to hide coastline mismatch.
    """
    import numpy as np
    from PIL import Image, ImageFilter
    img = Image.open(monthly_path).convert("RGB")
    r = np.asarray(ref.resize(img.size, Image.LANCZOS), dtype=np.int16)
    m = np.asarray(img, dtype=np.int16)
    ref_ocean = (r[..., 0] < 28) & (r[..., 1] < 30) & (r[..., 2] < 75) & (r[..., 2] >= r[..., 1])
    not_ice = m.sum(axis=2) < 480
    mask = Image.fromarray(((ref_ocean & not_ice) * 255).astype("uint8"))
    mask = mask.filter(ImageFilter.MinFilter(3)).filter(ImageFilter.GaussianBlur(1.5))
    Image.composite(ref.resize(img.size, Image.LANCZOS), img, mask).save(monthly_path, quality=92)


def lights_rgba(src):
    """The lights alone out of an opaque night picture (a PIL RGB image): brightness becomes opacity, colour a
    warm white, so they can glow on top of the dimmed map and clouds instead of replacing them."""
    import numpy as np
    from PIL import Image
    a = np.asarray(src, dtype=np.float32)
    lum = a[..., 0] * 0.35 + a[..., 1] * 0.45 + a[..., 2] * 0.20     # blue counts least: unlit land is dark blue
    # unlit land is not black in NASA's picture (deserts and snow are lighter), so find its level in this image:
    # at least 95% of the planet is unlit, which puts the 95th percentile at the bright end of "dark"
    floor = max(24.0, float(np.percentile(lum[::4, ::4], 95)) + 8)
    k = np.clip((lum - floor) / (170 - floor), 0, 1) ** 0.75          # lift small towns a little
    out = np.empty(a.shape[:2] + (4,), dtype=np.uint8)
    out[..., 0] = 255
    out[..., 1] = (206 + 40 * k).astype(np.uint8)                     # amber towns -> near-white city cores
    out[..., 2] = (140 + 95 * k).astype(np.uint8)
    out[..., 3] = (k * 255).astype(np.uint8)
    return Image.fromarray(out, "RGBA"), float((k > 0.05).mean())


def night_source():
    """The sharpest night picture there is: the 13 500 px original kept by fetch-maps since 0.47, else night.jpg."""
    for name in ("night-hires.jpg", "night.jpg"):
        if (DATA / name).exists():
            return DATA / name
    return None


def make_lights():
    """lights.png for the whole-world view, from night.jpg (the wallpaper paints these at up to 4096 x 2048)."""
    from PIL import Image
    Image.MAX_IMAGE_PIXELS = PIXEL_LIMIT
    src = Image.open(DATA / "night.jpg").convert("RGB")
    if src.width > 4096:                          # the wallpaper paints the lights at up to 4096 x 2048
        src = src.resize((4096, 2048), Image.LANCZOS)
    img, share = lights_rgba(src)
    img.save(DATA / "lights.png", optimize=True)
    return share


def cmd_make_lights(_args):
    if not (DATA / "night.jpg").exists():
        sys.exit("the night lights are not downloaded yet (the Status page has the button)")
    share = make_lights()
    print("Wrote %s (%.1f%% of the map is lit)" % (DATA / "lights.png", share * 100))


# ---- map styles and frames --------------------------------------------------------------------------
# The wallpaper's base imagery for a frame (the part of the world on screen) and a style:
#   seasonal   NASA Blue Marble, the month's image cropped to the frame (from the hi-res set when it is there)
#   viirs      today's (yesterday's, complete) VIIRS true-colour picture from NASA GIBS, fetched for the frame
#   relief     Blue Marble with shaded relief and bathymetry from NASA GIBS
# Each is written under frames/<key>/ as base.jpg (or base01..12.jpg for the seasonal set) plus night.jpg, the
# key being the frame and the width in pixels, so the wallpaper only has to ask for the file.
FRAMES = DATA / "frames"
PIXEL_LIMIT = 21600 * 10800 + 1                      # the hi-res monthly set, the largest picture this code opens; Pillow's default (89 Mpx) is below the 5 400 px set's night-hires



GIBS_WMS = "https://gibs.earthdata.nasa.gov/wms/epsg4326/best/wms.cgi?SERVICE=WMS&VERSION=1.1.1&REQUEST=GetMap&SRS=EPSG:4326&FORMAT=image/jpeg"


# the daily true-colour picture comes from whichever VIIRS satellite has the day: NOAA-21 (NOAA's primary) first,
# NOAA-20 second. Suomi NPP's delivery ended on 2 November 2026; GIBS answers its layer with a black picture
# since, which is why a tile is never trusted blindly (gibs_probe) - the next retirement will look the same.
GIBS_LAYERS = {"viirs": ("VIIRS_NOAA21_CorrectedReflectance_TrueColor", "VIIRS_NOAA20_CorrectedReflectance_TrueColor"),
               "relief": ("BlueMarble_ShadedRelief_Bathymetry",)}
SATELLITE_OF = {"VIIRS_NOAA21_CorrectedReflectance_TrueColor": "NOAA-21", "VIIRS_NOAA20_CorrectedReflectance_TrueColor": "NOAA-20"}


GIBS_CHUNK = 2048                           # pixels per WMS request, each way


FRAMES_KEEP = 3                                    # frame sets kept: the one being built and the newest others (a style switched back to)


def prune_frames(keep="", limit=FRAMES_KEEP):
    """Frame sets accumulate one folder (12 JPEGs, 15-25 MB at 5 120 px) per view, style and width ever used, and
    nothing removed them; dragging the box ten times was a few hundred MB. Keep the set being built and the
    newest `limit - 1` others, drop the rest - they are rebuilt on demand, as the Guide says."""
    import shutil
    try:
        dirs = [d for d in FRAMES.iterdir() if d.is_dir() and d.name != keep]
    except OSError:
        return []
    dirs.sort(key=lambda d: d.stat().st_mtime, reverse=True)
    gone = []
    for d in dirs[max(0, limit - 1):]:
        shutil.rmtree(d, ignore_errors=True)
        gone.append(d.name)
    return gone


def frame_key(n, so, w, e, width, variant=""):
    key = "%d_%d_%d_%d_%d" % (round(n), round(so), round(w), round(e), int(width))
    return key + ("_" + re.sub(r"[^A-Za-z0-9]", "", variant)[:24] if variant else "")


def _frame_variant(args):
    """What else than the frame tells the files apart: the dark style's two colours and detail."""
    if args.style == "dark":
        return args.land.lstrip("#") + args.ocean.lstrip("#") + args.detail
    return "hr" if args.style == "seasonal" and use_hires(args) else ""


def use_hires(args):
    """The hi-res monthly set is cut from when it is there and the setting allows (`--lowres` says no)."""
    return have_hires() and not getattr(args, "lowres", False)


def draw_land(n, so, w, e, width, height, land, ocean, detail="50m"):
    """The dark cartographic style: Natural Earth's country polygons filled in the land colour over the ocean
    colour, drawn by Pillow at the frame's resolution. Drawing this as vector shapes in the wallpaper locked
    the desktop for seconds on every change (half a million edges to triangulate); an image is instant."""
    from PIL import Image, ImageDraw
    f = BORDERS / ("ne_%s_admin_0_countries.geojson" % detail)
    if not f.exists():
        f = BORDERS / "ne_110m_admin_0_countries.geojson"
    if not f.exists():
        raise ValueError("the border data is missing - it downloads by itself while a layer that needs it is on")
    im = Image.new("RGB", (width, height), ocean)
    d = ImageDraw.Draw(im)
    sx, sy = width / (e - w), height / (n - so)
    for feat in json.loads(f.read_text(encoding="utf-8"))["features"]:
        g = feat.get("geometry") or {}
        kind, c = g.get("type"), g.get("coordinates") or []
        polys = [c] if kind == "Polygon" else c if kind == "MultiPolygon" else []
        for poly in polys:
            if not poly:
                continue
            outer = poly[0]
            xs = [pt[0] for pt in outer]
            if max(xs) < w or min(xs) > e or max(pt[1] for pt in outer) < so or min(pt[1] for pt in outer) > n:
                continue                                    # entirely outside the frame
            pts = [((pt[0] - w) * sx, (n - pt[1]) * sy) for pt in outer]
            if len(pts) >= 3:
                d.polygon(pts, fill=land)
            for hole in poly[1:]:                           # lakes and enclaves cut out of a country
                hp = [((pt[0] - w) * sx, (n - pt[1]) * sy) for pt in hole]
                if len(hp) >= 3:
                    d.polygon(hp, fill=ocean)
    return im


def _frame_args(args):
    n, so, w, e = float(args.north), float(args.south), float(args.west), float(args.east)
    if not (-90 <= so < n <= 90 and -180 <= w < e <= 180):
        raise ValueError("frame must be north > south within 90 and west < east within 180")
    width = max(256, min(16384, int(args.width)))
    height = max(1, int(round(width * (n - so) / (e - w))))
    return n, so, w, e, width, height


def gibs_probe(layer, w, e, day, log=print):
    """Whether a GIBS layer has a picture for the day: a small request over the sunlit band of the frame (50N-50S,
    so that polar night cannot fool it), rejected when mostly black - a retired satellite's layer or a day the
    service has not processed yet both come back black."""
    from .feed import mostly_black
    from PIL import Image
    import io
    url = "%s&LAYERS=%s&BBOX=%.5f,-50,%.5f,50&WIDTH=256&HEIGHT=128%s" % (GIBS_WMS, layer, w, e, "&TIME=" + day if day else "")
    try:
        _c, _h, body, _t = _http(url, timeout=60, limit=MAX_DOWNLOAD)
        tile = Image.open(io.BytesIO(body)).convert("RGB")
    except Exception as exc:                                       # noqa: BLE001 - any failure: not this one
        log("  GIBS %s for %s: %s" % (layer, day, exc))
        return False
    black = mostly_black(tile, 0.5)
    log("  GIBS %s for %s: %s" % (layer, day, "no picture (black)" if black else "has the picture"))
    return not black


def pick_daily_layer(layers, w, e, day, log=print):
    """The (layer, day) to build the daily picture from: each satellite for the day, then each for the day before.
    Exits with a plain message when none has a picture."""
    from datetime import date as _date, timedelta
    days = [day]
    try:
        days.append((_date.fromisoformat(day) - timedelta(days=1)).isoformat())
    except ValueError:
        pass
    for d in days:
        for layer in layers:
            if gibs_probe(layer, w, e, d, log):
                return layer, d
    sys.exit("no satellite picture for %s or the day before from NOAA-21 or NOAA-20 - NASA has not processed them yet; tried again in an hour" % day)


def gibs_image(layer, n, so, w, e, width, height, day, log=print, progress=None):
    """One image of a GIBS layer over the box, stitched from requests of at most GIBS_CHUNK pixels a side."""
    from PIL import Image
    import io
    out = Image.new("RGB", (width, height))
    cols, rows = -(-width // GIBS_CHUNK), -(-height // GIBS_CHUNK)
    for r in range(rows):
        for c in range(cols):
            x0, y0 = c * GIBS_CHUNK, r * GIBS_CHUNK
            x1, y1 = min(width, x0 + GIBS_CHUNK), min(height, y0 + GIBS_CHUNK)
            bw, be = w + (e - w) * x0 / width, w + (e - w) * x1 / width
            bn, bs = n - (n - so) * y0 / height, n - (n - so) * y1 / height
            url = "%s&LAYERS=%s&BBOX=%.5f,%.5f,%.5f,%.5f&WIDTH=%d&HEIGHT=%d%s" % (
                GIBS_WMS, layer, bw, bs, be, bn, x1 - x0, y1 - y0, "&TIME=" + day if day else "")
            log("  GIBS %s: %d x %d at %.1f, %.1f" % (layer, x1 - x0, y1 - y0, bw, bn))
            _c, _h, body, _t = _http(url, timeout=120, limit=MAX_DOWNLOAD)
            tile = Image.open(io.BytesIO(body)).convert("RGB")
            if tile.size != (x1 - x0, y1 - y0):
                tile = tile.resize((x1 - x0, y1 - y0), Image.LANCZOS)
            out.paste(tile, (x0, y0))
            if progress:
                progress(r * cols + c + 1, rows * cols + 1, "tile %d of %d" % (r * cols + c + 1, rows * cols))
    return out


def month_source(month):
    """The whole-world picture for a month: the hi-res Blue Marble when downloaded, else the 5 400 px one, else
    the classic picture that ships with the package. None when there is nothing at all."""
    for cand in (DATA / "base" / ("hires%02d.jpg" % month), DATA / "base" / ("%02d.jpg" % month)):
        if cand.exists():
            return cand
    try:
        return classic_source()
    except FileNotFoundError:
        return None


def fill_polar_night(img, n, so, w, e, day, log=print):
    """VIIRS sees by daylight only: the daily picture is black wherever the sun was down when the satellite passed -
    in winter everything north of about 60 N, in summer the far south - with a stair-stepped edge where the orbit
    swaths meet. Those pixels are filled with the month's Blue Marble, darkened to read as winter land under the
    night, feathered along the edge so the join does not show. The picture is untouched where the satellite saw
    daylight. Returns (picture, share of the frame that was filled)."""
    from PIL import Image, ImageEnhance, ImageFilter, ImageStat
    try:
        month = int(day[5:7])
    except (TypeError, ValueError):
        month = date.today().month
    src = month_source(month)
    if src is None:
        return img, 0.0
    mask = img.convert("L").point(lambda v: 255 if v < 10 else 0)     # the pixels the satellite left black
    share = ImageStat.Stat(mask).mean[0] / 255
    if share < 0.002:                              # nothing to fill (a few black pixels are JPEG, not night)
        return img, 0.0
    px = max(6, img.width // 500)                  # the feather, scaled to the picture
    mask = mask.filter(ImageFilter.GaussianBlur(px)).point(lambda v: 255 if v > 96 else 0)   # specks go, the night edge grows a little
    mask = mask.filter(ImageFilter.GaussianBlur(px * 3))
    under = ImageEnhance.Brightness(crop_world_image(src, n, so, w, e, img.width, img.height)).enhance(0.55)
    log("  polar night: %d %% of the frame filled from %s" % (round(share * 100), src.name))
    return Image.composite(under, img, mask), share


def crop_world_image(src, n, so, w, e, width, height):
    """The frame cut out of a whole-world 2:1 image and scaled to width x height (one Lanczos pass; none at all when
    the cut already is that size)."""
    from PIL import Image
    Image.MAX_IMAGE_PIXELS = PIXEL_LIMIT
    im = Image.open(src).convert("RGB")
    W, H = im.size
    box = (int((w + 180) / 360 * W), int((90 - n) / 180 * H), int(round((e + 180) / 360 * W)), int(round((90 - so) / 180 * H)))
    cut = im.crop(box)
    return cut if cut.size == (width, height) else cut.resize((width, height), Image.LANCZOS)


def frame_progress(done, total, what=""):
    """fetch-frame's progress for the settings banner and the map's toast: done of total steps (tiles, months)."""
    try:
        st = json.loads(FRAME_STATE.read_text(encoding="utf-8")) if FRAME_STATE.exists() else {}
    except (OSError, ValueError):
        st = {}
    if st.get("state") != "building":
        return
    st.update({"done": done, "total": total, "what": what, "tick": time.time()})
    try:
        write_json(FRAME_STATE, st)
    except OSError:
        pass


def classic_source():
    """The 2002 Blue Marble: a higher-resolution copy in the data folder when the user has put one there
    (base/classic.jpg), else the 5 400 px picture that ships with the package."""
    for cand in (DATA / "base" / "classic.jpg", PKG / "images" / "classic.jpg"):
        if cand.exists():
            return cand
    raise FileNotFoundError("the classic Blue Marble picture is missing from the package")


def cmd_fetch_frame(args):
    """Imagery for one frame and style into frames/<key>/ (see the notes above). Needs python3-pillow."""
    from datetime import date, timedelta
    try:
        from PIL import Image
        Image.MAX_IMAGE_PIXELS = PIXEL_LIMIT
    except ImportError:
        sys.exit("python3-pillow is needed to build frame imagery: sudo dnf install python3-pillow")
    n, so, w, e, width, height = _frame_args(args)
    key = frame_key(n, so, w, e, width, _frame_variant(args))
    dest = FRAMES / key
    dest.mkdir(parents=True, exist_ok=True)
    prune_frames(keep=key)
    world = (n, so, w, e) == (90, -90, -180, 180)
    day = satellite = ""
    if args.style == "dark":
        draw_land(n, so, w, e, width, height, args.land, args.ocean, args.detail).save(dest / "base.png")
        print("  land drawn in %s over %s, %d x %d" % (args.land, args.ocean, width, height))
        frame_progress(1, 2, "land drawn")
    elif args.style == "seasonal":
        if world and not use_hires(args):
            sys.exit("the whole world in the seasonal style needs no frame imagery: it uses the monthly maps as they are")
        for i in range(1, 13):
            src = DATA / "base" / ("hires%02d.jpg" % i)
            if not src.exists() or not use_hires(args):
                src = DATA / "base" / ("%02d.jpg" % i)
            if not src.exists():
                sys.exit("the seasonal maps are not downloaded yet - they download on the first start, and the Status page has the button (month %02d)" % i)
            crop_world_image(src, n, so, w, e, width, height).save(dest / ("base%02d.jpg" % i), quality=90)
            print("  month %02d cropped from %s" % (i, src.name))
            frame_progress(i, 13, "month %02d" % i)
    elif args.style == "classic":                 # NASA's 2002 Blue Marble, one picture: cut to the frame like a month
        src = classic_source()                    # one picture, often scaled up: full-colour JPEG, no chroma subsampling, so the
        crop_world_image(src, n, so, w, e, width, height).save(dest / "base.jpg", quality=96, subsampling=0)   # coasts stay clean
        print("  classic Blue Marble cropped from %s" % src)
        frame_progress(1, 2, "cropped")
    elif args.style in GIBS_LAYERS:
        layer = GIBS_LAYERS[args.style][0]
        if args.style == "viirs":                  # today's picture is still being taken: yesterday's is whole
            day = (date.today() - timedelta(days=1)).isoformat() if not args.date else args.date
            layer, day = pick_daily_layer(GIBS_LAYERS[args.style], w, e, day)
        satellite = SATELLITE_OF.get(layer, "")
        img = gibs_image(layer, n, so, w, e, width, height, day, progress=frame_progress)
        if args.style == "viirs":
            from .feed import mostly_black
            if mostly_black(img, 0.6):
                sys.exit("the satellite picture for %s came back black from %s - tried again in an hour" % (day, satellite))
            img, _filled = fill_polar_night(img, n, so, w, e, day)
        img.save(dest / "base.jpg", quality=90)
        if satellite:
            print("  %s's picture of %s" % (satellite, day))
    else:
        sys.exit("unknown style %r" % args.style)
    night = night_source()
    if night is not None and args.style != "dark":
        try:                                      # the city lights for this view, from the 13 500 px picture when it is there
            lw = min(width, 8192); lh = int(round(lw * height / width))
            img, _share = lights_rgba(crop_world_image(night, n, so, w, e, lw, lh))
            img.save(dest / "lights.png", optimize=True)
            print("  city lights cut from %s" % night.name)
            frame_progress(1, 1, "city lights")
        except ImportError:
            print("  numpy missing: no city lights for this view (the whole-world lights are stretched instead)")
    meta = {"style": args.style, "frame": [n, so, w, e], "width": width, "height": height, "day": day, "satellite": satellite, "at": int(time.time())}
    write_json(dest / "frame.json", meta)
    emit({"key": key, "note": "", **meta})


def frame_state(style, key):
    """What the wallpaper wants to know about a frame's imagery: present, its day, and whether it is stale."""
    try:
        meta = json.loads((FRAMES / key / "frame.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {"ready": False, "stale": True}
    ready = meta.get("style") == style and any((FRAMES / key / f).exists() for f in ("base.jpg", "base.png", "base01.jpg"))
    age_h = (time.time() - meta.get("at", 0)) / 3600
    stale = style == "viirs" and (age_h > 20 or not meta.get("satellite"))   # a new day's picture; or one built before
                                                                              # the satellite was recorded (pre-0.53: Suomi NPP, black)
    if style == "classic" and ready:              # a bigger picture put in place since: cut again from that one
        try:
            stale = classic_source().stat().st_mtime > meta.get("at", 0)
        except (OSError, FileNotFoundError):
            pass
    return {"ready": ready, "stale": stale, "day": meta.get("day", ""), "satellite": meta.get("satellite", ""), "age_hours": round(age_h, 1)}


FRAME_STATE = DATA / "frame-state.json"


def cmd_frame_state(args):
    """What the wallpaper is doing about its imagery, for the settings page: the wallpaper's FrameWatch sets it
    (`frame-state --set building|ready|failed --note ...`), the settings read it (`frame-state`)."""
    import time
    try:
        st = json.loads(FRAME_STATE.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        st = {}
    if getattr(args, "set", None):
        st = {"state": args.set, "note": args.note or "", "at": time.time(), "style": args.style or st.get("style", "")}
        try:
            FRAME_STATE.parent.mkdir(parents=True, exist_ok=True)
            write_json(FRAME_STATE, st)
        except OSError:
            pass
    st["age"] = round(time.time() - st["at"]) if st.get("at") else None
    st["hires"] = have_hires()                 # the settings page says so beside Seasonal when a region would be cut soft
    emit(st)


def cmd_frame(args):
    """`frame --style S --north ... --width W`: is the imagery there? The wallpaper polls this and fetches when not."""
    n, so, w, e, width, _h = _frame_args(args)
    key = frame_key(n, so, w, e, width, _frame_variant(args))
    world = (n, so, w, e) == (90, -90, -180, 180)
    # the whole world in the seasonal style is the monthly maps as they are, unless the hi-res set is there to cut from
    emit(dict(frame_state(args.style, key), key=key, dir=str(FRAMES / key), hires=use_hires(args),
              skip=args.style == "seasonal" and world and not use_hires(args)))


def chk_frames():
    try:
        dirs = [d for d in FRAMES.iterdir() if d.is_dir() and (d / "frame.json").exists()]
    except OSError:
        return "ok", "none built (the whole world in the seasonal style needs none)"
    if not dirs:
        return "ok", "none built (the whole world in the seasonal style needs none)"
    mb = sum(f.stat().st_size for d in dirs for f in d.iterdir()) / 1e6
    return "ok", "%d frame%s (%.0f MB) under frames/ - old ones can be deleted" % (len(dirs), "" if len(dirs) == 1 else "s", mb)


def cmd_fetch_maps(args):
    if args.hires:                                # the 21600 px set, for regions: hires01..12.jpg beside the 5400 px set
        for i, name in enumerate(MONTHS, 1):
            dest = DATA / "base" / ("hires%02d.jpg" % i)
            if dest.exists() and dest.stat().st_size > 10_000_000:
                continue                              # a run cut short earlier (a shell restart) goes on from where it was
            download("%s/bmng/bmng-topography-bathymetry/%s/world.topo.bathy.2004%02d.3x21600x10800.jpg" % (NASA, name, i), dest)
        print("Done. The hi-res maps are used when imagery is cut for a region; the frames built so far are rebuilt from them "
              "the next time the wallpaper looks (within a minute).")
        return
    ref = None
    if args.ocean_from:
        from PIL import Image                     # fail early if pillow is missing
        try:
            import numpy  # noqa: F401 - darken_ocean needs it; better to say so now than after the first map
        except ImportError:
            sys.exit("--ocean-from needs python3-numpy (the maps download without it; the ocean keeps NASA's own colours)")
        Image.MAX_IMAGE_PIXELS = PIXEL_LIMIT
        ref = Image.open(args.ocean_from).convert("RGB")
    for i, name in enumerate(MONTHS, 1):
        dest = DATA / "base" / ("%02d.jpg" % i)
        download("%s/bmng/bmng-topography-bathymetry/%s/world.topo.bathy.2004%02d.3x5400x2700.jpg"
                 % (NASA, name, i), dest)
        if ref is not None:
            darken_ocean(dest, ref)
    night = DATA / "night.jpg"
    download(NIGHT_URL, night)
    try:                                          # 13500x6750 is more than the whole-world view needs, but a region cuts its lights from it
        from PIL import Image
        Image.MAX_IMAGE_PIXELS = PIXEL_LIMIT
        shutil.copyfile(night, DATA / "night-hires.jpg")
        Image.open(night).resize((5400, 2700), Image.LANCZOS).save(night, quality=92)
        make_lights()
        print("  city lights extracted to lights.png")
    except ImportError:
        print("  numpy/pillow not installed: city lights will be shown as the plain night image")
    print("Done. Imagery: NASA Earth Observatory (Blue Marble Next Generation, Black Marble 2016).")
    print("If the wallpaper is already running, un-tick and re-tick 'Follow the seasons' to reload.")
