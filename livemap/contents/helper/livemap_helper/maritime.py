"""Maritime security incidents: UKMTO (Indian Ocean, the Royal Navy's API), MDAT-GoG (Gulf of Guinea, SEVERINE) and
ReCAAP ISC (Asia, its interactive incident reports)."""
import json
import re

from .common import _age, emit, last_good, stale_note, fetch_json, write_json


# ----------------------------------------------------------- maritime -----
# UKMTO is the Royal Navy's point of contact for merchant shipping in the Indian Ocean, the Red Sea, the Gulf of
# Aden, the Arabian Gulf and the Strait of Hormuz: attacks, attempted and illegal boardings, hijacks, kidnaps,
# suspicious approaches, electronic interference, and advisories, each published within hours as a warning
# with a position, the sea area, the vessel type and a narrative. ukmto.org itself is a Next.js page that
# holds none of this: the page asks the Royal Navy's API, which answers plain JSON to anyone with no key,
# cookie or browser headers (checked from a desktop, October 2026). Every current incident comes in one list
# (the site keeps roughly a month); `incident/filters` names the sea areas and types. Crown copyright.
UKMTO_ALL = "https://sccd.royalnavy.mod.uk/api/ukmto/all"
UKMTO_FILTERS = "https://sccd.royalnavy.mod.uk/api/ukmto/incident/filters"
UKMTO_PAGE = "https://www.ukmto.org/indian-ocean/recent-incidents"

# MDAT-GoG (Maritime Domain Awareness for Trade - Gulf of Guinea), the French and Royal Navies' counterpart of
# UKMTO for West Africa, from Senegal round to Angola. Its public site, SEVERINE (French Ministry of the Armed
# Forces), is a map fed by a plain JSON API with no key or cookie: a markers list for a date window (id,
# position, the type's colour and icon), and one record per event (title, start, description, position, the
# type and its family - Piracy, Armed robbery against ships, Illegal activities, Conflict spillover,
# Information). Events are few (a dozen a year lately) and never change once published, so each is fetched
# once and kept. Recorded from a browser in November 2026.
MDAT_MARKERS = "https://severine-ext.vigie.defense.gouv.fr/api/events/markers?dateStart=%d&dateEnd=%d"
MDAT_EVENT = "https://severine-ext.vigie.defense.gouv.fr/api/events/%s"
MDAT_PAGE = "https://severine-ext.vigie.defense.gouv.fr/events/details/%s"

# ReCAAP ISC (the Regional Cooperation Agreement on Combating Piracy and Armed Robbery against Ships in Asia,
# Information Sharing Centre, Singapore): piracy and armed robbery from the Bay of Bengal to the Philippines,
# most of it petty theft in the Singapore Strait and at anchorages. Its portal's "Interactive Incident Reports"
# page is public (the dashboard behind it needs an account and is not used); the page reads one JSON list for
# a date range from the portal's own API, no key or cookie, with the position, the sea area, the ship's name,
# flag, type and IMO number, ReCAAP's category (CAT 1 most significant .. CAT 4 least; "Attempted") and the
# narrative. Paging is ignored by the server (size=10 answered the whole year), so one request is the window.
# Recorded from a browser in November 2026. ReCAAP publishes after its own verification, days to a week late.
RECAAP_LIST = ("https://portal.recaap.org/recaap-api-be/api/v1/openMap/fetchInteractiveIncidents?incidentNo=&positionSeaName="
               "&incidentStart=%s&incidentEnd=%s&shipFlag=&shipName=&shipType=&shipImoNumber=&significanceLevel=&page=0&size=500"
               "&sortBy=timeOfIncident&sortDirection=desc&status=Published")
RECAAP_PAGE = "https://portal.recaap.org/OpenMap"


# the incident type -> how much it matters: 3 a vessel or crew taken or an attack with a red pin, 2 an attack
# or a boarding, 1 a suspicious approach, interference, an advisory. The API's own `incidentTypeLevel` is not
# a severity (Advisory is 3 there, Attack 1), so it is kept in the record but not used for this.
MARITIME_LEVELS = {"hijack": 3, "kidnap": 3, "kidnapping": 3, "attack": 2, "attempted boarding": 2, "illegal boarding": 2, "boarding": 2,
                   "sea robbery": 2, "sea theft": 2, "suspicious activity": 1, "electronic interference": 1, "advisory": 1, "other": 1}


