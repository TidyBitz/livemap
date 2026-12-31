"""FAA temporary flight restrictions of type SPACE OPERATIONS: the launch and reentry hazard areas from the air
side. A keyless JSON list (`tfr.faa.gov/tfrapi/exportTfrList`: notam_id, type, facility, state, description,
creation_date) and one XML document per NOTAM (`tfr.faa.gov/download/detail_<id>.xml`, the `/` in the id
written `_`) carrying the polygon under `TfrNot/TFRAreaGroup/abdMergedArea/Avx` (geoLat "39.12476844N",
geoLong "077.55638889W"), `dateEffective`/`dateExpire` in UTC and a description like "Starbase, TX, Sunday,
December 20, 2026 Local". No mission name: the Coast Guard's notice for the same event supplies it when the two
are merged. US government work, public domain."""
import json
import re
import time
import xml.etree.ElementTree as ET

from .common import emit, DATA, _http, clean, fetch_json, safe_xml, write_json
from .hazards import adapter

LIST = "https://tfr.faa.gov/tfrapi/exportTfrList"
DETAIL = "https://tfr.faa.gov/download/detail_%s.xml"
CACHE = DATA / "faa-tfr-details.json"                               # detail XML text by NOTAM id: a NOTAM never changes
SPACE = "SPACE OPERATIONS"
# the other kinds the list carries, in plain words (the FAA's own type names in capitals)
TYPE_WORDS = {"SECURITY": "Security", "VIP": "VIP movement", "HAZARDS": "Hazard", "AIR SHOWS/SPORTS": "Air show or sports event",
              "UAS PUBLIC GATHERING": "Drone ban over a gathering", "SPECIAL": "Special", "DISASTER": "Disaster", "EMERGENCY": "Emergency",
              "SPACE OPERATIONS": "Space operations"}
TFRS = DATA / "tfr-zones.json"


# the sentences every security NOTAM carries, word for word, from 49 USC 40103(b)(3) to the deadly-force clause -
# none of it says anything about this restriction; what is left is the place, the reason, the exceptions, the
# window and whom to call
BOILERPLATE = re.compile(
    r"^!FDC \S+ \S+ [A-Z]{2}\b|"                                      # the header: the NOTAM row carries the number
    r"PURSUANT TO (?:49 USC|14 CFR|TITLE 14)(?: SECTION)? [\d.()A-Z-]+,? ?|"   # the citation alone; the sentence it opens is judged on its own
    r"\bTEMPORARY FLIGHT RESTRICTIONS(?: ARE IN EFFECT)?\.|"
    r"THE (?:FEDERAL AVIATION ADMINISTRATION|FAA) \(?FAA\)? ?CLASSIFIES THE AIRSPACE[^.]*\.|"
    r"PILOTS WHO DO NOT ADHERE TO THE FOLLOWING PROC[^.]*\.|"
    r"ANY OF THE FOLLOWING ADDITIONAL ACTIONS MAY ALSO BE TAKEN[^.]*\.|"
    r"A\) THE FAA MAY TAKE ADMINISTRATIVE ACTION[^.]*\.|"
    r"B\) THE UNITED STATES GOVERNMENT MAY PURSUE CRIMINAL CHARGES[^.]*\.|"
    r"C\) THE UNITED STATES GOVERNMENT MAY USE DEADLY FORCE[^.]*\.|"
    r"SPECIAL SECURITY INSTRUCTIONS[,.]?|"
    r"THIS NOTAM (?:IS|WILL BE) (?:ISSUED|EFFECTIVE)[^.]*\.|"
    r"(?:THIS|THE) TFR (?:IS|WILL BE) IN EFFECT[^.]*\.|"
    r"\(?SEE (?:FDC|ALSO) [^.)]*\)?\.?|"
    r"\.{2,}", re.I)
SPACES = re.compile(r"\s+")


KEEP_UPPER = {"AFB", "AAF", "SFB", "NAS", "MCAS", "NWS", "JB", "ANG", "ARB", "AFS", "NE", "NW", "SE", "SW", "N", "S", "E", "W", "DC", "USA", "II", "III", "IV"}
SMALL_WORDS = {"of", "and", "the", "at", "on", "de", "la", "del"}


