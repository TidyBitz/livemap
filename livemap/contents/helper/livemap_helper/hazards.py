"""Launch and reentry hazard zones from every source that publishes them, in one shape, merged.

The shape (a "zone"):
    {"id", "kind": "launch" | "reentry" | "debris", "mission", "areas": [{"label", "name", "ring": [[lat, lon], ...],
     "windows": [[start, end], ...]}], "first", "last", "issued", "sources": [{"source", "ref", "url"}], "region"}
Every adapter returns a list of those and nothing else; `merge()` folds zones that two sources describe (same kind,
rings that overlap, windows that overlap) into one with both witnesses, so the map draws one box and the bubble
can say "Coast Guard and FAA". Adapters run on their own, each with its own cache and its own failure: one source
down is a note on the Status page, never an empty map.

The sources, as surveyed on 23 Dec 2026:
- US Coast Guard broadcast notices (spaceops.py): mission by name, boxes as corner coordinates, Zulu windows per
  box, cancellations; launches, booster landings and capsule reentries off the US coasts. HTML, public domain.
- FAA temporary flight restrictions (faa_tfr.py): the same events from the air side - a JSON list
  (`tfr.faa.gov/tfrapi/exportTfrList`, type "SPACE OPERATIONS") and an XML detail per NOTAM with the polygon
  (`TfrNot/TFRAreaGroup/abdMergedArea/Avx/geoLat|geoLong`), `dateEffective`/`dateExpire` in UTC and a text
  description naming the place and day. No mission name. Keyless, public domain.
- NGA navigational warnings (nga_navwarn.py): NAVAREA IV and XII, HYDROLANT and HYDROPAC - the open oceans,
  where a Starship splashdown or a non-US launch shows up. A JSON API (`msi.nga.mil/api/publications/
  broadcast-warn`) of plain-text warnings: "HAZARDOUS OPERATIONS, ROCKET LAUNCHING / SPACE DEBRIS", times as
  DDHHMMZ MON, areas as coordinate lists. The API was down (503) when this was written; the parser follows the
  NAVAREA conventions and is marked unverified until a live run confirms it.
- Not wired, by choice: ESA's and EU SST's reentry portals and Space-Track need an account (the app promises
  none); The Aerospace Corporation's CORDS predictions (uncontrolled reentries: a time ± hours and a NORAD id,
  ground track as a picture only) are copyrighted "all rights reserved" with no stated data terms - the time
  plus CelesTrak's elements would give a track the app could draw itself, if their terms allow it; other
  countries' NAVAREA coordinators (Japan XI, Australia X, India VIII, France II...) publish the same kind of text
  on their own sites in their own formats - one adapter each, when wanted.
"""
import json
import re
import time

from .common import DATA, emit, last_good, write_json

ZONES = DATA / "hazard-zones.json"
ADAPTERS = {}                                                       # name -> (fetch(), kept_hours)


def adapter(name, kept_hours=1.0):
    def wrap(fn):
        ADAPTERS[name] = (fn, kept_hours)
        return fn
    return wrap


def _bbox(ring):
    lats = [p[0] for p in ring]; lons = [p[1] for p in ring]
    return min(lats), min(lons), max(lats), max(lons)


def _boxes_touch(a, b, pad=0.25):
    """Two rings' bounding boxes overlap (a quarter degree of slack: the FAA and the Coast Guard draw the same
    hazard a little differently)."""
    a0, a1, a2, a3 = _bbox(a); b0, b1, b2, b3 = _bbox(b)
    return not (a2 + pad < b0 or b2 + pad < a0 or a3 + pad < b1 or b3 + pad < a1)


def _windows_touch(wa, wb, pad=3 * 3600):
    return any(x[0] - pad <= y[1] and y[0] - pad <= x[1] for x in wa for y in wb)


def same_event(z, y):
    """Whether two zones from different sources describe one event: same kind, an area in each whose box and
    window overlap."""
    if z["kind"] != y["kind"]:
        return False
    for a in z["areas"]:
        for b in y["areas"]:
            if _boxes_touch(a["ring"], b["ring"]) and _windows_touch(a["windows"], b["windows"]):
                return True
    return False


SHAPE = 5                                                           # bump when merge/fold changes, so an hour-old cache is not trusted
PREFER = ("uscg", "nga", "faa")                                     # whose words win when two sources name one event


def _ring_key(ring):
    return tuple((round(float(p[0]), 2), round(float(p[1]), 2)) for p in ring)


def _bbox(ring):
    lats, lons = [float(p[0]) for p in ring], [float(p[1]) for p in ring]
    return min(lats), min(lons), max(lats), max(lons)


