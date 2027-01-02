"""The Events widget's list: every layer's events, history, the newest-first bookkeeping."""
import json
import math
import re
import time
import urllib.error
import urllib.request

# Python tries a host's addresses one after another and waits for each to time out. On a network
# where IPv6 is advertised but does not actually work, that turned every download into a ~50 s
# wait (seen in the field). Trying IPv4 first fixes that; IPv6 stays available as the fallback.
from .alerts import alert_history, fetch_air_alerts, ua_regions
from .charts import _distance_unit, placed
from .common import clock, DATA, EVENTS, PKG, HISTORY, read_layers_str, HISTORY_DAYS, VERSION, _age, area_text, emit, last_good, \
    on_battery, read_fire_focus, read_fire_sources, read_flood_level, read_layers, read_layers_flag, read_layers_int, read_units, \
    wind_text, dist_text, speed_text, fetch_json, UA, read_layers_list, write_json
from .fires import INCIDENT_SOURCES, cluster_hotspots, fetch_fires, fetch_hotspots, hotspot_source, incidents_cached, \
    rate_hotspots
from .quakes import quakes_cached
from .floods import official_floods, group_nws, people_text
from .infra import impact_text
from .power import cpu_busy, gpu_busy
from .space import SATS, fetch_crews, fetch_launches, fetch_tles
from .passes import cloud_over, passes_for, PASSES
from .tsunami import tsunami_cached
from .maritime import maritime_cached


# ----------------------------------------------------------------- facts -----
def _pos(lat, lon):
    try:
        lat, lon = float(lat), float(lon)
    except (TypeError, ValueError):
        return ""
    return "%.1f\u00b0%s %.1f\u00b0%s" % (abs(lat), "N" if lat >= 0 else "S", abs(lon), "E" if lon >= 0 else "W")


def _when(ts):
    """"Wed 31 Dec 11:00 pm", with the year when the date is more than six months from today (a standing
    restriction's "31 Dec" a year back looked like yesterday's)."""
    import time
    try:
        t = float(ts)
        return clock(t, "%a %d %b %Y" if abs(t - time.time()) > 183 * 86400 else "%a %d %b")
    except (TypeError, ValueError, OverflowError):
        return ""


def _span(a, b):
    """How long from a to b, in plain units: "45 min", "4 h 23 min", "2 days 8 h", "1 day" - days spelt out,
    hours and minutes short, so a bare number never reads as minutes."""
    try:
        n = int(float(b) - float(a))
    except (TypeError, ValueError):
        return ""
    if n <= 0:
        return ""
    d, rem = divmod(n, 86400)
    h, rem = divmod(rem, 3600)
    m = rem // 60
    if d:
        return "%d day%s%s" % (d, "" if d == 1 else "s", " %d h" % h if h else "")
    if h:
        return "%d h%s" % (h, " %d min" % m if m else "")
    return "%d min" % max(1, m)


def _duration(a, b):
    """A Duration row for a window, empty when either end is missing."""
    return ["Duration", _span(a, b) if a and b else ""]


def _places_word(n, unit):
    """"1 county", "2 counties", "1 zone", "19 zones", "3 areas"."""
    if n == 1:
        return "1 " + ("county" if unit == "counties" else unit[:-1] if unit.endswith("s") else unit)
    return "%d %s" % (n, unit)


def _at(label, ts, suffix=""):
    """A time row: [label, "Sat 24 Oct 21:27", ts] - the widget adds "2 h ago" from the timestamp, live."""
    try:
        t = float(ts)
    except (TypeError, ValueError):
        return [label, ""]
    text = _when(t)
    return [label, text + suffix, t] if text else [label, ""]


def _hours(h):
    try:
        h = float(h)
    except (TypeError, ValueError):
        return ""
    return "%d min" % round(h * 60) if h < 1 else "%.0f h" % h if h < 48 else "%.0f d" % (h / 24)


# A picture of each spacecraft: the wallpaper's own marker art (contents/images), so nothing is fetched
def sat_picture(short):
    f = PKG / "images" / ("%s.png" % short.lower())
    return "file://" + str(f) if f.exists() else ""


SAT_BLURB = {
    "ISS": "Crewed continuously since November 2000; about 420 km up, a lap of the Earth every 93 minutes, 16 sunrises a day.",
    "Hubble": "In orbit since April 1990, serviced five times by the Shuttle; about 520 km up, it sees from the ultraviolet to the near infrared.",
    "Tiangong": "China's three-module station, crewed since June 2021; about 390 km up, with crews of three rotating every six months.",
}


def home_passes(now, mode):
    """The ISS passes over the home place for the widget: from the hour-cached prediction (passes.json, the
    `passes` command's cache; computed here when it is missing or stale). [] when off or no home place."""
    if not mode:
        return [], None
    home = read_layers_str("home")
    try:
        lat, lon = (float(x) for x in home.split(","))
    except (ValueError, AttributeError):
        return [], None
    key = "%.2f,%.2f,3" % (lat, lon)
    try:
        c = json.loads(PASSES.read_text(encoding="utf-8"))
        if c.get("key") != key or now - c.get("at", 0) > 3600:
            raise ValueError
        passes = c["passes"]
    except (OSError, ValueError, KeyError):
        passes = passes_for(lat, lon, now, days=3)
        try:
            PASSES.parent.mkdir(parents=True, exist_ok=True)
            write_json(PASSES, {"key": key, "at": now, "passes": passes})
        except OSError:
            pass
    return [p for p in passes if p["set"] > now and (mode >= 2 or p["visible"])], cloud_over(lat, lon)


def pass_text(p):
    """'rises WSW · peaks 61° S · sets ENE · 6 min, 4 visible' (the time is said once, by the caller)"""
    return "rises %s \u00b7 peaks %d\u00b0 %s \u00b7 sets %s \u00b7 %d min%s" % (
        p["rise_dir"], p["max_el"], p["peak_dir"], p["set_dir"], round(p["duration"] / 60),
        (", %d visible" % round(p["visible_seconds"] / 60)) if p.get("visible") and p.get("visible_seconds") else "")


def sat_facts(short, tles, crews=None, units=(0, 0), passes=None, cloud=None):
    """Where a spacecraft is right now, from the wallpaper's cached orbital elements (no network), and who is
    aboard (Launch Library 2, cached four hours)."""
    import math
    import time
    from .space import parse_tle, propagate
    rows = [["About", SAT_BLURB.get(short, "")]]
    tle = (tles or {}).get(short)
    if tle:
        try:
            el = parse_tle(tle[1], tle[2])
            now = time.time()
            lat, lon, alt = propagate(el, now)
            period = 1440.0 / el["n"]
            speed = 2 * math.pi * (6371.0 + alt) / (period * 60)
            rows += [["Over", _pos(lat, lon)], ["Altitude", dist_text(alt, units[0])], ["Speed", "%s (%.1f km/s)" % (speed_text(speed * 3600, units[1]), speed)],
                     ["One orbit", "%.0f min" % period], ["Elements", "%s old (CelesTrak)" % _hours((now - el["epoch"]) / 3600)]]
        except Exception as e:
            rows.append(["Position", "not computed: %s" % e])
    crew = (crews or {}).get(short) or []
    for i, c in enumerate(crew):
        stay = ("%d days" % c["days"] if c.get("days") is not None and c["days"] >= 2 else "arrived %s" % c["since"] if c.get("since") else "")
        rows.append(["Aboard (%d)" % len(crew) if i == 0 else " ", "%s \u00b7 %s%s%s" % (c["name"], c.get("country") or c.get("agency") or "", " " + c["flag"] if c.get("flag") else "", " \u00b7 " + stay if stay else "")])
    if passes:                                             # the next three over the home place
        for i, p in enumerate(passes[:3]):
            rows.append(["Over you" if i == 0 else " ", "%s \u00b7 %s%s" % (clock(p["rise"], "%a"), pass_text(p), "" if p.get("visible") else " \u00b7 in daylight, not visible")])
        if cloud is not None:
            rows.append(["Cloud now", "%d %% over your home (from the cloud image; a hint, not a forecast)" % cloud])
    return {"facts": [[k, v] for k, v in rows if v], "image": sat_picture(short)}


QUAKE_PICTURES = DATA / "quake-pictures.json"
USGS_DETAIL = "https://earthquake.usgs.gov/earthquakes/feed/v1.0/detail/%s.geojson"
LOOKUPS_PER_RUN = 4


