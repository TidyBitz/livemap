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

from .common import DATA, _http, clean, fetch_json, safe_xml, write_json
from .hazards import adapter

LIST = "https://tfr.faa.gov/tfrapi/exportTfrList"
DETAIL = "https://tfr.faa.gov/download/detail_%s.xml"
CACHE = DATA / "faa-tfr-details.json"                               # detail XML text by NOTAM id: a NOTAM never changes
SPACE = "SPACE OPERATIONS"


def _coord(text):
    m = re.match(r"\s*(\d+(?:\.\d+)?)\s*([NSEW])\s*$", text or "")
    if not m:
        return None
    v = float(m.group(1))
    return -v if m.group(2) in "SW" else v


def _epoch(text):
    from datetime import datetime, timezone
    try:
        return datetime.strptime(text.strip()[:19], "%Y-%m-%dT%H:%M:%S").replace(tzinfo=timezone.utc).timestamp()
    except (ValueError, AttributeError):
        return None


def parse_detail(xml_text, notam_id, description=""):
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
            areas.append({"label": chr(65 + i), "name": ("to %s %s" % (upper, uom.lower())).strip() if upper else "", "ring": ring, "windows": [[int(start), int(end)]]})
    if not areas:
        return None
    text = " ".join((not_.findtext(".//txtDescrUSNS") or "").split())
    issued = _epoch(not_.findtext("dateIssued") or "") or time.time()
    kind = "reentry" if re.search(r"re-?entry|landing|recovery", (description + " " + text), re.I) and not re.search(r"launch", description + " " + text, re.I) else "launch"
    place = re.sub(r",\s*(Sunday|Monday|Tuesday|Wednesday|Thursday|Friday|Saturday).*$", "", description).strip()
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


def chk_faa():
    try:
        rows = fetch_json(LIST, timeout=10, what="FAA TFR list")
        n = sum(1 for r in rows if isinstance(r, dict) and str(r.get("type", "")).upper() == SPACE)
        return "ok", "%d TFRs listed, %d space operations" % (len(rows), n)
    except Exception as e:                                              # noqa: BLE001
        return "error", str(e)[:120]