def _same_box(a, b, least=0.85):
    """Two rings are one box when their bounding boxes overlap by at least `least` of their union: the Coast
    Guard restates a corridor with the corners a hundredth of a degree apart from one notice to the next."""
    a0, a1, a2, a3 = _bbox(a); b0, b1, b2, b3 = _bbox(b)
    inter = max(0.0, min(a2, b2) - max(a0, b0)) * max(0.0, min(a3, b3) - max(a1, b1))
    union = (a2 - a0) * (a3 - a1) + (b2 - b0) * (b3 - b1) - inter
    return union > 0 and inter / union >= least


def fold_twins(zones):
    """One source, two notices, the same boxes in the same window - the Coast Guard's notice for a launch that
    slipped stands beside the one for the launch that took its slot. Those become one zone named for both
    ("SPACEX STARLINK G15-19 / G15-21"), so the map draws each box once and labels it once."""
    out = []
    for z in sorted(zones, key=lambda z: z["first"]):
        src = z["sources"][0]["source"]
        for m in out:
            if m["sources"][0]["source"] != src or m["kind"] != z["kind"] or len(m["areas"]) != len(z["areas"]):
                continue
            # each of the newcomer's areas has one twin among the older zone's: the same box, a touching window
            pairs = []
            for b in z["areas"]:
                twin = next((a for a in m["areas"] if a not in [p[0] for p in pairs] and _same_box(a["ring"], b["ring"]) and _windows_touch(a["windows"], b["windows"], pad=1800)), None)
                if twin is None:
                    break
                pairs.append((twin, b))
            if len(pairs) == len(z["areas"]) and pairs:
                names = [n.strip() for n in m["mission"].split(" / ")]
                if z.get("mission") and z["mission"] not in names:
                    m["mission"] = _join_missions(names + [z["mission"]])
                m["sources"].extend(s for s in z["sources"] if s not in m["sources"])
                m["first"] = min(m["first"], z["first"]); m["last"] = max(m["last"], z["last"])
                for a, b in pairs:
                    for w in b["windows"]:
                        if w not in a["windows"]:
                            a["windows"].append(w)
                break
        else:
            out.append(dict(z, sources=list(z["sources"]), areas=[dict(a, windows=list(a["windows"])) for a in z["areas"]], mission=z.get("mission") or ""))
    return out


def _join_missions(names):
    """'SPACEX STARLINK G15-19' + 'SPACEX STARLINK G15-21' -> 'SPACEX STARLINK G15-19 / G15-21': the shared head once."""
    words = [n.split() for n in names]
    head = 0
    while all(len(w) > head + 1 for w in words) and len({w[head] for w in words}) == 1:
        head += 1
    return " ".join(words[0][:head]) + (" " if head else "") + " / ".join(" ".join(w[head:]) for w in words)


def _mission_tokens(text):
    """The tokens that identify a mission: those with a digit ("g15-21" and "15-21" alike, "crs-35")."""
    out = set()
    for t in re.findall(r"[a-z0-9][a-z0-9\-]*", text.lower()):
        if any(ch.isdigit() for ch in t):
            out.add(t)
            out.add(t.lstrip("abcdefghijklmnopqrstuvwxyz"))           # g15-21 -> 15-21 (The Space Devs says "Group 15-21")
    return {t for t in out if len(t) >= 3}


SOURCE_WORDS = {"uscg": "Coast Guard", "faa": "FAA", "nga": "NGA"}
PAD_KM = 700.0                                                        # a hazard area starts near its pad: the first stage's drop zone is within this


