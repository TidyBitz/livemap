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


PREFER = ("uscg", "nga", "faa")                                     # whose words win when two sources name one event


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
    merged = merge(zones)
    return {"zones": merged, "problems": problems, "sources": witnesses, "at": int(now)}


def cmd_hazards(args):
    """Print the live hazard zones from every source, merged (cached for an hour)."""
    max_age = getattr(args, "max_age", 1.0) or 1.0
    try:
        if ZONES.exists() and time.time() - ZONES.stat().st_mtime < max_age * 3600:
            emit(json.loads(ZONES.read_text(encoding="utf-8")))
            return
    except (OSError, ValueError):
        pass
    result = fetch_all()
    write_json(ZONES, result)
    emit(result)