def tidy_place(name):
    """The FAA writes some places in capitals ("ANDERSEN AFB, GU", "NE BRYAN, TX") and others as names ("Pasadena,
    CA"): a name in capitals is set in title case, keeping the state code after the comma, the service's
    abbreviations (AFB, AAF, SFB, NAS) and compass points. A name already in mixed case is left as written."""
    name = str(name or "").strip()
    if not name or any(c.islower() for c in name):
        return name
    head, _, state = name.rpartition(",")
    if not head or not (1 <= len(state.strip()) <= 3):
        head, state = name, ""
    words = []
    for i, w in enumerate(head.split()):
        core = w.strip("()")
        if core in KEEP_UPPER or (len(core) <= 3 and core.isalpha() and core.isupper() and i > 0 and core in KEEP_UPPER):
            words.append(w)
        elif core.lower() in SMALL_WORDS and i > 0:
            words.append(w.lower())
        else:
            words.append("-".join(part[:1].upper() + part[1:].lower() for part in w.split("-")).replace("'S", "'s"))
    out = " ".join(words)
    return out + (", " + state.strip().upper() if state else "")


NOTICE_LEN = 6000                                            # a NOTAM whole: the bubble scrolls, so the text is not cut at a screen's worth


def tidy_notice(text):
    """The NOTAM without its boilerplate: the FDC header, the place, the reason, the restriction's own sentences,
    the window and the contact; the legal paragraph every security NOTAM repeats is dropped. The FAA's page has
    the whole text."""
    out = BOILERPLATE.sub(" ", str(text or ""))
    out = SPACES.sub(" ", out).replace(" .", ".").replace(" ,", ",").strip(" ,.;")
    # a space after each full stop between sentences - but not inside a web address ("HTTPS://TFR.FAA.GOV/")
    # or a dotted abbreviation at the end of one, which the FAA writes without spaces too
    parts = re.split(r"(HTTPS?://\S+|WWW\.\S+)", out)
    out = "".join(part if i % 2 else re.sub(r"(?<=[A-Z0-9])\. ?(?=[A-Z])", ". ", part) for i, part in enumerate(parts))
    return out


def _alt_words(value, uom):
    """An altitude as the FAA gives it, in plain words: "17999 ft", or a flight level as "FL200 (20,000 ft)"."""
    v, u = str(value or "").strip(), str(uom or "").strip().upper()
    if u == "FL":
        try:
            return "FL%03d (%s ft)" % (int(float(v)), format(int(float(v)) * 100, ","))
        except ValueError:
            return "FL" + v
    return ("%s %s" % (v, u.lower())).strip()


def _coord(text):
    m = re.match(r"\s*(\d+(?:\.\d+)?)\s*([NSEW])\s*$", text or "")
    if not m:
        return None
    v = float(m.group(1))
    return -v if m.group(2) in "SW" else v


def _epoch(text):
    """An FAA time as an epoch: the XML's "2026-12-18T15:00:00" or the list's creation_date ("12/18/2026 15:00:00",
    with or without seconds), both UTC. None when it is neither."""
    from datetime import datetime, timezone
    text = (text or "").strip()
    for fmt, n in (("%Y-%m-%dT%H:%M:%S", 19), ("%m/%d/%Y %H:%M:%S", 19), ("%m/%d/%Y %H:%M", 16), ("%Y-%m-%d %H:%M:%S", 19)):
        try:
            return datetime.strptime(text[:n], fmt).replace(tzinfo=timezone.utc).timestamp()
        except ValueError:
            continue
    return None