MARITIME_DAYS = 30                                                         # older incidents leave the list (the site keeps about a month)


def _epoch(text):
    from datetime import datetime, timezone
    try:
        return datetime.strptime(str(text)[:19], "%Y-%m-%dT%H:%M:%S").replace(tzinfo=timezone.utc).timestamp()
    except (ValueError, TypeError):
        return None


def _clean(text):
    """The narrative as one paragraph per blank line: the API's \\r\\n line breaks inside a sentence are joined."""
    text = str(text or "").replace("\r\n", "\n").replace("\r", "\n")
    paras = [" ".join(p.split()) for p in re.split(r"\n\s*\n", text)]
    return "\n".join(p for p in paras if p)


def maritime_level(type_name, pin="", pirate=False):
    name = (type_name or "").strip().lower()
    level = MARITIME_LEVELS.get(name)
    if level is None:
        level = next((v for k, v in MARITIME_LEVELS.items() if k in name), 1)
    if pirate:
        level = 3
    elif level == 2 and str(pin or "").strip().lower() == "red":
        level = 3
    return level


# ---- the position guard ---------------------------------------------------------------------------------------
# Every record names its sea area, and a position is only believed inside that area's box (a few degrees of slack:
# the names are loose at their edges). UKMTO 248 of December 2026 said 28.25 N 5.04 E - "96 NM east of Ras Al
# Khafji", the northern Arabian Gulf, 50 E - and the tanker was drawn in the Algerian Sahara. The slips people make
# are tried first (a dropped leading digit, latitude and longitude swapped, a lost sign); a position that cannot be
# repaired stays in the list and off the map (lat/lon None: the layer and the widget already skip those).
AREA_BOXES = {                                   # (south, north, west, east), with slack
    "Northern Arabian Gulf": (25.5, 31.0, 46.5, 52.5), "Central Arabian Gulf": (24.0, 29.0, 48.5, 54.0),
    "Southern Arabian Gulf": (22.5, 27.5, 50.5, 57.0), "Persian Gulf": (22.5, 31.0, 46.5, 57.0),
    "Strait of Hormuz": (23.5, 28.0, 54.0, 58.5), "Gulf of Oman": (21.5, 27.0, 55.5, 61.5),
    "Arabian Sea": (5.0, 26.0, 50.0, 78.0), "Gulf of Aden": (9.5, 16.0, 41.5, 53.0),
    "Bab el Mandeb": (10.5, 15.0, 41.0, 45.0), "Southern Red Sea": (11.0, 20.0, 36.0, 45.0),
    "Northern Red Sea": (17.0, 30.5, 31.5, 42.5), "Somali Basin": (-6.0, 14.0, 40.0, 60.0),
    "Indian Ocean Basin": (-40.0, 26.0, 20.0, 110.0), "UKMTO VRA": (-15.0, 32.0, 30.0, 80.0),   # the Voluntary Reporting Area
    "GoG": (-20.0, 16.0, -22.0, 16.0),             # MDAT-GoG: Senegal round to Angola
    "Asia": (-15.0, 45.0, 60.0, 150.0),            # ReCAAP
}


def _inside(lat, lon, box):
    s, n, w, e = box
    return s <= lat <= n and w <= lon <= e


def _fmt(lat, lon):
    return "%.1f\u00b0%s %.1f\u00b0%s" % (abs(lat), "N" if lat >= 0 else "S", abs(lon), "E" if lon >= 0 else "W")