def _span(a, b):
    n = int(b - a)
    if n <= 0:
        return ""
    d, rem = divmod(n, 86400)
    h, m = divmod(rem // 60, 60)
    return ("%d d%s" % (d, " %d h" % h if h else "")) if d else ("%d h%s" % (h, " %d min" % m if m else "") if h else "%d min" % max(1, m))


def _fits_launch(z, launch, windows):
    """A notice that names no mission (the FAA's TFRs, NGA's warnings, a classified flight's Coast Guard notice)
    belongs to a launch when one of its windows covers the launch's time and an area lies near the pad."""
    if _mission_tokens(z.get("mission", "")):
        return False                                                  # it names a mission: the name decides
    net = launch.get("net")
    lat, lon = launch.get("lat"), launch.get("lon")
    if net is None or lat is None or lon is None:
        return False
    if not any(w[0] - 2 * 3600 <= net <= w[1] + 2 * 3600 for w in windows):
        return False
    import math
    for a in z["areas"]:
        for p in a.get("ring") or []:
            d = math.hypot(p[0] - lat, (p[1] - lon) * math.cos(math.radians(lat))) * 111.0
            if d <= PAD_KM:
                return True
    return False


def zones_for_launch(launch, zones, now):
    """The widget's bubble: one line per source that has a notice for this launch, and how many windows are live.
    Returns (rows, live_count): rows like ["Hazard areas", "3 (A, B, C) \u00b7 Coast Guard \u00b7 live 15:41-16:01 (20 min)"] - local times."""
    toks = _mission_tokens("%s %s" % (launch.get("name", ""), launch.get("mission", "")))
    rows, live = [], 0
    for z in zones:
        windows = sorted(w for a in z["areas"] for w in a["windows"])
        net = launch.get("net")
        if net and any(w[1] >= net - 12 * 3600 for w in windows):
            windows = [w for w in windows if w[1] >= net - 12 * 3600]     # a launch four days off cannot use yesterday's backups: not "live"
        if not windows:
            continue
        lo, hi = min(w[0] for w in windows), max(w[1] for w in windows)
        ztoks = _mission_tokens(z.get("mission", ""))
        if ztoks or toks:
            named = bool(ztoks & toks)
        else:
            named = False
        tied = z.get("net") is not None and launch.get("net") is not None and abs(z["net"] - launch["net"]) < 60   # a deorbit strip tied to this launch
        if not named and not tied and not _fits_launch(z, launch, windows):
            continue                                                  # neither the mission's name nor the pad and the hour
        if hi < now - 6 * 3600 or lo > now + 7 * 86400:
            continue                                                  # a notice for another day's attempt, long over or far off
        now_live = any(w[0] <= now <= w[1] for w in windows)
        live += now_live
        who = " + ".join(SOURCE_WORDS.get(s["source"], s["source"]) for s in z["sources"]) or "notice"
        letters = ", ".join(a["label"] for a in z["areas"] if a.get("label"))
        # local times, like every other time in the widget; the day when the window is not today's
        day = lambda t: time.strftime("%a %H:%M" if abs(t - now) > 12 * 3600 else "%H:%M", time.localtime(t))   # noqa: E731
        when = ("live " if now_live else "") + "%s\u2013%s" % (day(lo), day(hi)) + (" (%s)" % _span(lo, hi) if _span(lo, hi) else "")
        if hi < now:
            when = "ended %s" % day(hi)
        label = "Airspace" if z["sources"][0]["source"] == "faa" else "Debris area" if z["kind"] == "reentry" else "Hazard areas"
        what = ("TFR" if label == "Airspace" else "%d%s" % (len(z["areas"]), " (%s)" % letters if letters and len(z["areas"]) > 1 else "")) if z["kind"] == "launch" else "the stage comes down here"
        rows.append([label, "%s \u00b7 %s \u00b7 %s%s" % (what, who, when, " (notice for an earlier date)" if z.get("slipped") else "")])
    return rows, live


def mark_slipped(zones, launches, pad_h=12):
    """A notice whose mission The Space Devs lists for another day: slipped=True, so the map dims it. A mission
    the launch list does not know is left alone (reentries, classified flights, names that do not match)."""
    for z in zones:
        if z["kind"] != "launch":
            continue
        toks = set()
        for name in z.get("mission", "").split(" / "):
            toks |= _mission_tokens(name)
        windows = [w for a in z["areas"] for w in a["windows"]]
        if toks:
            known = [L for L in launches if _mission_tokens("%s %s" % (L.get("name", ""), L.get("mission", ""))) & toks]
        else:
            # no mission named (NGA's warnings, the FAA's TFRs, a classified flight's notice): the launch whose
            # time falls in one of the windows from a pad near the areas - otherwise a flown rocket's backup days
            # stayed lit (USSF-494's 31 Dec window, the morning after it flew)
            known = [L for L in launches if _fits_launch(z, L, windows)]
        if not known:
            # no launch in the list fits: a flight The Space Devs does not carry (a missile test, a sounding rocket)
            # or one that already flew and left the recent list. The safety net: only the first window is drawn,
            # never the backup days - the map treats it as the launch icon treats a flight, gone once its own
            # window has passed
            z["orphan"] = True
            continue
        nets = [L.get("net") or 0 for L in known]
        z["slipped"] = not any(w[0] - pad_h * 3600 <= net <= w[1] + pad_h * 3600 for w in windows for net in nets)
        if not z["slipped"]:
            # the launch's time, so the map draws only the windows the flight can still use: NGA's 909/26 listed
            # 30 Dec as the primary with backups to 2 Jan, and when the launch moved to 2 Jan the 30 Dec boxes
            # still lit up on the day
            z["net"] = min(nets, key=lambda n: min(abs(n - w[0]) for w in windows))
        # once the rocket has flown, the notice's later windows (the backup days) are moot: the map keeps the box
        # only through the window the flight used
        flown = [L.get("net") for L in known if L.get("status") in ("Success", "Failure", "Partial Failure")]
        if flown:
            z["flown_at"] = max(flown)
    tie_reentries(zones)
    return zones


def tie_reentries(zones, lag_h=6):
    """A re-entry zone (a second stage's disposal strip, "SPACE DEBRIS", no mission named) follows its launch by
    an hour or a few: when every one of its windows opens within lag_h after a window of one launch zone that is
    tied to a known launch, it takes that launch's time (and slipped flag), so a deorbit box for a slipped date
    is dimmed and skipped like the launch boxes."""
    launches = [z for z in zones if z["kind"] == "launch" and z.get("net")]
    for z in zones:
        if z["kind"] != "reentry" or _mission_tokens(z.get("mission", "")):
            continue
        mine = [w for a in z["areas"] for w in a["windows"]]
        if not mine:
            continue
        for L in launches:
            theirs = [w for a in L["areas"] for w in a["windows"]]
            if all(any(0 <= w[0] - t[0] <= lag_h * 3600 for t in theirs) for w in mine):
                z["net"] = L["net"]
                z["slipped"] = bool(L.get("slipped"))
                if L.get("flown_at"):
                    z["flown_at"] = L["flown_at"]
                break
    return zones


def merge(zones):
    """Fold the zones that describe one event into one: the better-named source's mission and areas, every
    source listed, the earliest first and latest last."""
    out = []
    for z in sorted(zones, key=lambda z: (PREFER.index(z["sources"][0]["source"]) if z["sources"][0]["source"] in PREFER else 9, z["first"])):
        for m in out:
            if any(s["source"] == z["sources"][0]["source"] for s in m["sources"]):
                continue                                            # one witness per source
            if same_event(m, z):
                m["sources"].extend(z["sources"])
                m["first"] = min(m["first"], z["first"]); m["last"] = max(m["last"], z["last"])
                if not m.get("mission") or m["mission"] in ("Launch", "Reentry"):
                    m["mission"] = z.get("mission") or m["mission"]
                break
        else:
            out.append(dict(z, sources=list(z["sources"])))
    out.sort(key=lambda z: z["first"])
    return out


def fetch_all(log=lambda m: None):
    """Every adapter, each with its own last-good cache; the merged zones plus one problem line per source that
    did not answer."""
    import importlib
    for mod in ("spaceops", "faa_tfr", "nga_navwarn"):              # registering the adapters
        importlib.import_module("." + mod, __package__)
    zones, problems, witnesses = [], [], {}
    now = time.time()
    for name, (fn, kept) in ADAPTERS.items():
        data, hours, err = last_good("hazards-" + name, fn)
        if data is None:
            problems.append("%s: %s" % (name, err or "no answer"))
            continue
        if err:
            problems.append("%s: stale %.0f h - %s" % (name, hours or 0, err))
        got = [z for z in data if z.get("last", 0) > now - 6 * 3600]
        witnesses[name] = len(got)
        zones.extend(got)
    merged = merge(fold_twins(zones))
    try:
        from .space import LAUNCHES
        launches = json.loads(LAUNCHES.read_text(encoding="utf-8")).get("launches", [])
    except (OSError, ValueError):
        launches = []
    mark_slipped(merged, launches)
    # what an earlier read learned about a zone (that its rocket flew, which launch it belongs to) is kept once the
    # launch has left The Space Devs' recent list - a notice runs for days after the flight
    try:
        before = {z["id"]: z for z in json.loads(ZONES.read_text(encoding="utf-8")).get("zones", []) if isinstance(z, dict) and z.get("id")}
    except (OSError, ValueError, AttributeError):
        before = {}
    for z in merged:
        old = before.get(z["id"])
        if old:
            for key in ("flown_at", "net", "slipped"):
                if key not in z and key in old:
                    z[key] = old[key]
    return {"zones": merged, "problems": problems, "sources": witnesses, "at": int(now), "v": SHAPE}


def cmd_hazards(args):
    """Print the live hazard zones from every source, merged (cached for an hour)."""
    max_age = getattr(args, "max_age", 1.0) or 1.0
    try:
        if ZONES.exists() and time.time() - ZONES.stat().st_mtime < max_age * 3600:
            cached = json.loads(ZONES.read_text(encoding="utf-8"))
            if cached.get("v") == SHAPE:                              # a cache written by an older merge is simply rebuilt
                emit(cached)
                return
    except (OSError, ValueError):
        pass
    result = fetch_all()
    write_json(ZONES, result)
    emit(result)