def parse_detail(xml_text, notam_id, description="", tfr_type="", created="", as_tfr=False):
    """One detail document -> a zone (areas: one per TFRAreaGroup with a polygon), or None."""
    root = ET.fromstring(safe_xml(xml_text))
    not_ = root.find(".//Not")
    if not_ is None:
        return None
    start = _epoch(not_.findtext("dateEffective") or "")
    end = _epoch(not_.findtext("dateExpire") or "")
    if start is None or end is None:
        return None
    areas = []
    for i, grp in enumerate(root.iter("TFRAreaGroup")):
        ring = []
        for avx in grp.iter("Avx"):
            lat, lon = _coord(avx.findtext("geoLat")), _coord(avx.findtext("geoLong"))
            if lat is not None and lon is not None:
                ring.append([round(lat, 4), round(lon, 4)])
        if len(ring) >= 3:
            if ring[0] == ring[-1]:
                ring.pop()
            upper = grp.findtext(".//valDistVerUpper") or ""
            uom = grp.findtext(".//uomDistVerUpper") or ""
            lower = grp.findtext(".//valDistVerLower") or ""
            code_l = (grp.findtext(".//codeDistVerLower") or "").upper()
            floor_words = "surface" if (not lower or lower in ("0", "0.0") or code_l == "SFC") else _alt_words(lower, grp.findtext(".//uomDistVerLower") or uom)
            ceiling = _alt_words(upper, uom) if upper else ""
            areas.append({"label": chr(65 + i), "name": ("to %s" % ceiling) if ceiling else "", "ring": ring, "windows": [[int(start), int(end)]],
                          "altitude": ("%s to %s" % (floor_words, ceiling)) if ceiling else ""})
    if not areas:
        return None
    text = " ".join((not_.findtext(".//txtDescrUSNS") or "").split())
    # when the FAA issued it: the document's dateIssued (wherever it sits), else the list's creation_date, else the
    # window's start - never the time this helper read it, which would put every restriction at "just now"
    issued = _epoch(not_.findtext(".//dateIssued") or root.findtext(".//dateIssued") or "") or _epoch(created) or start
    if tfr_type and (tfr_type.upper() != SPACE or as_tfr):          # a flight restriction record (space operations too, when asked as one)
        place = tidy_place(re.sub(r",\s*(Sunday|Monday|Tuesday|Wednesday|Thursday|Friday|Saturday).*$", "", description).strip())
        return {"id": "tfr:" + notam_id, "kind": "tfr", "type": TYPE_WORDS.get(tfr_type.upper(), tfr_type.title()), "raw_type": tfr_type.upper(),
                "name": clean(place)[:60], "areas": areas, "first": int(start), "last": int(end), "issued": int(issued),
                "region": place.split(",")[0][:40], "state": place.split(",")[1].strip()[:2] if "," in place else "",
                "lat": round(sum(p[0] for p in areas[0]["ring"]) / len(areas[0]["ring"]), 3), "lon": round(sum(p[1] for p in areas[0]["ring"]) / len(areas[0]["ring"]), 3),
                "notam": notam_id, "url": "https://tfr.faa.gov/tfr3/?page=detail_" + notam_id.replace("/", "_"), "text": clean(tidy_notice(text), NOTICE_LEN)}
    kind = "reentry" if re.search(r"re-?entry|landing|recovery", (description + " " + text), re.I) and not re.search(r"launch", description + " " + text, re.I) else "launch"
    place = tidy_place(re.sub(r",\s*(Sunday|Monday|Tuesday|Wednesday|Thursday|Friday|Saturday).*$", "", description).strip())
    return {"id": "faa:" + notam_id, "kind": kind, "mission": clean(place)[:60] or "Launch", "areas": areas,
            "first": int(start), "last": int(end), "issued": int(issued), "region": place.split(",")[0][:40],
            "sources": [{"source": "faa", "ref": "FDC " + notam_id, "url": "https://tfr.faa.gov/tfr3/?page=detail_" + notam_id.replace("/", "_")}],
            "text": clean(text)[:300]}


@adapter("faa", kept_hours=1.0)
def fetch_faa():
    """The SPACE OPERATIONS TFRs in force or ahead, each detail read once and cached by NOTAM id."""
    try:
        cache = json.loads(CACHE.read_text(encoding="utf-8")) if CACHE.exists() else {}
    except (OSError, ValueError):
        cache = {}
    rows = fetch_json(LIST, timeout=15, what="FAA TFR list")
    if not isinstance(rows, list):
        raise ValueError("the TFR list was not a list")
    zones = []
    for row in rows:
        if not isinstance(row, dict) or str(row.get("type", "")).upper() != SPACE:
            continue
        nid = str(row.get("notam_id", "")).strip()
        if not re.fullmatch(r"\d+/\d+", nid):
            continue
        key = nid.replace("/", "_")
        text = cache.get(key)
        if text is None:
            status, _h, body, _t = _http(DETAIL % key, timeout=15)
            text = body.decode("utf-8", "replace")
            cache[key] = text
        try:
            zone = parse_detail(text, nid, str(row.get("description", "")))
        except (ET.ParseError, ValueError):
            zone = None
        if zone:
            zones.append(zone)
    if len(cache) > 300:
        cache = dict(list(cache.items())[-300:])
    write_json(CACHE, cache)
    return zones