def quake_pictures(ids):
    """USGS's ShakeMap intensity picture for each quake that has one: the event's detail record names it. One
    request per quake, at most LOOKUPS_PER_RUN new ones per feed run (the rest wait for the next), the answer
    kept for good when there is a picture and re-asked every 20 min for a day and a half when there is not yet
    (ShakeMaps can arrive hours after the quake), then every six hours. EMSC's events have none. `ids` are
    (id, unix time) pairs in the order the lookups should go (the caller puts the biggest, then the newest, first)."""
    import time
    now = time.time()
    try:
        cache = json.loads(QUAKE_PICTURES.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        cache = {}
    looked = 0
    for qid, when in ids:                         # (id, unix time), in the caller's order
        qid = str(qid)
        if not qid or qid.startswith("emsc"):
            continue
        c = cache.get(qid)
        fresh = now - (when or 0) < 36 * 3600     # a ShakeMap arrives within the first hours: ask again every 20 min while it may
        if c and (c.get("image") or now - c.get("at", 0) < (20 * 60 if fresh else 6 * 3600)):
            continue
        if looked >= LOOKUPS_PER_RUN:
            break
        looked += 1
        image = ""
        try:
            d = fetch_json(USGS_DETAIL % qid, timeout=8)
            sm = ((d.get("properties") or {}).get("products") or {}).get("shakemap") or []
            contents = (sm[0].get("contents") or {}) if sm else {}
            for key in ("download/intensity.jpg", "download/pga.jpg", "download/pin-thumbnail.png"):
                if contents.get(key, {}).get("url"):
                    image = contents[key]["url"]
                    break
        except Exception:
            pass
        cache[qid] = {"image": image, "at": now}
    if looked:
        try:
            for k in [k for k, v in cache.items() if now - v.get("at", 0) > 14 * 86400]:
                del cache[k]
            QUAKE_PICTURES.parent.mkdir(parents=True, exist_ok=True)
            write_json(QUAKE_PICTURES, cache)
        except OSError:
            pass
    return {k: v.get("image") or "" for k, v in cache.items()}


SHIP_PICTURES = DATA / "ship-pictures.json"
# Wikimedia Commons files ship photographs by hull: a category per IMO number ("Category:IMO 9811000"), kept by
# the ship-spotting community, and the number stays with the hull through renames - so it matches the ship ReCAAP
# names. The IMO category holds no files itself: it holds the ship's own category ("Ever Given (ship, 2018)"),
# one per name she has carried, and the photographs are in there. Two keyless queries: the IMO category's
# subcategories, then that category's files with a thumbnail URL and the licence and author (checked November 2026).
COMMONS_IMO_CAT = ("https://commons.wikimedia.org/w/api.php?action=query&format=json&formatversion=2&list=categorymembers"
                   "&cmtitle=Category:IMO%%20%s&cmtype=subcat|file&cmlimit=20")
COMMONS_FILES = ("https://commons.wikimedia.org/w/api.php?action=query&format=json&formatversion=2&generator=categorymembers"
                 "&gcmtitle=%s&gcmtype=file&gcmlimit=10&prop=imageinfo&iiprop=url|extmetadata&iiurlwidth=1000"
                 "&iiextmetadatafilter=Artist|LicenseShortName")

def _untag(html):
    return " ".join(re.sub(r"<[^>]+>", "", str(html or "")).split())


def ship_pictures(ships):
    """A photograph of each named ship, from Wikimedia Commons' category for her hull, for the maritime bubbles. `ships`
    are (imo, name) pairs, newest incident first; at most LOOKUPS_PER_RUN new lookups per feed run. Found: kept
    for good (the picture URL, the file page and a credit line). Not found: asked again after a week. Returns
    imo -> {"image", "credit", "page"} for the ships that have one."""
    import time
    import urllib.parse
    now = time.time()
    try:
        cache = json.loads(SHIP_PICTURES.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        cache = {}
    looked = 0
    for imo, name in ships:
        imo = re.sub(r"\D", "", str(imo or ""))
        if len(imo) != 7:
            continue
        c = cache.get(imo)
        if c and (c.get("image") or now - c.get("at", 0) < 7 * 86400):
            continue
        if looked >= LOOKUPS_PER_RUN:
            break
        looked += 1
        found = {"image": "", "at": now}
        try:
            d = fetch_json(COMMONS_IMO_CAT % imo, timeout=10, what="Commons ship category")
            members = ((d.get("query") or {}).get("categorymembers") or []) if isinstance(d, dict) else []
            # the ship's category under her current name first (it has the newest pictures), else the first; a file
            # sitting directly in the IMO category counts too
            cats = sorted((m.get("title") or "" for m in members if m.get("ns") == 14),
                          key=lambda c: (0 if name and name.lower() in c.lower() else 1, c))
            if cats:
                d = fetch_json(COMMONS_FILES % urllib.parse.quote(cats[0]), timeout=10, what="Commons ship photo")
            elif any(m.get("ns") == 6 for m in members):
                d = fetch_json(COMMONS_FILES % urllib.parse.quote("Category:IMO %s" % imo), timeout=10, what="Commons ship photo")
            else:
                d = {}
            pages = ((d.get("query") or {}).get("pages") or []) if isinstance(d, dict) else []
            files = []
            for pg in pages:
                ii = (pg.get("imageinfo") or [{}])[0]
                url = ii.get("thumburl") or ii.get("url") or ""
                if not url.lower().endswith((".jpg", ".jpeg", ".png")) and ".jpg" not in url.lower():
                    continue
                meta = ii.get("extmetadata") or {}
                title = str(pg.get("title") or "")
                # a file named after the ship first (the category also holds her sister names and details)
                files.append((0 if name and name.lower() in title.lower() else 1, title, url, ii.get("descriptionurl") or "",
                              _untag((meta.get("Artist") or {}).get("value")), _untag((meta.get("LicenseShortName") or {}).get("value"))))
            if files:
                files.sort(key=lambda f: (f[0], f[1]))
                _r, title, url, page, artist, licence = files[0]
                # the category is "Leopard (ship, 2010)": her name on the photo, and her year, when it is not the name ReCAAP gives
                m = re.match(r"Category:(.+?)\s*\((?:ship|boat|tug|vessel)[^)]*?(\d{4})?\)\s*$", cats[0] if cats else "")
                former = ""
                if m and name and m.group(1).strip().lower() != name.strip().lower():
                    former = "as %s%s" % (m.group(1).strip(), ", %s" % m.group(2) if m.group(2) else "")
                found = {"image": url, "page": page or "https://commons.wikimedia.org/wiki/" + urllib.parse.quote(title.replace(" ", "_")),
                         "credit": "Photo: %s, via Wikimedia Commons" % ", ".join(x for x in (artist[:60], licence) if x), "former": former, "at": now}
        except Exception:                                      # noqa: BLE001 - no photo this time; asked again next week
            pass
        cache[imo] = found
    if looked:
        try:
            for k in [k for k, v in cache.items() if not v.get("image") and now - v.get("at", 0) > 60 * 86400]:
                del cache[k]
            SHIP_PICTURES.parent.mkdir(parents=True, exist_ok=True)
            write_json(SHIP_PICTURES, cache)
        except OSError:
            pass
    return {k: v for k, v in cache.items() if v.get("image")}


PICTURES = DATA / "pictures"                  # the bubbles' pictures, fetched by the helper and handed to the widget as files
PICTURES_INDEX = DATA / "pictures.json"       # url -> {"file", "at"} or {"error", "at"}
PICTURE_FETCHES_PER_RUN = 6
PICTURES_BUDGET = 10                            # seconds of network the pictures get on top of the feed's budget: they come last, and a run whose sources took everything still brings a few
SNAPSHOT_MIN_MAG = 4.5                          # a satellite crop for a quake without a ShakeMap only from this magnitude: below it the crop is a patch of countryside, and every fetch costs the run
PICTURE_LIMIT = 8 * 1024 * 1024


def local_pictures(items):
    """The widget used to load each bubble's picture itself, straight from the source, and some never arrived: a
    ShakeMap of a few megabytes behind a redirect, a NOAA chart that insists on a browser, all without a timeout
    or a word about what went wrong. The helper fetches them instead - with its user agent, a timeout, a size cap,
    scaled to 1 200 px when pillow is there - and keeps them under pictures/; the record's image becomes the
    file's URL. At most a few fetches per feed run; a failure is noted and tried again after an hour, the source
    URL left in place meanwhile so the widget can still try. Files older than a fortnight go."""
    import hashlib
    now = time.time()
    try:
        index = json.loads(PICTURES_INDEX.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        index = {}
    fetched = 0
    from .cli import extend_net_budget
    extend_net_budget(PICTURES_BUDGET)
    # the sources' own pictures first (ShakeMaps, storm charts), the satellite snapshots after: the former say more
    order = sorted(items, key=lambda it: 1 if "wvs.earthdata.nasa.gov" in (it.get("image") or "") else 0)
    for it in order:
        url = it.get("image") or ""
        if not url.startswith("http"):
            continue
        e = index.get(url) or {}
        f = e.get("file")
        if f and (PICTURES / f).exists() and not snapshot_premature(url, e.get("at", 0)):
            it["image"] = (PICTURES / f).as_uri()
            continue
        if e.get("error") and now - e.get("at", 0) < 3600:
            continue
        if fetched >= PICTURE_FETCHES_PER_RUN:
            continue
        fetched += 1
        name = hashlib.sha1(url.encode("utf-8")).hexdigest()[:20]
        try:
            # a satellite snapshot is tried in turn: the day's picture from NOAA-20, then the same day from NOAA-21
            # and Suomi NPP (a missing granule on one is usually there on another), then the day before - until
            # one comes back that is not mostly black. Anything else is one fetch.
            tries = [url] + (snapshot_alternates(url) if "wvs.earthdata.nasa.gov" in url else [])
            body = ctype = None
            for attempt in tries:
                req = urllib.request.Request(attempt, headers=dict(UA, Accept="image/*,*/*;q=0.8"))
                with urllib.request.urlopen(req, timeout=12) as r:
                    ctype = (r.headers.get("Content-Type") or "").split(";")[0].strip().lower()
                    body = r.read(PICTURE_LIMIT + 1)
                if len(body) > PICTURE_LIMIT:
                    raise ValueError("larger than %d MB" % (PICTURE_LIMIT // 1048576))
                if not ctype.startswith("image/") and body[:4] not in (b"\x89PNG", b"\xff\xd8\xff\xe0", b"\xff\xd8\xff\xe1", b"GIF8"):
                    raise ValueError("not an image (%s)" % (ctype or "no content type"))
                if len(tries) > 1 and snapshot_is_black(body):
                    body = None
                    continue
                break
            if body is None:
                # every satellite and the day before are black here: not kept, asked again after the usual hour
                raise ValueError("the satellite's picture of this area is not there yet")
            ext = "png" if ctype.endswith("png") or body[:4] == b"\x89PNG" else "gif" if ctype.endswith("gif") or body[:4] == b"GIF8" else "jpg"
            PICTURES.mkdir(parents=True, exist_ok=True)
            dest = PICTURES / ("%s.%s" % (name, ext))
            try:                                                  # smaller on disk and in the widget's memory
                from PIL import Image
                import io
                im = Image.open(io.BytesIO(body))
                if "wvs.earthdata.nasa.gov" in url:                # our own crop of NASA's imagery: the globe inset says where it is
                    from .charts import globe_on_snapshot
                    im = globe_on_snapshot(im, url)
                    dest = PICTURES / ("%s.jpg" % name)
                    im.save(dest, quality=88)
                elif ext != "gif" and im.width > 1200:
                    im = im.convert("RGB")
                    im.thumbnail((1200, 1200 * 4))
                    dest = PICTURES / ("%s.jpg" % name)
                    im.save(dest, quality=88)
                else:
                    dest.write_bytes(body)
            except Exception:                                     # noqa: BLE001 - no pillow, or a picture it cannot read: keep the bytes as they came
                dest = PICTURES / ("%s.%s" % (name, ext))
                dest.write_bytes(body)
            index[url] = {"file": dest.name, "at": now}
            it["image"] = dest.as_uri()
        except Exception as e:                                    # noqa: BLE001 - the Status row shows it
            index[url] = {"error": str(e)[:120], "at": now}
    if fetched:
        try:
            for url in [u for u, e in index.items() if now - e.get("at", 0) > 14 * 86400]:
                f = index[url].get("file")
                if f:
                    (PICTURES / f).unlink(missing_ok=True)
                del index[url]
            PICTURES_INDEX.parent.mkdir(parents=True, exist_ok=True)
            write_json(PICTURES_INDEX, index)
        except OSError:
            pass


SNAPSHOT_READY_HOUR = 19                        # solar hour from which a day's snapshot is asked for (pass ~13:30 + processing)


def mostly_black(im, share=0.04):
    """True when more than `share` of a picture is (near) black. A daytime true-colour composite has no night in it,
    so black means "not imaged yet": a Worldview snapshot for a day the satellite has not yet covered here comes
    back black where the swath is missing - sometimes a strip of real imagery along one edge, sometimes a third
    of the box - which the date arithmetic cannot foresee. The bar is low on purpose: a black wedge in one corner
    (a twenty-fifth of the box) is already a hole, and the next try is the other satellites, then the day before."""
    try:
        small = im.convert("L")
        small.thumbnail((64, 64))
        px = small.tobytes()                                      # one byte per pixel in "L"; getdata() goes in Pillow 14
        return bool(px) and sum(1 for v in px if v < 8) / len(px) > share
    except Exception:                                             # noqa: BLE001 - an odd mode: keep the picture
        return False


def snapshot_is_black(body):
    """The mostly_black test on raw bytes; False without Pillow or for a picture it cannot read."""
    try:
        from PIL import Image
        import io
        return mostly_black(Image.open(io.BytesIO(body)))
    except Exception:                                             # noqa: BLE001
        return False


SNAPSHOT_SATELLITES = ("VIIRS_NOAA20_CorrectedReflectance_TrueColor", "VIIRS_NOAA21_CorrectedReflectance_TrueColor", "VIIRS_SNPP_CorrectedReflectance_TrueColor")


def snapshot_alternates(url):
    """The other ways to get a picture of the same box: the other VIIRS satellites for the same day, then the
    first satellite for the day before. Each is a day composite from a 13:30 pass; a granule missing from one
    satellite's composite is usually there on another's."""
    import calendar
    m = re.search(r"TIME=(\d{4}-\d{2}-\d{2})", url)
    if not m:
        return []
    out = [url.replace(SNAPSHOT_SATELLITES[0], sat) for sat in SNAPSHOT_SATELLITES[1:] if SNAPSHOT_SATELLITES[0] in url]
    try:
        before = time.strftime("%Y-%m-%d", time.gmtime(calendar.timegm(time.strptime(m.group(1), "%Y-%m-%d")) - 86400))
        out.append(url.replace("TIME=" + m.group(1), "TIME=" + before))
    except (ValueError, OverflowError):
        pass
    return out


def snapshot_premature(url, fetched_at):
    """A Worldview snapshot fetched before its date's afternoon pass was processed is a black tile; it is
    fetched again once the pass should be there (17:00 solar time of the TIME date at the box's longitude)."""
    import time
    if "wvs.earthdata.nasa.gov" not in url:
        return False
    m = re.search(r"TIME=(\d{4}-\d{2}-\d{2})", url)
    b = re.search(r"BBOX=([-\d.]+),([-\d.]+),([-\d.]+),([-\d.]+)", url)
    if not m or not b:
        return False
    try:
        lon = (float(b.group(2)) + float(b.group(4))) / 2
        import calendar
        day0 = calendar.timegm(time.strptime(m.group(1), "%Y-%m-%d"))
    except (ValueError, OverflowError):
        return False
    ready = day0 + SNAPSHOT_READY_HOUR * 3600 - lon / 15.0 * 3600  # the date's afternoon pass processed, as UTC
    return fetched_at < ready


def satellite_snapshot(lat, lon, now=None):
    """A true-colour satellite picture of the area round a point, from NASA Worldview's snapshot service (the
    same GIBS imagery the clouds come from): the latest daytime pass, today's where the afternoon pass has
    been processed for that longitude, else yesterday's."""
    import time
    now = now if now is not None else time.time()
    try:
        lat, lon = float(lat), float(lon)
    except (TypeError, ValueError):
        return ""
    # The date is the place's own solar date, not the UTC one: late in the evening west of Greenwich the UTC
    # date has already turned, and asking for "today" then returned a black tile (no pass processed yet) that
    # the picture cache kept for a fortnight. The afternoon pass is over by about 14:00 solar time, and NASA's
    # near-real-time processing takes three to five hours more, so "today" is safe only from the evening
    # (SNAPSHOT_READY_HOUR); until then the box may be half imaged - the western half still black, as Peru was.
    local = now + lon / 15.0 * 3600
    solar_hour = time.gmtime(local).tm_hour
    day = local if solar_hour >= SNAPSHOT_READY_HOUR else local - 86400
    date = time.strftime("%Y-%m-%d", time.gmtime(day))
    s, n = max(-85, lat - 5), min(85, lat + 5)
    w, e = lon - 7, lon + 7
    return ("https://wvs.earthdata.nasa.gov/api/v1/snapshot?REQUEST=GetSnapshot&TIME=%s&BBOX=%.2f,%.2f,%.2f,%.2f&CRS=EPSG:4326"
            "&LAYERS=VIIRS_NOAA20_CorrectedReflectance_TrueColor,Coastlines_15m&WRAP=day,x&FORMAT=image/jpeg&WIDTH=560&HEIGHT=400" % (date, s, w, n, e))   # WRAP: one value per layer


def storm_image(it):
    """The centre's own graphic for a storm, where it publishes one at a fixed address: NHC's five-day cone
    (Atlantic, eastern and central Pacific), JTWC's warning graphic (everywhere else). GDACS has none."""
    sid, src = str(it.get("id") or ""), it.get("source") or ""
    if src == "NHC" and re.match(r"^(al|ep|cp)\d{6}$", sid, re.I):
        basin = {"al": "AT", "ep": "EP", "cp": "CP"}[sid[:2].lower()]
        return "https://www.nhc.noaa.gov/storm_graphics/%s%s/refresh/%s_5day_cone_with_line_and_wind_sm2+png/" % (basin, sid[2:4], sid.upper())
    if src == "JTWC" and re.match(r"^(wp|io|sh)\d{4}$", sid, re.I):
        return "https://www.metoc.navy.mil/jtwc/products/%s.gif" % sid.lower()
    return satellite_snapshot(it.get("lat"), it.get("lon"))      # GDACS: the satellite's view of where it is


# The flood tiers in the words the chart's key uses. The sources say green/orange/red (GDACS's own scale, MeteoAlarm's
# colours, the NWS levels mapped onto them); a reader sees a watch, a warning, a severe warning.
FLOOD_TIER = {"green": "Watch", "orange": "Warning", "red": "Severe warning"}


def alert_picture(region, regions, alerts, now, memo):
    """The oblast chart for an air raid item: drawn once per (oblast, set of oblasts under alert), so a wave of
    alerts costs one chart per oblast listed and nothing more."""
    try:
        from .charts import alert_chart
        if region["code"] not in memo:
            memo[region["code"]] = alert_chart(region, regions, alerts, now=now)
        path = memo[region["code"]]
    except Exception as e:
        return {"picture_note": "no chart: %s" % str(e)[:80]}
    if not path:
        return {}
    return {"image": "file://" + str(path), "picture_url": "", "picture_note": "The oblast under alert, and the others under alert at the same moment"}


def flood_picture(it, all_floods, now):
    """The flood's locator chart with the latest radar frame, as the bubble's picture fields, or {} when it cannot be drawn.
    The radar index is asked at most every five minutes (radar.read_index caches it); a chart is reused until the
    frame changes, so a flood costs a handful of small tiles every ten minutes while it is listed."""
    if it.get("approx"):
        return {"picture_note": "No chart: none of the warning's areas could be placed (sea areas, or names the map does not know), so its mark sits at the country's centre"}
    try:
        from .charts import flood_chart
        from .radar import frames_of, read_index
        frame = None
        try:
            past, _cast = frames_of(read_index(now), count=1)
            frame = past[0] if past else None
        except Exception:
            frame = None                                          # no radar: the chart without it
        path, note = flood_chart(it, all_floods, frame)
    except Exception as e:
        tb = e.__traceback__
        while tb and tb.tb_next:
            tb = tb.tb_next
        where = " (%s:%d)" % (tb.tb_frame.f_code.co_filename.rsplit("/", 1)[-1], tb.tb_lineno) if tb else ""
        return {"chart_problem": "flood chart: %s%s" % (str(e)[:80], where)}   # collected into the feed's problems by the caller
    if not path:
        return {"chart_pending": True}                             # the run's budget was spent (or no land data): the bubble says so
    where = "the affected area" if it.get("area") else "the place"
    return {"image": "file://" + str(path), "picture_url": "",
            "picture_note": "%s over the coast and rivers%s" % (where[0].upper() + where[1:], " \u00b7 " + note if note else " \u00b7 no radar frame")}


def nearby_words(nearby, days):
    """The chart's dots as one line: '12 in 7 days · 7 attacks, 3 boardings, 2 suspicious · tanker ×5, bulk carrier ×3'.
    The sources name the vessel's type more often than the vessel, so the types are counted where given."""
    if not nearby:
        return ""
    from collections import Counter
    kinds = Counter((n.get("type") or "incident").lower() for n in nearby)
    types = Counter(t for t in ((n.get("vessel_type") or "").strip().lower() for n in nearby) if t and t != "vessel")
    def plural(word, n):
        return "%d %s%s" % (n, word, "" if n == 1 or word.endswith("s") else "s")
    parts = ["%d in %d days" % (len(nearby), days), ", ".join(plural(k, c) for k, c in kinds.most_common(4))]
    if types:
        parts.append(", ".join("%s \u00d7%d" % (t, c) if c > 1 else t for t, c in types.most_common(4)))
    return " \u00b7 ".join(parts)


def facts_for(kind, it, extra=None, units=(0, 0)):
    """What the widget's preview bubble says for one event: [label, value] rows (a value may be ""; the widget
    skips those) and a picture where the source publishes one. `it` is the source's own record; `extra` carries
    what the caller computed (units, people)."""
    extra = extra or {}
    rows, image = [], ""
    if kind == "quake":
        p, c = it.get("properties") or {}, (it.get("geometry") or {}).get("coordinates") or [0, 0, 0]
        rows = [["Magnitude", "%s %.1f" % ((p.get("magType") or "M").replace("ml", "ML").replace("mb", "mb"), float(p.get("mag") or 0))],
                ["Depth", dist_text(float(c[2]), units[0]) if len(c) > 2 and c[2] is not None else ""],
                _at("When", (p.get("time") or 0) / 1000),
                ["Where", _pos(c[1], c[0])],
                ["Felt", "%d reports" % p["felt"] if p.get("felt") else ""],
                ["Intensity", ("%.1f (reported)" % p["cdi"] if p.get("cdi") else "") + (" \u00b7 %.1f (modelled)" % p["mmi"] if p.get("mmi") else "")],
                ["PAGER alert", (p.get("alert") or "").title() if p.get("alert") else ""],
                ["Tsunami", "flagged by the source" if p.get("tsunami") else ""],
                ["Source", (p.get("source") or "USGS") + (" \u00b7 " + p["status"] if p.get("status") else "")]]
    elif kind == "storm":
        rows = [["Class", "%s%s" % (it.get("kind") or "", " \u00b7 category %d" % it["cat"] if it.get("cat") else "")],
                ["Wind", extra.get("wind") or ""],
                ["Position", _pos(it.get("lat"), it.get("lon"))],
                _at("Last fix", time.time() - float(it["hours"]) * 3600) if it.get("hours") is not None else ["Last fix", ""],
                ["Centre", (it.get("source") or "GDACS") + (" \u00b7 cone from JTWC's mean errors" if it.get("cone_estimated") else "")],
                ["Was named", str(it.get("was_named") or "").title() if it.get("was_named") else ""],
                ["In its path", extra.get("ahead") or ""],
                ["Crossed", extra.get("crossed") or ""]]
        image = storm_image(it)
    elif kind == "volcano":
        rows = [["Alert level", "%s%s" % (it.get("level") or "", " (%s)" % it["alert"] if it.get("alert") else "")],
                ["Observatory", it.get("observatory") or "USGS / Smithsonian"],
                ["Ash", ("to FL%s" % it["ash_top_fl"] if it.get("ash_top_fl") else "advisory in force") if it.get("ash_hours") is not None or it.get("ash_top_fl") else ""],
                _at("Ash advisory", time.time() - float(it["ash_hours"]) * 3600) if it.get("ash_hours") is not None else ["Ash advisory", ""],
                ["Status", it.get("status") or ""],
                ["Position", _pos(it.get("lat"), it.get("lon"))]]
    elif kind == "fire":
        rows = [["Alert", (it.get("alert") or "").title() if it.get("alert") else ""],
                ["Area", extra.get("area") or ""],
                ["Contained", "%d %%" % it["contained"] if it.get("contained") is not None else ""],
                ["Stage", it.get("stage") or ""],
                ["Personnel", str(it["personnel"]) if it.get("personnel") else ""],
                ["Region", it.get("region") or ""],
                ["Detections", extra.get("detections") or ""],
                ["Fire power", extra.get("frp") or ""],
                ["Position", _pos(it.get("lat"), it.get("lon"))]]
    elif kind == "flood":
        # an office's alerts folded into one item: its times are the envelope (the newest issue, the earliest
        # start, the latest end), and the labels say so rather than pass one alert's times off as the event's
        many = (it.get("count") or 0) > 1
        rows = [["Level", FLOOD_TIER.get(it.get("alert") or "", (it.get("alert") or "").title())],   # the chart's words: watch, warning, severe
                ["Event", it.get("event") or ""],
                ["Area", it.get("name") or ""],
                ["Issued by", extra.get("by") or ""],
                ["Alerts", "\n".join("\u2022 %s \u00b7 %s%s%s" % (e["event"], _places_word(e.get("counties", 0), e.get("unit") or "counties"),
                                                          " \u00b7 %d alerts" % e["count"] if e.get("count", 0) > 1 else "",
                                                          " \u00b7 until " + clock(e["until"], "%a") if e.get("until") else "")
                                     for e in it.get("events") or []) if len(it.get("events") or []) > 1 else ""],
                _at("Latest issued" if many else "Issued", it.get("issued")) if it.get("issued") and it.get("issued") != it.get("onset") else ["Issued", ""],
                _at("First from" if many else "From", it.get("onset")),
                _at("Last until" if many else "Until", it.get("until")),
                _duration(it.get("onset"), it.get("until")),
                ["People exposed", extra.get("people") or ""],
                ["Worst alert" if many else "Headline", it.get("headline") or ""]]
        from .charts import FLOOD_TONE
        places = [str(p) for p in (it.get("places") or []) if p]
        events = [e for e in (it.get("events") or []) if e.get("places")]
        if len(events) > 1:
            # one list for every level, worst first, with a heading line per level (its map colour as a leading
            # "#rrggbb", which the widget draws as a dot, and its count); a county under a warning and a watch is
            # listed under the warning only - where it stands now. One box in the bubble, however many levels.
            listed, lines, total = set(), [], 0
            for e in events:
                mine = [c for c in e["places"] if c not in listed]
                listed.update(mine)
                if mine:
                    unit = e.get("unit") or "counties"
                    word = unit[:-1] if len(mine) == 1 and unit != "counties" else "county" if len(mine) == 1 else unit
                    lines.append("#%02x%02x%02x %s \u00b7 %d %s" % (FLOOD_TONE.get(e.get("alert") or "green", FLOOD_TONE["green"]) + (e["event"], len(mine), word)))
                    lines += ["\u2022 " + c for c in mine]
                    total += len(mine)
            if lines:
                rows.append(["%d %s" % (total, (it.get("unit") or "counties") if total != 1 else "area"), "\n".join(lines)])
        elif places:
            unit = (it.get("unit") or "counties") if it.get("source") in (None, "nws") else "areas"
            rows.append(["%d %s" % (len(places), unit[:-1] if unit.endswith("s") and len(places) == 1 and unit != "counties" else "county" if len(places) == 1 else unit), "\u2022 " + "\n\u2022 ".join(places)])
    elif kind == "tsunami":
        rows = [["Bulletin", it.get("event") or ""],
                ["Severity", (it.get("severity") or "").title() if it.get("severity") else ""],
                ["Centre", it.get("centre") or ""],
                ["Earthquake", "M%.1f %s" % (it["mag"], it.get("location") or "") if it.get("mag") else ""],
                ["Areas", ", ".join(it.get("areas") or [])],
                _at("Sent", it.get("sent"))]
    elif kind == "maritime":
        rows = [["Incident", "%s%s%s" % (it.get("type") or "", " \u00b7 %s %s" % (it.get("issuer") or "UKMTO", it["number"]) if it.get("number") else "", " \u00b7 %s" % it["category"] if it.get("category") else "")],
                ["Area", it.get("place") or ""],
                ["Vessel", " ".join(x for x in (it.get("vessel_type"), ("\u201c%s\u201d" % it["vessel"]) if it.get("vessel") else "",
                                                ("(%s)" % it["flag"]) if it.get("flag") else "", ("IMO %s" % it["imo"]) if it.get("imo") else "") if x)],
                ["UKMTO rating", "%s pin \u00b7 UKMTO's own grading of the report; the map's colour goes by the kind of incident" % it["pin"].lower() if it.get("pin") else ""],
                ["Pirate control", "yes, vessel taken" if it.get("pirate_control") else ""],
                ["Crew held", str(it["crew_held"]) if it.get("crew_held") else ""],
                ["Position", _pos(it.get("lat"), it.get("lon")) or ("not shown" if it.get("pos_note") else "")],
                ["Note", it.get("pos_note") or ""],
                _at("When", it.get("when")),
                _at("Published", it.get("published")) if it.get("published") and abs(float(it["published"]) - float(it["when"])) > 1800 else ["Published", ""],
                ["Nearby", (extra or {}).get("nearby") or ""],
                ["Report", it.get("text") or ""],
                ["Source", {"MDAT-GoG": "MDAT-GoG \u00b7 French and Royal Navies (SEVERINE)", "ReCAAP": "ReCAAP ISC \u00b7 Singapore"}.get(it.get("issuer"), "UKMTO \u00b7 Royal Navy \u00b7 Crown copyright")]]
    elif kind == "alert":
        rows = [["Alert", ", ".join(it.get("types") or ["air raid"]).capitalize()],
                ["Region", extra.get("region") or ""],
                ["Places", ", ".join(it.get("places") or [])],
                _at("Since", it.get("since")),
                _at("Ended", it.get("ended"))]
    elif kind == "launch":
        rows = [["Rocket", it.get("rocket") or ""],
                ["Mission", it.get("mission") or it.get("name") or ""],
                ["Orbit", it.get("orbit") or ""],
                ["Provider", it.get("provider") or ""],
                ["Pad", ", ".join(x for x in (it.get("pad"), it.get("site")) if x)],
                *((extra or {}).get("zones") or []),                  # the Coast Guard's / FAA's closed areas for this flight
                _at("When", it.get("net")),
                ["Outcome" if it.get("past") else "Status", it.get("status_name") or it.get("status") or ""],
                ["Webcast", "live now" if it.get("webcast_live") else ""]]
        image = it.get("image") or ""
    elif kind == "tfr":
        areas = it.get("areas") or []
        alts = []
        for a in areas:
            if a.get("altitude") and a["altitude"] not in alts:
                alts.append(a["altitude"])
        rows = [["Type", it.get("type") or ""],
                ["Launch", it.get("launch") or ""],
                ["Place", ", ".join(x for x in (it.get("region"), it.get("state")) if x)],
                ["Altitude", "; ".join(a[0].upper() + a[1:] for a in alts)],
                ["Areas", "%d (%s)" % (len(areas), ", ".join(a.get("label") or "?" for a in areas)) if len(areas) > 1 else ""],
                _at("From", it.get("first")),
                _at("Until", it.get("last")),
                _duration(it.get("first"), it.get("last")),
                ["NOTAM", ("FDC %s \u00b7 FAA" % " + ".join(it.get("notams") or [it["notam"]])) if it.get("notam") else ""],
                ["Notice", it.get("text") or ""]]                    # the NOTAM as the FAA wrote it, whole (a LONG_FACTS row)
    return {"facts": [row for row in rows if row[1]], "image": image}


# ------------------------------------------------------------------ feed -----
def fold_tfrs(zones):
    """The FAA issues one NOTAM per strip: Coyote Wells, CA has 6/2652 and 6/2656 for two stretches of the border,
    same kind, same place, same dates. One row each is two rows that say the same thing, so restrictions of one
    kind and place whose windows match within an hour fold into one - every area kept (re-lettered), every NOTAM
    number listed, the chart drawing them all. Pasadena's two are different days and stay two."""
    out, by_key = [], {}
    for z in sorted(zones, key=lambda z: (z.get("notam") or z.get("id") or "")):
        key = (z.get("raw_type"), (z.get("name") or "").strip().lower(), round((z.get("first") or 0) / 3600), round((z.get("last") or 0) / 3600))
        m = by_key.get(key)
        if m is None:
            m = by_key[key] = dict(z, areas=list(z.get("areas") or []), notams=[z.get("notam")] if z.get("notam") else [])
            out.append(m)
            continue
        for a in z.get("areas") or []:
            m["areas"].append(dict(a, label=chr(ord("A") + len(m["areas"])) if len(m["areas"]) < 26 else a.get("label")))
        if z.get("notam"):
            m["notams"].append(z["notam"])
        m["issued"] = max(m.get("issued") or 0, z.get("issued") or 0)
        m["id"] = "tfr:" + "+".join(m["notams"]) if m["notams"] else m["id"]
    return out


RENEW_AFTER = 15 * 60                                       # a wallpaper read older than this is renewed by a widget refresh


def renew_wallpaper_reads(now):
    """Start the helper's own `hazards` and `tfrs` reads in the background when their files are stale, so the widget's
    refresh does not wait an hour for the wallpaper's clock. Returns the seconds the widget should wait before asking
    again (0 when nothing was started). The runs are detached: the feed answers now, they finish on their own."""
    import subprocess
    import sys
    from .faa_tfr import TFRS
    from .hazards import ZONES
    started = 0
    for name, path in (("hazards", ZONES), ("tfrs", TFRS)):
        try:
            fresh = path.exists() and now - path.stat().st_mtime < RENEW_AFTER
        except OSError:
            fresh = False
        if fresh:
            continue
        lock = path.with_suffix(".renewing")
        try:
            if lock.exists() and now - lock.stat().st_mtime < 300:
                continue                                        # a renewal from the last few minutes is still running
            lock.touch()
            subprocess.Popen([sys.executable, str(PKG / "helper" / "livemap-helper.py"), name, "--max-age", "0.2"],
                             stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True)
            started += 1
        except (OSError, ValueError):
            continue
    return 90 if started else 0


def cmd_feed(args):
    """The newest events across every source, with a link each, for the companion widget. Everything comes
    from the caches the wallpaper already keeps, plus one small USGS request (cached 5 min)."""
    import time
    now, items, problems = time.time(), [], []
    trace = {"data": str(DATA), "feed": getattr(args, "feed", None), "on_map": bool(getattr(args, "on_map", False)), "renew": bool(getattr(args, "renew", False))}   # what this run saw, for the widget's journal line
    units = read_units()                            # the wallpaper's Units (distance, speed) choices
    # earthquakes (the merged USGS + EMSC list the layer reads; cached 5 min)
    try:
        # "On the map": the map's own feed (its magnitude floor), so the widget lists the quakes the map draws and
        # no others; "All events": the widget's own setting
        qfeed = (read_layers_str("quake_feed") or args.feed) if getattr(args, "on_map", False) else args.feed
        qfeatures, qproblems = quakes_cached(qfeed, read_layers_int("quake_sources", 3))
        problems += qproblems
        try:
            # the lookups go to the biggest quakes first, then the newest: a day of M2.5s must not queue ahead of the M4.8 people hover
            qpics = quake_pictures([(f.get("id"), ((f.get("properties") or {}).get("time") or 0) / 1000)
                                    for f in sorted(qfeatures, key=lambda f: (-((f.get("properties") or {}).get("mag") or 0), -((f.get("properties") or {}).get("time") or 0)))])
        except Exception as e:
            qpics, _ = {}, problems.append("quake pictures: %s" % e)
        for f in qfeatures:
            p, c = f.get("properties") or {}, (f.get("geometry") or {}).get("coordinates") or [0, 0]
            items.append({"kind": "quake", "when": p.get("time", 0) / 1000, "title": "M%.1f \u00b7 %s" % (p.get("mag") or 0, p.get("place") or ""),
                          "detail": p.get("source") or "USGS", "url": p.get("url") or "", "lat": c[1], "lon": c[0], "level": 3 if (p.get("mag") or 0) >= 6 else 2 if (p.get("mag") or 0) >= 5 else 1,
                          "key": "quake:%s" % (f.get("id") or p.get("code") or "%s,%s" % (c[0], c[1])), **facts_for("quake", f, None, units),
                          "image": qpics.get(str(f.get("id") or ""), "") or (satellite_snapshot(c[1], c[0], now) if (p.get("mag") or 0) >= SNAPSHOT_MIN_MAG else ""),
                          "picture_note": "USGS ShakeMap: modelled shaking intensity" if qpics.get(str(f.get("id") or ""))
                                          else "Satellite view of the area; no ShakeMap - USGS models the shaking of quakes above about M5.5 and of those felt on land" if (p.get("mag") or 0) >= SNAPSHOT_MIN_MAG
                                          else ""})
    except Exception as e:
        problems.append("quakes: %s" % e)
    # remembered events: storms, volcanoes, fires (first seen / changed)
    flood_items = []                                           # (widget item, source record) of every flood, for the pictures
    try:
        mem = json.loads(EVENTS.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        mem = {}
    fire_focus = read_fire_focus()                  # and its Wildfire focus
    flood_level = read_flood_level()                # and its flood filter
    for kind, url_of, title_of in (
            ("storm", lambda it: "https://www.gdacs.org/report.aspx?eventid=%s&eventtype=TC" % it.get("id", ""),
             lambda it: "%s \u00b7 %s%s \u00b7 %s%s%s" % (it.get("name", "?"), it.get("kind", ""), " cat %d" % it["cat"] if it.get("cat") else "", wind_text(float(it.get("wind") or 0), units[1]),
                                                           " \u00b7 was %s" % str(it["was_named"]).title() if it.get("was_named") else "",
                                                           " \u00b7 " + impact_text(it["impact"]) if it.get("impact") else "")),
            ("volcano", lambda it: "https://volcano.si.edu/search_volcano.cfm?keyword=%s" % urllib.request.quote(it.get("name", "")),
             lambda it: "%s \u00b7 %s%s" % (it.get("name", "?"), (it.get("level") + " (" + it.get("alert", "") + ")") if it.get("alert") else "new eruption" if it.get("status") == "new" else "active",
                                            " \u00b7 ash to FL%s" % it["ash_top_fl"] if it.get("ash_top_fl") else " \u00b7 ash advisory" if it.get("ash_hours") is not None else "")),
            ("fire", lambda it: "https://www.gdacs.org/report.aspx?eventid=%s&eventtype=WF" % it.get("id", ""),
             lambda it: "%s \u00b7 %s \u00b7 %s" % (it.get("name", "?"), it.get("alert", ""), area_text(float(it.get("area_ha") or 0), units[0]))),
            ("flood", lambda it: "https://www.gdacs.org/report.aspx?eventid=%s&eventtype=FL" % it.get("id", ""),
             lambda it: "%s \u00b7 %s flood%s" % (it.get("name", "?"), it.get("alert", ""), " \u00b7 " + people_text(it["people"]) if it.get("people") else ""))):
        for key, e in (mem.get(kind) or {}).items():
            it = e.get("item") or {}
            if not it:
                continue
            when = e.get("changed") or e.get("first")
            if when is None:
                continue
            title = title_of(it) + (" \u00b7 was %s" % e.get("was") if e.get("changed") and e.get("was") else " \u00b7 new")
            ev = {"kind": kind, "when": when, "title": title, "detail": "GDACS" if kind != "volcano" else ("Smithsonian / " + ({"GeoNet": "GeoNet", "JMA": "JMA"}.get(it.get("observatory"), "USGS")) + (" / VAAC" if it.get("ash_hours") is not None else "")),
                  "url": url_of(it), "lat": it.get("lat"), "lon": it.get("lon"), "key": "%s:%s:%s" % (kind, key, int(when)),
                  "level": 3 if it.get("alert") in ("red",) or it.get("cat", 0) >= 3 else 2 if it.get("alert") == "orange" or it.get("cat", 0) >= 1 or it.get("status") == "new" else 1}
            if kind == "fire" and fire_focus >= 1 and it.get("alert") not in ("orange", "red"):
                continue                                   # Wildfire focus: only the events GDACS rates on the people exposed
            if kind == "flood" and ["green", "orange", "red"].index(it.get("alert") or "green") < flood_level:
                continue                                   # the wallpaper's flood filter (green floods are a basin's seasonal high water)
            if kind == "storm" and it.get("impact"):   # the facilities it crossed and those in its path, for the widget
                ev["facilities"] = {"crossed": it["impact"].get("crossed") or [], "ahead": it["impact"].get("ahead") or []}
            ex = {}
            if kind == "storm":
                ex = {"wind": wind_text(float(it.get("wind") or 0), units[1]) + (" (peak)" if it.get("wind_is_peak") else " sustained"),
                      "ahead": ", ".join(str(x.get("name") or x) for x in ((it.get("impact") or {}).get("ahead") or [])[:6]),
                      "crossed": ", ".join(str(x.get("name") or x) for x in ((it.get("impact") or {}).get("crossed") or [])[:6])}
            elif kind == "fire":
                ex = {"area": area_text(float(it.get("area_ha") or 0), units[0])}
            elif kind == "flood":
                ex = {"by": "GDACS", "people": people_text(it["people"]) if it.get("people") else ""}
            ev.update(facts_for(kind, it, ex))
            if kind == "flood":
                flood_items.append((ev, it))
            items.append(ev)
    # named fire incidents (NIFC, CWFIS, EFFIS: the sources the wallpaper has on; cached half an hour)
    try:
        bits = read_fire_sources()
        for src, bit in (("nifc", 4), ("cwfis", 8), ("effis", 16)):
            if not (bits & bit):
                continue
            data, _h, _e = incidents_cached(src, 30)
            for it in data or []:
                active = it.get("stage") in ("out of control", "being held") or (it.get("contained") is not None and it["contained"] < 100) or (src == "effis" and (it.get("days") or 99) < 7)
                big = it["area_ha"] >= 1000 or it.get("personnel", 0) >= 100 or it.get("stage") == "out of control"
                if fire_focus > 0 and not big:
                    continue
                parts = [it["name"], area_text(float(it["area_ha"]), units[0])]
                if it.get("contained") is not None:
                    parts.append("%d %% contained" % it["contained"])
                elif it.get("stage"):
                    parts.append(it["stage"])
                if it.get("personnel"):
                    parts.append("%d personnel" % it["personnel"])
                items.append({"kind": "fire", "when": now - (it.get("hours") or 0) * 3600, "title": " \u00b7 ".join(parts),
                              "detail": "%s%s" % (src.upper(), " \u00b7 " + it["region"] if it.get("region") else ""), "url": it.get("url", ""),
                              "lat": it["lat"], "lon": it["lon"], "key": it["id"],
                              "level": 3 if active and it["area_ha"] >= 10000 else 2 if active and big else 1,
                              **facts_for("fire", it, {"area": area_text(float(it["area_ha"]), units[0])})})
    except Exception as e:
        problems.append("incidents: %s" % e)
    # air raid alerts: the wallpaper's minute-by-minute cache when fresh (it carries the token's detail), else the mirror
    try:
        f = DATA / "last-air-alerts.json"
        aa = None
        try:
            c = json.loads(f.read_text(encoding="utf-8"))
            if now - c.get("at", 0) < 180:
                aa = c["data"]
        except (OSError, ValueError, KeyError):
            pass
        if aa is None:
            aa, _h, _e = last_good("air-alerts", lambda: fetch_air_alerts(""))
        regions_all = ua_regions()
        names = {r["code"]: r for r in regions_all}
        alert_pictures = {}
        for code, a in ((aa or {}).get("alerts") or {}).items():
            r = names.get(code)
            if not r or a.get("status") == "N":
                continue
            if a.get("status") == "C":
                items.append({"kind": "alert", "when": a.get("ended") or now, "title": "All clear \u00b7 %s" % r["name"], "detail": "the alert ended" + (" after " + _age((a.get("ended") or now) - a["since"]) if a.get("since") else ""),
                              "url": "https://alerts.in.ua/en", "lat": r["lat"], "lon": r["lon"], "level": 1, "nonew": True, "key": "clear:%s:%d" % (code, int(a.get("ended") or now))})
                continue
            kinds = a.get("types") or ["air raid"]
            severe = any(k != "air raid" for k in kinds)
            items.append({"kind": "alert", "when": a.get("since") or now, "title": "%s \u00b7 %s%s" % (", ".join(kinds).capitalize(), r["name"], " (part)" if a.get("status") == "P" else ""),
                          "detail": ("alerts.in.ua" if (aa or {}).get("source") != "mirror" else "mirror, oblast level") + (" \u00b7 " + ", ".join(a["places"]) if a.get("places") else "") + ("" if a.get("since") else " \u00b7 on since before the first look"),
                          "nonew": not a.get("since"), "url": "https://alerts.in.ua/en",
                          "lat": r["lat"], "lon": r["lon"], "level": 3 if severe else 2, "key": "alert:%s:%d" % (code, int(a.get("since") or now)),
                          **facts_for("alert", a, {"region": r["name"]}), **alert_picture(r, regions_all, (aa or {}).get("alerts") or {}, now, alert_pictures)})
    except Exception as e:
        problems.append("air alerts: %s" % e)
    # NWS flood alerts (the wallpaper's cache; fetched when it is more than 10 minutes old)
    try:
        nws, _note = official_floods(read_layers_int("flood_sources", 15), 10)
        if not read_layers_flag("nws_each"):
            nws = group_nws(nws or [])
        for a in nws or []:
            if ["green", "orange", "red"].index(a["alert"]) < flood_level:
                continue
            flood_items.append((None, a))
            # the row's time is when the alert was issued (its news), so "Newest first" means that; one that has not
            # started yet says so after the source: "NWS · from Tue 12:00 · until Tue 18:00"
            starts = a.get("onset") if (a.get("onset") or 0) > now + 600 else None
            items.append({"kind": "flood", "when": a.get("issued") or a.get("onset") or now, "title": "%s \u00b7 %s" % (a.get("title_event") or a["event"], a["name"]),
                          "detail": "%s%s%s%s" % ({"meteoalarm": "MeteoAlarm", "eccc": "Environment Canada", "ea": "Environment Agency"}.get(a.get("source"), "NWS"), "" if a.get("count") or a.get("source") not in (None, "nws") else " " + a["office"],
                                                   " \u00b7 from " + clock(starts, "%a") if starts else "",
                                                   " \u00b7 until " + clock(a["until"], "%a") if a.get("until") else ""),
                          "url": a["url"], "lat": a["lat"], "lon": a["lon"], "level": 3 if a["alert"] == "red" else 2 if a["alert"] == "orange" else 1, "key": a["id"],
                          **facts_for("flood", a, {"by": {"meteoalarm": "MeteoAlarm", "eccc": "Environment Canada", "ea": "Environment Agency"}.get(a.get("source"), "NWS" + (" " + a["office"] if a.get("office") else ""))})})
            flood_items[-1] = (items[-1], a)
    except Exception as e:
        problems.append("nws floods: %s" % e)
    # every flood's picture: its area over the coast and rivers, the rain now; drawn after both lists so the
    # neighbours are known (the other floods in view are marked)
    try:
        all_floods = [src for _ev, src in flood_items]
        from .charts import flood_chart_cached
        drawn = 0
        order = sorted(flood_items, key=lambda t: (-(t[0] or {}).get("level", 0), -((t[0] or {}).get("when") or 0)))   # the worst, then the newest
        for ev, src in order:
            if ev is None or ev.get("image"):
                continue
            if not flood_chart_cached(src) and drawn >= 8:
                continue                                           # eight new charts a run (each a handful of radar tiles); the rest next time
            if not flood_chart_cached(src):
                drawn += 1
            pic = flood_picture(src, all_floods, now)
            if pic.get("chart_problem"):
                if pic["chart_problem"] not in problems:
                    problems.append(pic["chart_problem"])
                pic = {}
            ev.update(pic)
            if placed(src):
                lat0, lon0 = float(src["lat"]), float(src["lon"])
                within = [n for n in all_floods if n is not src and placed(n)
                          and 111 * ((float(n["lat"]) - lat0) ** 2 + (((float(n["lon"]) - lon0 + 180) % 360 - 180) * math.cos(math.radians(lat0))) ** 2) ** 0.5 < 500]
                if within:
                    worst = max(within, key=lambda n: ["green", "orange", "red"].index(str(n.get("alert") or "green")))
                    unit, km_per = _distance_unit()
                    ev.setdefault("facts", []).append(["Nearby", "%d other flood%s within %d %s%s" % (len(within), "" if len(within) == 1 else "s", round(500 / km_per, -1), unit,
                                                                   " \u00b7 worst a %s" % FLOOD_TIER.get(str(worst.get("alert")), str(worst.get("alert"))).lower() if len(within) > 1 or worst.get("alert") != src.get("alert") else "")])
    except Exception as e:
        problems.append("flood charts: %s" % e)
    # tsunami bulletins (the wallpaper's cache; fetched when it is more than 5 minutes old)
    try:
        ts, _h, _e = tsunami_cached(5)
        for e in (ts or {}).get("events", []):
            what = ("Threat ended" if e.get("ended") else e["event"].replace("Message", "").strip()) if e["level"] > 0 or e.get("ended") else "Tsunami evaluated, no threat"
            items.append({"kind": "tsunami", "when": e["sent"], "title": "%s · %s%s" % (what, "M%.1f " % e["mag"] if e.get("mag") else "", e.get("location") or ""),
                          "detail": "%s · %s" % (e["centre"], (", ".join(e["areas"][:4]) + (", +%d" % (len(e["areas"]) - 4) if len(e["areas"]) > 4 else "")) if e.get("areas") else ("bulletin %s" % (e.get("severity") or "").lower() if e["level"] <= 0 else e["event"])),
                          "url": e["url"], "lat": e["lat"], "lon": e["lon"], "level": 3 if e["level"] >= 2 and e["active"] else 2 if e["level"] > 0 and e["active"] else 1,
                          "nonew": e["level"] <= 0 and not e.get("ended"), "key": "tsunami:%s:%s" % (e["centre"], e["incident"]), **facts_for("tsunami", e)})
    except Exception as e:
        problems.append("tsunami: %s" % e)
    # maritime incidents (UKMTO, the wallpaper's cache; fetched when it is more than 15 minutes old)
    try:
        mi, _h, _e = maritime_cached(15)
        if _e and not mi:
            problems.append("maritime: %s" % _e)
        for pr in (mi or {}).get("problems") or []:
            problems.append("maritime: %s" % pr)
        days = read_layers_int("maritime_days", 14)
        shown = [it for it in (mi or {}).get("incidents", []) if now - it["when"] <= max(1, days) * 86400]
        try:                                                   # ReCAAP names the ship: her photograph, when Commons has one
            ships = ship_pictures([(it.get("imo"), it.get("vessel")) for it in shown if it.get("imo")])
        except Exception as e:                                 # noqa: BLE001
            ships, _ = {}, problems.append("ship pictures: %s" % e)
        from .charts import maritime_chart
        for it in shown:
            what = it["type"] + (" \u00b7 vessel taken" if it.get("pirate_control") else "")
            photo = ships.get(re.sub(r"\D", "", str(it.get("imo") or "")))
            picture = {"image": photo["image"], "picture_note": "%s%s" % (("\u201c%s\u201d%s \u00b7 " % (it["vessel"], " (%s)" % photo["former"] if photo.get("former") else "")) if it.get("vessel") else "", photo.get("credit") or "Wikimedia Commons"),
                       "picture_url": photo.get("page") or ""} if photo else {}
            if not picture:                                        # no ship to show: the locator chart, the week's incidents around this one
                try:
                    chart = maritime_chart(it, shown, max(1, days), text=getattr(args, "text", 2))
                except Exception as e:                             # noqa: BLE001 - a chart is a nicety
                    chart, _ = None, problems.append("maritime chart: %s" % e)
                if chart:
                    picture = {"image": "file://" + str(chart), "picture_url": "",
                               "picture_note": "The coast around the report, with the other incidents of the last %d days nearby (the map's own window)" % days}
                elif not placed(it):                               # the bubble says why there is no chart, rather than nothing
                    picture = {"no_chart": "No chart: the report gives no position (its mark sits at the area's centre)"}
                else:
                    picture = {"no_chart": "No chart this time: it could not be drawn (the next refresh tries again)"}
            nearby = [n for n in shown if n is not it and placed(it) and placed(n)
                      and abs(float(n["lat"]) - float(it["lat"])) < 4.2 and abs((float(n["lon"]) - float(it["lon"]) + 180) % 360 - 180) < 7]
            items.append({"kind": "maritime", "when": it["when"], "title": "%s \u00b7 %s" % (what, it.get("place") or "at sea"),
                          "detail": ("%s \u00b7 MDAT-GoG" % (it.get("category") or "Gulf of Guinea")) if it.get("issuer") == "MDAT-GoG"
                                    else "%s%s \u00b7 %s %s" % (it.get("vessel_type") or "vessel", (" \u00b7 %s" % it["category"] if it.get("category") else ""),
                                                                it.get("issuer") or "UKMTO", it.get("number") or ""),
                          "url": it["url"], "lat": it["lat"], "lon": it["lon"], "level": it["level"], "nonew": it["level"] <= 1 and it["type"].lower() == "advisory",
                          "key": "maritime:%s" % it["id"], **facts_for("maritime", it, {"nearby": nearby_words(nearby, days)}), **picture})      # the photo after facts_for's empty image
    except Exception as e:
        problems.append("maritime: %s" % e)
    # satellite fire clusters that need attention (the helper's rating; the wallpaper's cache, nothing extra fetched when fresh).
    # Only when the wallpaper shows wildfires with the hotspot source on: the FIRMS files are 5-20 MB every three hours,
    # and the widget used to fetch them with Wildfires off, against the README's "a few hundred KB an hour".
    shown = read_layers()
    hotspots_on = fire_focus < 2 and (shown is None or "fires" in shown) and bool(read_fire_sources() & 2)
    try:
        fires_now, _h, _e = last_good("fires", fetch_fires) if hotspots_on else (None, None, None)
        for c in rate_hotspots(cluster_hotspots(fetch_hotspots()), fires_now or []) if hotspots_on else []:
            if c["tier"] < 2 or (fire_focus == 1 and not c.get("people")):
                continue
            items.append({"kind": "fire", "when": now - c["hours"] * 3600, "title": "Fire hotspots \u00b7 %s \u00b7 %s" % (c["why"], "%.1f GW" % (c["frp"] / 1000) if c["frp"] >= 1000 else "%d MW" % c["frp"]),
                          "detail": "NASA FIRMS %s \u00b7 %d detections" % (hotspot_source(), c.get("raw", c["n"])), "url": "https://firms.modaps.eosdis.nasa.gov/map/#d:24hrs;@%.2f,%.2f,7z" % (c["lon"], c["lat"]),
                          "lat": c["lat"], "lon": c["lon"], "level": 2, "key": "hot:%d,%d" % (int(c["lat"] // 0.5), int(c["lon"] // 0.5)),
                          **facts_for("fire", c, {"detections": "%d, %s" % (c.get("raw", c["n"]), c["why"]), "frp": "%.1f GW" % (c["frp"] / 1000) if c["frp"] >= 1000 else "%d MW" % c["frp"]})})
    except Exception as e:
        problems.append("hotspots: %s" % e)
    # launches, with the hazard notices the map keeps for them (hazard-zones.json). The notices and the flight
    # restrictions are the wallpaper's hourly reads; a refresh by hand renews them too when they are over 15 minutes
    # old - in the background, since they take a while - and asks the widget to look again in a minute and a half
    again_in = renew_wallpaper_reads(now) if getattr(args, "renew", False) else 0
    try:
        from .hazards import ZONES, zones_for_launch
        try:
            zones_now = json.loads(ZONES.read_text(encoding="utf-8")).get("zones", [])
        except (OSError, ValueError):
            zones_now = []
        seen_launches = set()
        for L in fetch_launches():
            if L["id"] in seen_launches:
                continue
            seen_launches.add(L["id"])
            past = L["net"] <= now - 1800                          # lifted off (or should have): listed a day with the outcome
            if not (now - 86400 < L["net"] < now + 7 * 86400):
                continue
            if past and not L.get("past") and L.get("status") not in ("Success", "Failure", "Partial Failure"):
                continue                                           # an upcoming record whose time slipped past: not a launch yet
            outcome = {"Success": "success", "Failure": "failure", "Partial Failure": "partial failure"}.get(L.get("status"), (L.get("status_name") or "").lower())
            zone_rows, zones_live = zones_for_launch(L, zones_now, now) if zones_now else ([], 0)
            items.append({"kind": "launch", "when": L["net"], "title": "%s \u00b7 %s" % (L["rocket"], L["mission"] or L["name"]),
                              "detail": ("lifted off \u00b7 %s \u00b7 " % outcome if past else "") + "%s \u00b7 %s" % (L["provider"], L["site"])
                                        + (" \u00b7 %d hazard area%s live" % (zones_live, "" if zones_live == 1 else "s") if zones_live else ""),
                              "url": L.get("page") or (L.get("videos") or [{}])[0].get("url") or "https://spacelaunchnow.me/launch/upcoming",
                              "lat": L["lat"], "lon": L["lon"], "level": 1 if past else 3 if L["net"] - now < 900 else 2 if L["net"] - now < 3600 else 1, "future": not past,
                              "videos": L.get("videos") or [], "webcast_live": L.get("webcast_live", False), "status": L.get("status", ""),
                              "key": "launch:%s" % L["id"], **facts_for("launch", L, {"zones": zone_rows})})
    except Exception as e:
        problems.append("launches: %s" % e)
    # space debris areas no launch in the list claims (an uncontrolled re-entry, a foreign stage, a launch The Space
    # Devs lists under another name): a row of their own under Launches, so a strip on the map is never nameless
    try:
        from .hazards import ZONES as _ZONES, SOURCE_WORDS
        zs = json.loads(_ZONES.read_text(encoding="utf-8")).get("zones", []) if _ZONES.exists() else []
        from .charts import debris_chart
        debris_budget = [4]                                        # four new charts a run; the rest next time
        for z in zs:
            if z.get("kind") != "reentry":
                continue
            windows = sorted(w for a in z.get("areas", []) for w in a.get("windows", []))
            if not windows:
                continue
            lo, hi = windows[0][0], max(w[1] for w in windows)
            if hi < now - 3600 or lo > now + 3 * 86400 or z.get("net"):
                continue                                           # over, far off, or tied to a launch (its bubble has the row)
            who = " + ".join(SOURCE_WORDS.get(x["source"], x["source"]) for x in z.get("sources", []))
            live = any(w[0] <= now <= w[1] for w in windows)
            # a notice is often a series of windows (a daily slot for a month): say which one is on or next
            nxt = next((w for w in windows if w[0] > now), None)
            when_word = ("live \u00b7 " if live else "next %s \u00b7 " % clock(nxt[0], "%a") if nxt else "from %s \u00b7 " % clock(lo, "%a"))
            series = []
            if len(windows) > 1:
                starts = {clock(w[0]) for w in windows}
                ends = {clock(w[1]) for w in windows}
                daily = len(starts) == 1 and len(ends) == 1 and len(windows) >= 3
                each = _span(windows[0][0], windows[0][1])
                series.append(["Windows", "%d windows%s%s" % (len(windows), " \u00b7 daily %s\u2013%s" % (next(iter(starts)), next(iter(ends))) if daily else "", " \u00b7 %s each" % each if each and daily else "")])
                on = next((w for w in windows if w[0] <= now <= w[1]), None)
                if on:
                    series.append(_at("This window", on[0], " \u00b7 until %s" % clock(on[1])))
                elif nxt:
                    series.append(_at("Next window", nxt[0], " \u00b7 until %s" % clock(nxt[1])))
            ring = z["areas"][0].get("ring") or [[0, 0]]
            pic = ""
            try:                                                   # the sea chart of the strips, like a maritime incident's
                path = debris_chart(z, now, text=getattr(args, "text", 2), budget=debris_budget)
                if path:
                    pic = "file://" + str(path)
            except Exception as e:                                 # noqa: BLE001 - a chart is a nicety
                msg = "debris chart: %s" % str(e)[:80]
                if msg not in problems:
                    problems.append(msg)
            items.append({"kind": "launch", "when": z.get("issued") or lo, "title": "Space debris \u00b7 %s" % (z.get("region") or "open ocean"),
                          "detail": ("%s \u00b7 " % who) + when_word + "until %s" % (time.strftime("%a %d %b", time.localtime(hi)) if hi - now > 6 * 86400 else clock(hi, "%a")) + (" \u00b7 notice for an earlier date" if z.get("slipped") else ""),
                          "url": next((x.get("url") for x in z.get("sources", []) if x.get("url")), "https://msi.nga.mil/NavWarnings"),
                          "lat": ring[len(ring) // 2][0], "lon": ring[len(ring) // 2][1], "level": 2 if live else 1, "future": not live,
                          "key": "debris:%s" % z.get("id"), "image": pic, "picture_url": "", "chart_pending": not pic,
                          "picture_note": "The sea around the hazard areas, in the launch layer's colour" if pic else "",
                          "facts": [["What", "A hazard area for falling space debris: where a spent rocket stage or a re-entering object is expected to come down"],
                                    ["Source", " \u00b7 ".join("%s %s" % (SOURCE_WORDS.get(x["source"], x["source"]), x.get("ref", "")) for x in z.get("sources", []))],
                                    _at("From", lo), _at("Until", hi), _duration(lo, hi)] + series + [
                                    ["Areas", str(len(z.get("areas", [])))]]})
    except Exception as e:
        problems.append("debris areas: %s" % e)
    # flight restrictions (the wallpaper's hourly FAA list; nothing fetched here, charts drawn a few per run)
    try:
        from .charts import tfr_chart
        from .faa_tfr import TFRS
        try:
            tfrs = json.loads(TFRS.read_text(encoding="utf-8")).get("zones", [])
        except (OSError, ValueError):
            tfrs = []
        budget = [6]                                               # six new charts a run; the rest next time
        standing = read_layers_int("tfr_standing", 0) if getattr(args, "on_map", False) else 0   # "On the map" follows the map's filter
        launch_list = [i for i in items if i.get("kind") == "launch"]
        tfrs = fold_tfrs(tfrs)
        trace["tfr"] = {"file": str(TFRS), "zones": len(tfrs), "standing": standing, "kept": 0, "dropped": {}}
        for z in sorted(tfrs, key=lambda z: -(z.get("issued") or 0)):
            if (z.get("raw_type") or "") == "SPACE OPERATIONS":    # a launch's airspace: name the launch it serves
                from .hazards import _fits_launch
                for L in launch_list:
                    if _fits_launch({"mission": "", "areas": z.get("areas") or []}, {"net": L.get("when"), "lat": L.get("lat"), "lon": L.get("lon")},
                                    [w for a in (z.get("areas") or []) for w in (a.get("windows") or [])]):
                        z = dict(z, launch=L.get("title"), name="%s \u00b7 %s" % (L.get("title"), z.get("name") or ""))
                        break
            if not (z.get("last") or 0) >= now - 3600 or (z.get("first") or 0) > now + 7 * 86400:
                trace["tfr"]["dropped"]["time"] = trace["tfr"]["dropped"].get("time", 0) + 1
                continue                                           # over for an hour, or more than a week off
            if standing == 1 and (z.get("last") or 0) - (z.get("first") or 0) > 30 * 86400:
                trace["tfr"]["dropped"]["standing"] = trace["tfr"]["dropped"].get("standing", 0) + 1
                continue                                           # the map hides the standing ones
            if standing == 2 and (z.get("issued") or 0) < now - 7 * 86400:
                trace["tfr"]["dropped"]["week"] = trace["tfr"]["dropped"].get("week", 0) + 1
                continue                                           # the map shows only this week's
            trace["tfr"]["kept"] += 1
            live = (z.get("first") or 0) <= now <= (z.get("last") or 0)
            pic = ""
            try:
                path = tfr_chart(z, now, budget=budget)
                if path:
                    pic = "file://" + str(path)
            except Exception as e:
                msg = "tfr chart: %s" % str(e)[:80]
                if msg not in problems:
                    problems.append(msg)
            items.append({"kind": "tfr", "when": z.get("issued") or z.get("first") or now,
                          "title": "%s \u00b7 %s%s" % (z.get("type") or "Flight restriction", z.get("name") or z.get("region") or "", " \u00b7 %d areas" % len(z["areas"]) if len(z.get("notams") or []) > 1 else ""),
                          "detail": ("in force \u00b7 " if live else "from %s \u00b7 " % clock(z.get("first") or now, "%a")) + "until %s \u00b7 FAA" % clock(z.get("last") or now, "%a"),
                          "url": z.get("url") or "https://tfr.faa.gov/", "lat": z.get("lat"), "lon": z.get("lon"),
                          "level": 2 if live and z.get("raw_type") in ("SECURITY", "VIP", "HAZARDS") else 1, "future": not live, "chart_pending": not pic,
                          "key": "tfr:%s" % (z.get("notam") or z.get("id")), **facts_for("tfr", z, None), "image": pic,
                          "picture_note": "The restricted airspace over the roads, towns and airports around it" if pic
                                          else "Chart on its way: the helper draws six per refresh"})
    except Exception as e:
        problems.append("flight restrictions: %s" % e)
        trace["tfr_error"] = repr(e)[:200]
    # satellites
    try:
        try:
            tles = fetch_tles()                          # the wallpaper's cache; only fetched when it is over six hours old
        except Exception:
            tles = {}
        try:
            crews = fetch_crews()
        except Exception as e:
            crews, _ = {}, problems.append("crews: %s" % e)
        pass_mode = read_layers_int("passes", 0)
        try:
            upcoming, cloud = home_passes(now, pass_mode)
        except Exception as e:
            upcoming, cloud = [], None
            problems.append("passes: %s" % e)
        for short, catnr, longname in SATS:
            it = {"kind": "sat", "when": now, "title": longname, "detail": "live position on the map",
                  "url": "https://www.n2yo.com/satellite/?s=%s" % catnr, "lat": None, "lon": None, "level": 0, "pin": True, "links": [],
                  **sat_facts(short, tles, crews, units, [p for p in upcoming if p["sat"] == short], cloud if short in ("ISS", "Tiangong") else None)}
            if short == "ISS":                            # the people on board, and the station's own news
                it["links"] = [{"label": "Who is in space right now", "icon": "user-group-new", "url": "https://issinfo.net/whos-in-space"}]
            elif short == "Tiangong":
                it["links"] = [{"label": "Who is in space right now", "icon": "user-group-new", "url": "https://issinfo.net/whos-in-space"}]
            items.append(it)
    except Exception:
        pass
    # a pass over the home place within the hour (and while it lasts) is an event of its own, like a launch:
    # sorted by its time, SOON when minutes away, and the sound's "launch about to happen" rule covers it
    try:
        for p in upcoming:
            if p["rise"] - now > 3600:
                continue
            facts = [_at("Rises", p["rise"]), ["From", p["rise_dir"]], _at("Highest", p["peak"]), ["Highest point", "%d\u00b0 above the horizon, %s" % (p["max_el"], p["peak_dir"])],
                     _at("Sets", p["set"]), ["Towards", p["set_dir"]], ["Visible for", "%d min" % round(p["visible_seconds"] / 60) if p.get("visible") else "not visible: daylight"]]
            if cloud is not None:
                facts.append(["Cloud now", "%d %% over your home" % cloud])
            items.append({"kind": "sat", "when": p["rise"], "title": "%s over you at %s \u00b7 %s" % (p["sat"], clock(p["rise"]), pass_text(p)),
                          "detail": "look %s, it climbs to %d\u00b0 in the %s" % (p["rise_dir"], p["max_el"], p["peak_dir"]) + ("" if p.get("visible") else " \u00b7 daylight, not visible"),
                          "url": "https://spotthestation.nasa.gov/", "lat": None, "lon": None, "level": 2 if p.get("visible") else 1, "future": True,
                          "key": "pass:%s:%d" % (p["sat"], p["rise"]), "facts": [r for r in facts if r[1]], "image": sat_picture(p["sat"])})
    except NameError:
        pass
    # every bubble says when: an item whose facts carry no dated row gets "Reported" from the event's own time
    for it in items:
        if it.get("pin") or not it.get("when"):
            continue
        facts = it.get("facts") or []
        if not any(len(row) > 2 for row in facts):
            label = "Launch" if it.get("future") else "Reported"
            facts = facts + [_at(label, it["when"])] if it.get("future") else [_at(label, it["when"])] + facts
            it["facts"] = [row for row in facts if row[1]]
    try:
        alert_strip = alert_history(6)
    except Exception as e:
        alert_strip, _ = {"hours": 6, "rows": []}, problems.append("alert history: %s" % e)
    remember_history(items, now)
    if args.since is not None or args.until is not None:          # the past: from the history file, not the live feeds
        since, until = args.since if args.since is not None else 0, args.until if args.until is not None else now + 1
        past = [it for it in read_history().values() if since <= it["when"] <= until]
        for it in past:
            it["past"] = True
            if it.get("future") and it["when"] < now:
                it["future"] = False                                  # a launch that has happened since
        past.sort(key=lambda it: -it["when"])
        emit({"items": past[:args.limit], "problems": problems, "version": VERSION, "history_days": HISTORY_DAYS,
              "history_from": min((it["when"] for it in read_history().values()), default=None)})
        return
    items.sort(key=lambda it: (1 if it.get("pin") else 0, -it["when"]))
    # The cap is for the long tails (a day of quakes, dozens of fire clusters): a storm first seen three days
    # ago is still on the map and must not fall off the end of the list because of them.
    # Floods and named fire incidents are long-lived too (a fire's last update can be days old, so by time it
    # sorts behind every quake of the day); they are already filtered to the ones that matter.
    # Flight restrictions are long-lived too (a base's standing ring was issued a year ago): below the cap they
    # fell off behind a day of M2.5 quakes - 3 of 34 reached the widget on "All events", all 34 on "On the map".
    def kept(it):
        return it["kind"] in UNCAPPED or str(it.get("key", "")).split(":")[0] in INCIDENT_SOURCES
    # the kept kinds are exempt from the cap, not counted against it: 60 fire incidents must not push out every quake
    keep = [it for it in items if kept(it)]
    rest = [it for it in items if not kept(it)][:max(0, args.limit)]
    items = sorted(keep + rest, key=lambda it: (1 if it.get("pin") else 0, -(it.get("updated") or it["when"])))
    try:
        local_pictures(items)
    except Exception as e:                        # noqa: BLE001 - pictures are a bonus
        problems.append("pictures: %s" % e)
    emit({"items": items, "problems": problems, "version": VERSION, "layers": read_layers(), "cloud_level": read_layers_int("cloud_level", -1), "ages": data_ages(now), "alert_strip": alert_strip, "again_in": again_in, "trace": trace,
          "saving": read_layers_int("saving", 0), "why": read_layers_str("why"), "pulsing": read_layers_list("pulsing"), "fps": read_layers_int("fps", 0)})


# the kinds the feed's cap never cuts: long-lived things that are still on the map (a storm first seen three days
# ago, a standing flight restriction issued a year ago) would otherwise fall off behind a day of small quakes
UNCAPPED = ("storm", "volcano", "launch", "sat", "flood", "alert", "tsunami", "maritime", "tfr")
HISTORY_MARK = 2                                                  # the seen/updated bookkeeping's version


def history_mark():
    try:
        h = json.loads(HISTORY.read_text(encoding="utf-8"))
        return h.get("news") if isinstance(h, dict) else None
    except (OSError, ValueError):
        return None


# the cache file(s) behind each kind of event: "as of" for the widget, so an empty list can say whether the
# source was reached (the kind's newest cache) or never answered (no cache at all)
KIND_CACHES = {"quake": ["quakes-*.json"], "storm": ["last-storms.json"], "volcano": ["last-volcanoes.json"], "fire": ["last-fires.json", "hotspots.csv", "last-nifc.json", "last-cwfis.json", "last-effis.json"],
               "flood": ["last-floods.json", "last-nws-floods.json"], "tsunami": ["last-tsunami.json"], "alert": ["last-air-alerts.json"], "maritime": ["last-maritime.json"],
               "launch": ["launches.json"], "tfr": ["tfr-zones.json"], "sat": ["tle.json"]}


def data_ages(now):
    """{kind: minutes since its freshest cache was written}; a kind with no cache is left out."""
    out = {}
    for kind, files in KIND_CACHES.items():
        ages = []
        for f in files:
            for path in (DATA.glob(f) if "*" in f else [DATA / f]):     # one cache per quake feed: the freshest counts
                try:
                    ages.append((now - path.stat().st_mtime) / 60)
                except OSError:
                    pass
        if ages:
            out[kind] = round(min(ages), 1)
    return out


def read_history():
    try:
        h = json.loads(HISTORY.read_text(encoding="utf-8"))
        return h.get("items", {}) if isinstance(h, dict) else {}
    except (OSError, ValueError):
        return {}


def remember_history(items, now):
    """Every event the feed shows is kept by key (a launch is updated until it has flown, so its final time and
    status win); entries older than HISTORY_DAYS go. Nothing is fetched for this: it is a side effect of `feed`."""
    hist = read_history()
    changed = False
    reseed = history_mark() != HISTORY_MARK                       # the first look with this news bookkeeping (or a
                                                                  # fix to it): every entry's clock is set afresh
    def seed(old):                                                # an entry from before seen/updated were kept:
        when = old.get("when") or now                             # a past event was news when it happened; a planned
        return when if when <= now else now - 86400               # one is at least a day old, never today's news
    for it in items:
        key = it.get("key")
        if not key or it.get("pin"):
            if it.get("pin"):
                it["seen"] = it["updated"] = 0                        # a satellite is never news: it sorts last
            else:
                it["seen"] = it["updated"] = it.get("when") or now
            continue
        keep = {k: v for k, v in it.items() if k not in ("videos", "webcast_live", "pin", "links", "seen", "updated")}
        old = hist.get(key)
        was = {k: v for k, v in old.items() if k not in ("seen", "updated")} if old else None
        # "seen": when this computer first saw the event; "updated": when it last changed (a launch slipping or
        # entering its last hour, a storm's category, a volcano's level): the widget's "newest first" order
        if was != keep and (old is None or it.get("future") or was.get("when") != keep["when"] or was.get("title") != keep["title"]
                            or was.get("level") != keep.get("level") or was.get("facilities") != keep.get("facilities")):
            keep["seen"] = (old.get("seen") or seed(old)) if old else now
            keep["updated"] = now if (old is None or was.get("when") != keep["when"] or was.get("title") != keep["title"]
                                      or was.get("level") != keep.get("level")) else old.get("updated", now)
            hist[key] = keep
            changed = True
        elif old:
            old.setdefault("seen", seed(old)); old.setdefault("updated", old["seen"])   # entries from before 0.48
        if reseed and old is not None:
            hist[key]["seen"] = hist[key]["updated"] = seed(hist[key])
        it["seen"], it["updated"] = hist[key].get("seen", now), hist[key].get("updated", now)
    cutoff = now - HISTORY_DAYS * 86400
    stale = [k for k, v in hist.items() if (v.get("when") or 0) < cutoff]
    for k in stale:
        hist.pop(k, None)
    if changed or stale or reseed:
        try:
            HISTORY.parent.mkdir(parents=True, exist_ok=True)
            write_json(HISTORY, {"items": hist, "news": HISTORY_MARK}, separators=(",", ":"))
        except OSError:
            pass


def chk_power():
    cpu, (gpu, how) = cpu_busy(), gpu_busy()
    detail = "%s; CPU %s, GPU %s (%s)" % ("on battery" if on_battery() else "on mains power",
                                          "%d %%" % cpu if cpu is not None else "n/a", "%d %%" % gpu if gpu is not None else "n/a",
                                          {"amd": "sysfs", "nvidia": "nvidia-smi", "intel-clock": "Intel clock estimate", "none": "no reading, CPU decides"}[how])
    saving, why = read_layers_int("saving", 0), read_layers_str("why")
    pulsing, fps = read_layers_list("pulsing"), read_layers_int("fps", 0)
    detail += "; pulse clock %s" % (("running at %d fps for %s - every tick redraws the whole screen" % (fps, ", ".join(pulsing))) if pulsing else "idle (nothing pulsing; the map redraws only when something changes)")
    if saving:                                    # the wallpaper is holding back: say so here, where the user looks for it
        return "warn", ("live layers off - " if saving == 2 else "animations paused - ") + (why or "power saving") + "; " + detail
    return "ok", detail