def check_position(lat, lon, area, region=""):
    """(lat, lon, note): the position as given when it is inside its area's box; a repaired one with a note when a
    common slip puts it inside; (None, None, note) when nothing does. Unknown area: believed as given."""
    box = AREA_BOXES.get(area) or AREA_BOXES.get(region)
    if box is None or _inside(lat, lon, box):
        return lat, lon, ""
    for cand in ((lat, lon * 10), (lat * 10, lon), (lon, lat), (lat, -lon), (-lat, lon)):   # a dropped digit, a swap, a lost sign
        if -90 <= cand[0] <= 90 and -180 <= cand[1] <= 180 and _inside(cand[0], cand[1], box):
            return cand[0], cand[1], "position corrected: the report gives %s, outside the %s; the area puts it at %s" % (_fmt(lat, lon), area or region, _fmt(*cand))
    return None, None, "position not shown: the report gives %s, which is outside the %s" % (_fmt(lat, lon), area or region)


def guard_positions(records):
    """check_position over a list of records, in place; returns the list."""
    for it in records:
        if it.get("lat") is None or it.get("lon") is None:
            continue
        lat, lon, note = check_position(it["lat"], it["lon"], it.get("place") or "", it.get("region") or "")
        if note:
            it["lat"], it["lon"], it["pos_note"] = lat, lon, note
    return records


def parse_incidents(data):
    """The API's list -> records, newest first. Every record keeps the source's own strings (type, place, pin)
    and gets the contract keys the feed and the layer read: kind, id, when, lat, lon, title, level."""
    if isinstance(data, dict):
        data = data.get("incidents") or data.get("items") or data.get("data") or []
    out = []
    for r in data if isinstance(data, list) else []:
        if not isinstance(r, dict):
            continue
        try:
            lat, lon = float(r["locationLatitude"]), float(r["locationLongitude"])
        except (KeyError, TypeError, ValueError):
            continue
        if not (-90 <= lat <= 90 and -180 <= lon <= 180):
            continue
        when = _epoch(r.get("utcDateOfIncident")) or _epoch(r.get("utcDateCreated"))
        if not when:
            continue
        # an advisory's "date of incident" is a day, stamped at noon, and can fall after the record's creation
        # (an advisory written at 01:05 showed as "in 11 h"): nothing happens after it is reported
        created = _epoch(r.get("utcDateCreated"))
        if created and created < when:
            when = created
        number = r.get("incidentNumber")
        type_name = " ".join(str(r.get("incidentTypeName") or "Incident").split()).title()
        pin = str(r.get("pinColour") or "").strip().title()
        pirate = bool(r.get("vesselUnderPirateControl"))
        vessel_type = " ".join(str(r.get("vesselType") or "").split()).lower()
        vessel = " ".join(str(r.get("vesselName") or "").split())
        if len(vessel) < 3 or vessel.lower() in ("vessel", "merchant", "tanker", "tkr", "mv", "n/a", "unknown"):
            vessel = ""                                                 # ".", "-", "MERCHANT": the name is withheld
        try:
            crew = int(r.get("crewHeld") or 0)
        except (TypeError, ValueError):
            crew = 0
        out.append({"kind": "maritime", "id": str(r.get("sitecoreId") or number or "%s:%s" % (lat, lon)), "number": number,
                    "issuer": str(r.get("incidentIssuer") or "UKMTO"), "type": type_name, "type_level": r.get("incidentTypeLevel"), "pin": pin,
                    "level": maritime_level(type_name, pin, pirate), "when": when, "published": _epoch(r.get("utcDateCreated")) or when,
                    "lat": lat, "lon": lon, "place": " ".join(str(r.get("place") or "").split()), "region": str(r.get("region") or ""),
                    "vessel_type": vessel_type, "vessel": vessel, "pirate_control": pirate, "crew_held": crew,
                    "taken": _epoch(r.get("dateVesselTaken")), "text": _clean(r.get("otherDetails"))[:1200],
                    "title": "%s · %s" % (type_name, " ".join(str(r.get("place") or "").split()) or "at sea"), "url": UKMTO_PAGE})
    out.sort(key=lambda it: -it["when"])
    return guard_positions(out)