def fetch_tfrs():
    """Every TFR in force or ahead, space operations included (those are also launch hazard zones, drawn by the
    launch layer; here they are listed as what they also are, a flight restriction): security, VIP, hazards, air shows, drone bans,
    special. The same list and the same per-NOTAM detail cache the launch zones use, so a run costs the list
    (one request) plus one detail per NOTAM not seen before."""
    try:
        cache = json.loads(CACHE.read_text(encoding="utf-8")) if CACHE.exists() else {}
    except (OSError, ValueError):
        cache = {}
    rows = fetch_json(LIST, timeout=15, what="FAA TFR list")
    if not isinstance(rows, list):
        raise ValueError("the TFR list was not a list")
    out, fresh = [], 0
    for row in rows:
        if not isinstance(row, dict):
            continue
        nid = str(row.get("notam_id", "")).strip()
        if not re.fullmatch(r"\d+/\d+", nid):
            continue
        key = nid.replace("/", "_")
        text = cache.get(key)
        if text is None:
            if fresh >= 40:
                continue                                              # the rest next run: a first run must not take minutes
            status, _h, body, _t = _http(DETAIL % key, timeout=15)
            text = body.decode("utf-8", "replace")
            cache[key] = text
            fresh += 1
        try:
            zone = parse_detail(text, nid, str(row.get("description", "")), str(row.get("type", "")), str(row.get("creation_date", "")), as_tfr=True)
        except (ET.ParseError, ValueError):
            zone = None
        if zone and zone.get("kind") == "tfr":
            out.append(zone)
    if len(cache) > 300:
        cache = dict(list(cache.items())[-300:])
    write_json(CACHE, cache)
    return out


def cmd_tfrs(args):
    """`tfrs [--max-age H]`: the flight restrictions, cached an hour; the last good list when the FAA does not answer."""
    from .common import last_good
    max_age = getattr(args, "max_age", 1.0)
    try:
        if TFRS.exists() and time.time() - TFRS.stat().st_mtime < max_age * 3600:
            emit(json.loads(TFRS.read_text(encoding="utf-8")))
            return
    except (OSError, ValueError):
        pass
    zones, held, err = last_good("tfrs", fetch_tfrs)
    body = {"zones": zones or [], "problems": [err] if err else [], "held": held, "at": int(time.time()),
            "types": sorted({z["type"] for z in (zones or [])})}
    if zones is not None:
        write_json(TFRS, body)
    emit(body)


def chk_tfrs():
    try:
        body = json.loads(TFRS.read_text(encoding="utf-8")) if TFRS.exists() else {}
        zones = body.get("zones", [])
        now = time.time()
        live = sum(1 for z in zones if any(w[0] <= now <= w[1] for a in z["areas"] for w in a["windows"]))
        if not zones:
            return "warn", "no list yet - it is read when the layer is on"
        age = (now - body.get("at", 0)) / 60
        kinds = {}
        for z in zones:
            kinds[z["type"]] = kinds.get(z["type"], 0) + 1
        return ("ok" if age < 180 else "warn"), "%d restrictions, %d in force now (%s) - read %d min ago" % (len(zones), live, ", ".join("%d %s" % (n, k.lower()) for k, n in sorted(kinds.items(), key=lambda kv: -kv[1])[:4]), age)
    except Exception as e:                                              # noqa: BLE001
        return "error", str(e)[:120]


def chk_faa():
    try:
        rows = fetch_json(LIST, timeout=10, what="FAA TFR list")
        n = sum(1 for r in rows if isinstance(r, dict) and str(r.get("type", "")).upper() == SPACE)
        return "ok", "%d TFRs listed, %d space operations" % (len(rows), n)
    except Exception as e:                                              # noqa: BLE001
        return "error", str(e)[:120]