def parse_mdat_event(d, marker=None):
    """One SEVERINE event record -> the maritime record shape. The marker (from the list) carries the position
    when the record has none; the type's family becomes `category`, its label the type."""
    if not isinstance(d, dict) or not d.get("id"):
        return None
    try:
        lat, lon = float(d.get("lat") if d.get("lat") not in (None, "") else (marker or {}).get("lat")), float(d.get("lon") if d.get("lon") not in (None, "") else (marker or {}).get("lon"))
    except (TypeError, ValueError):
        return None
    if not (-90 <= lat <= 90 and -180 <= lon <= 180):
        return None
    try:
        when = float(d.get("start"))
    except (TypeError, ValueError):
        return None
    ty = d.get("type") or {}
    type_name = " ".join(str(ty.get("label") or "Incident").split())
    family = " ".join(str((ty.get("parent") or {}).get("label") or "").split())
    label = " ".join(str(d.get("label") or "").split())
    # the place is the label's tail: "Attempted boarding off Soyo, Angola" -> "off Soyo, Angola"
    place = label
    prefixes = sorted({type_name, type_name.split(" / ")[0], "Kidnapping", "Sea theft", "Sea robbery", "Suspicious activity", "Attempted boarding", "Illegal boarding"}, key=len, reverse=True)
    for prefix in prefixes:                                       # longest first, and only a whole word: "Kidnap" must not eat "Kidnapping"
        if prefix and label.lower().startswith(prefix.lower() + " "):
            place = label[len(prefix):].strip(" -:,")
            break
    pin = str(ty.get("color") or (marker or {}).get("color") or "")
    return {"kind": "maritime", "id": "mdat:%s" % d["id"], "number": None, "issuer": "MDAT-GoG", "type": type_name.split(" / ")[0].title() if type_name.lower().startswith("illegal boarding") else type_name.capitalize(),
            "category": family, "type_level": None, "pin": {"#000000": "Black", "#F4C328": "Yellow", "#E5DB2C": "Yellow", "#FFFFCC": "Pale"}.get(pin.upper(), pin),
            "level": 3 if family.lower() == "conflict spillover" and "attack" in type_name.lower() else maritime_level(type_name.replace(" / ", " / "), "", False),
            "when": when, "published": when, "lat": lat, "lon": lon, "place": place, "region": "GoG",
            "vessel_type": "", "vessel": "", "pirate_control": False, "crew_held": 0, "taken": None,
            "text": _clean(d.get("description"))[:1200], "title": "%s \u00b7 %s" % (type_name.split(" / ")[0].capitalize(), place or "Gulf of Guinea"),
            "url": MDAT_PAGE % d["id"]}


RECAAP_LEVELS = {"CAT1": 3, "CAT2": 2, "CAT3": 1, "CAT4": 1, "ATTEMPTED": 1}


def parse_recaap(data):
    """The portal's list -> the maritime record shape. The category (CAT 1..4) is ReCAAP's own grading and sets
    the level: CAT 1 (crew or ship taken) 3, CAT 2 (armed, violent) 2, CAT 3 and 4 and attempts 1; a hijack or
    kidnap is 3 whatever the category says."""
    out = []
    for r in data if isinstance(data, list) else []:
        if not isinstance(r, dict):
            continue
        try:
            lat, lon = float(r["positionLatitude"]), float(r["positionLongitude"])
        except (KeyError, TypeError, ValueError):
            continue
        if not (-90 <= lat <= 90 and -180 <= lon <= 180):
            continue
        when = _epoch(r.get("timeOfIncident"))
        if not when:
            continue
        type_name = " ".join(str(r.get("incidentType") or "Incident").split())
        cat = str(r.get("significanceLevelFinal") or "").strip().upper().replace(" ", "")
        level = RECAAP_LEVELS.get(cat, 1)
        if type_name.lower() in ("hijack", "kidnap"):
            level = 3
        label = ("CAT " + cat[3:]) if cat.startswith("CAT") else cat.capitalize()
        vessel = " ".join(str(r.get("shipName") or "").split())
        if len(vessel) < 3 or vessel.lower() in ("vessel", "unknown", "n/a", "-"):
            vessel = ""
        number = str(r.get("incidentNo") or "").strip() or None
        place = " ".join(str(r.get("positionSeaName") or "").split())
        out.append({"kind": "maritime", "id": "recaap:%s" % (number or r.get("id") or "%s:%s" % (lat, lon)), "number": number,
                    "issuer": "ReCAAP", "type": type_name, "category": label, "type_level": None, "pin": "",
                    "level": level, "when": when, "published": when, "lat": lat, "lon": lon, "place": place, "region": "Asia",
                    "vessel_type": " ".join(str(r.get("shipType") or "").split()).lower(), "vessel": vessel,
                    "flag": " ".join(str(r.get("shipFlag") or "").split()).title(), "imo": str(r.get("shipImoNumber") or "").strip(),
                    "pirate_control": type_name.lower() == "hijack", "crew_held": 0, "taken": None,
                    "text": _clean(r.get("detailsAttackMethod"))[:1200], "title": "%s \u00b7 %s" % (type_name, place or "at sea"), "url": RECAAP_PAGE})
    out.sort(key=lambda it: -it["when"])
    return guard_positions(out)


def fetch_recaap(now=None):
    import time
    from datetime import datetime, timezone
    now = now if now is not None else time.time()
    start = datetime.fromtimestamp(now - (MARITIME_DAYS + 1) * 86400, timezone.utc).strftime("%Y-%m-%d")
    end = datetime.fromtimestamp(now + 86400, timezone.utc).strftime("%Y-%m-%d")
    data = fetch_json(RECAAP_LIST % (start, end), timeout=20, what="ReCAAP incidents")
    if not isinstance(data, list):
        raise RuntimeError("ReCAAP answered a shape the parser does not know")
    got = parse_recaap(data)
    if not got and data:
        raise RuntimeError("ReCAAP answered %d records in a shape the parser does not know" % len(data))
    return got


def fetch_mdat(now=None):
    """The Gulf of Guinea: the markers of the last MARITIME_DAYS (plus a margin), each new one's record fetched once
    and kept in DATA/mdat-events.json; records never change once published."""
    import time
    from .common import DATA
    now = now if now is not None else time.time()
    markers = fetch_json(MDAT_MARKERS % (int(now - (MARITIME_DAYS + 7) * 86400), int(now + 86400)), timeout=15, what="MDAT-GoG markers")
    if not isinstance(markers, list):
        raise RuntimeError("MDAT-GoG answered a shape the parser does not know")
    store = DATA / "mdat-events.json"
    try:
        kept = json.loads(store.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        kept = {}
    out, fetched = [], 0
    for m in markers:
        if not isinstance(m, dict) or not m.get("id"):
            continue
        d = kept.get(m["id"])
        if d is None and fetched < 20:                                  # a burst of new events: the rest next time
            try:
                d = fetch_json(MDAT_EVENT % m["id"], timeout=12, what="MDAT-GoG event")
                fetched += 1
                if isinstance(d, dict) and d.get("id"):
                    kept[m["id"]] = d
            except Exception:                                          # noqa: BLE001 - this one next time
                d = None
        rec = parse_mdat_event(d, m) if d else None
        if rec:
            out.append(rec)
    if fetched:
        try:
            store.parent.mkdir(parents=True, exist_ok=True)
            write_json(store, kept, ensure_ascii=False)
        except OSError:
            pass
    out.sort(key=lambda it: -it["when"])
    return guard_positions(out)


def fetch_maritime():
    """Every centre's incidents in one list; a centre that fails is reported, not fatal, unless both fail."""
    import time
    problems, incidents = [], []
    try:
        data = fetch_json(UKMTO_ALL, timeout=15, what="UKMTO incidents")
        got = parse_incidents(data)
        if not got and (isinstance(data, list) and data):
            raise RuntimeError("UKMTO answered %d records in a shape the parser does not know" % len(data))
        incidents += got
    except Exception as e:                                             # noqa: BLE001
        problems.append("UKMTO: %s" % e)
    try:
        incidents += fetch_mdat()
    except Exception as e:                                             # noqa: BLE001
        problems.append("MDAT-GoG: %s" % e)
    try:
        incidents += fetch_recaap()
    except Exception as e:                                             # noqa: BLE001
        problems.append("ReCAAP: %s" % e)
    cutoff = time.time() - MARITIME_DAYS * 86400
    incidents = [it for it in incidents if it["when"] >= cutoff]
    if not incidents and any(p.startswith("UKMTO") for p in problems):
        # UKMTO (the Gulf and the Indian Ocean, most of the list) down and the others with nothing recent is
        # not a read: raising keeps the last good list (last_good) instead of replacing it with an empty one
        # that then stands as "0 · source not answering" until UKMTO is back
        raise RuntimeError("; ".join(problems))
    incidents.sort(key=lambda it: -it["when"])
    return {"incidents": incidents, "read": time.time(), "problems": problems}


def maritime_cached(max_age_min=15):
    import time
    from .common import DATA
    f = DATA / "last-maritime.json"
    try:
        c = json.loads(f.read_text(encoding="utf-8"))
        if time.time() - c.get("at", 0) < max_age_min * 60:
            return c["data"], 0.0, ""
    except (OSError, ValueError, KeyError):
        pass
    return last_good("maritime", fetch_maritime)


def cmd_maritime(args):
    import time
    data, stale_h, err = maritime_cached(args.max_age)
    note = stale_note("Maritime incidents", stale_h, err, args.stale) if err else ""
    items = (data or {}).get("incidents", [])
    if args.days:
        cutoff = time.time() - args.days * 86400
        items = [it for it in items if it["when"] >= cutoff]
    if args.table:
        print(note or "%d maritime incidents in the last %s days" % (len(items), args.days or MARITIME_DAYS))
        for it in items:
            print("  %-4s %-16s L%d %-6s %-22s %-8s %s" % (it.get("number") or "", it["type"][:16], it["level"], it["pin"][:6], it["place"][:22], it["vessel_type"][:8],
                                                        _age(int(time.time() - it["when"])) + " ago"))
    else:
        emit({"incidents": items, "note": note})


def chk_mdat():
    import time
    items = fetch_mdat()
    week = [it for it in items if time.time() - it["when"] < 7 * 86400]
    return "ok", "%d events in the Gulf of Guinea in the last %d days, %d this week%s" % (
        len(items), MARITIME_DAYS + 7, len(week),
        "; latest %s, %s, %s ago" % (items[0]["type"].lower(), items[0]["place"], _age(int(time.time() - items[0]["when"]))) if items else "")


def chk_recaap():
    import time
    items = fetch_recaap()
    week = [it for it in items if time.time() - it["when"] < 7 * 86400]
    places = {}
    for it in items:
        places[it["place"]] = places.get(it["place"], 0) + 1
    busiest = sorted(places.items(), key=lambda kv: -kv[1])[:3]
    return "ok", "%d incidents in Asia in the last %d days, %d this week%s%s" % (
        len(items), MARITIME_DAYS, len(week),
        ": " + ", ".join("%s (%d)" % kv for kv in busiest) if busiest else "",
        "; latest %s, %s, %s ago" % (items[0]["type"].lower(), items[0]["place"], _age(int(time.time() - items[0]["when"]))) if items else "")


def chk_maritime():
    import time
    data = fetch_json(UKMTO_ALL, timeout=15, what="UKMTO incidents")
    items = parse_incidents(data)
    cutoff = time.time() - MARITIME_DAYS * 86400
    items = [it for it in items if it["when"] >= cutoff]
    day = [it for it in items if time.time() - it["when"] < 86400]
    week = [it for it in items if time.time() - it["when"] < 7 * 86400]
    places = {}
    for it in week:
        places[it["place"]] = places.get(it["place"], 0) + 1
    busiest = sorted(places.items(), key=lambda kv: -kv[1])[:3]
    return "ok", "%d incidents listed (the last %d days); %d in the past day, %d this week%s%s" % (
        len(items), MARITIME_DAYS, len(day), len(week),
        ": " + ", ".join("%s (%d)" % kv for kv in busiest) if busiest else "",
        "; latest %s, %s, %s ago" % (items[0]["type"].lower(), items[0]["place"], _age(int(time.time() - items[0]["when"]))) if items else "")
