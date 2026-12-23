"""NGA navigational warnings: the hazard areas on the open oceans. NAVAREA IV (western North Atlantic) and XII
(eastern Pacific) plus HYDROLANT and HYDROPAC, from `msi.nga.mil/api/publications/broadcast-warn`
(status=active, output=json): a list of {msgYear, msgNumber, navArea, subregion, text, status, issueDate,
authority, ...}. The text is the broadcast itself, in the World-Wide Navigational Warning Service's conventions:

    NAVAREA IV 1234/26(11,26).
    WESTERN NORTH ATLANTIC.
    FLORIDA.
    1. HAZARDOUS OPERATIONS, ROCKET LAUNCHING
       281200Z TO 281600Z DEC, ALTERNATE
       291200Z TO 291600Z DEC IN AREAS BOUND BY:
       A. 28-35.00N 080-33.00W, 28-50.00N 079-30.00W,
          27-50.00N 079-30.00W, 28-25.00N 080-33.00W.
       B. 30-00.00N 075-00.00W, ...
    2. CANCEL THIS MSG 291700Z DEC 26.

The API answered 503 on the day this was written, so the parser is from the conventions, not from a live
sample: UNVERIFIED until `livemap-helper hazards --source nga` has been run against the live service and a
warning parsed (then drop this line). US government work, public domain."""
import re
import time
from datetime import datetime, timezone

from .common import clean, fetch_json
from .hazards import adapter

API = "https://msi.nga.mil/api/publications/broadcast-warn?status=active&output=json"
SPACE_RE = re.compile(r"HAZARDOUS OPERATIONS|ROCKET LAUNCH|SPACE DEBRIS|SPACE VEHICLE|RE-?ENTRY|MISSILE", re.I)
COORD_RE = re.compile(r"(\d{2,3})-(\d{2}(?:\.\d+)?)([NS])\s+(\d{3})-(\d{2}(?:\.\d+)?)([EW])")
TIME_RE = re.compile(r"(\d{2})(\d{2})(\d{2})Z\s+TO\s+(\d{2})(\d{2})(\d{2})Z\s+([A-Z]{3})(?:\s+(\d{2}))?")
MONTHS = {m: i for i, m in enumerate(("JAN", "FEB", "MAR", "APR", "MAY", "JUN", "JUL", "AUG", "SEP", "OCT", "NOV", "DEC"), 1)}
AREA_RE = re.compile(r"(?<![A-Z0-9])([A-Z])\.\s+((?:\d{2,3}-\d{2}(?:\.\d+)?[NS]\s+\d{3}-\d{2}(?:\.\d+)?[EW][,.\s]*)+)")


def _dm(d, m, hemi):
    v = int(d) + float(m) / 60
    return round(-v if hemi in "SW" else v, 4)


def parse_windows(text, issued):
    """'281200Z TO 281600Z DEC' (the year from the issue date, rolling over at December) -> [[start, end], ...]."""
    base = datetime.fromtimestamp(issued, timezone.utc)
    out = []
    for d1, h1, m1, d2, h2, m2, mon, yy in TIME_RE.findall(text):
        month = MONTHS.get(mon)
        if not month:
            continue
        year = 2000 + int(yy) if yy else (base.year + 1 if month < base.month - 6 else base.year)
        try:
            a = datetime(year, month, int(d1), int(h1), int(m1), tzinfo=timezone.utc).timestamp()
            b = datetime(year, month, int(d2), int(h2), int(m2), tzinfo=timezone.utc).timestamp()
        except ValueError:
            continue
        if b < a:
            b += 86400
        out.append([int(a), int(b)])
    return out


def parse_warning(w):
    """One API record -> a zone, or None when it is not a space-operations warning with an area and a time."""
    text = str(w.get("text") or "")
    if not SPACE_RE.search(text):
        return None
    issued = _issue_epoch(w.get("issueDate"))
    # cancel-this-message lines are not hazard windows
    body = re.sub(r"CANCEL THIS MSG[^\n.]*", "", text, flags=re.I)
    windows = parse_windows(body, issued)
    if not windows:
        return None
    areas = []
    for letter, coords in AREA_RE.findall(body):
        ring = [[_dm(a, b, h), _dm(c, d, g)] for a, b, h, c, d, g in COORD_RE.findall(coords)]
        if len(ring) >= 3:
            areas.append({"label": letter, "name": "", "ring": ring, "windows": windows})
    if not areas:
        ring = [[_dm(a, b, h), _dm(c, d, g)] for a, b, h, c, d, g in COORD_RE.findall(body)]
        if len(ring) >= 3:
            areas.append({"label": "A", "name": "", "ring": ring, "windows": windows})
    if not areas:
        return None
    kind = "reentry" if re.search(r"SPACE DEBRIS|RE-?ENTRY|SPACE VEHICLE", text, re.I) and not re.search(r"ROCKET LAUNCH", text, re.I) else "launch"
    what = re.search(r"HAZARDOUS OPERATIONS[,.]?\s*([A-Z ]{4,40}?)(?:\.|\n|\d)", text)
    place = text.split("\n")[1:3]
    mission = (what.group(1).strip().title() if what else ("Space debris" if kind == "reentry" else "Rocket launching"))
    ref = "%s %s/%s" % (w.get("navArea", ""), w.get("msgNumber", ""), str(w.get("msgYear", ""))[-2:])
    return {"id": "nga:" + ref.replace(" ", "-"), "kind": kind, "mission": clean(mission)[:60], "areas": areas,
            "first": min(x[0] for x in windows), "last": max(x[1] for x in windows), "issued": int(issued),
            "region": clean(" ".join(p.strip(". ") for p in place).title())[:40],
            "sources": [{"source": "nga", "ref": "NAVAREA " + ref, "url": "https://msi.nga.mil/NavWarnings"}]}


def _issue_epoch(text):
    for fmt in ("%d%H%MZ %b %Y", "%Y-%m-%dT%H:%M:%S", "%d%H%MZ %b %y"):
        try:
            return datetime.strptime(str(text or "").strip()[:19].upper() if "Z" in str(text or "") else str(text or "")[:19], fmt).replace(tzinfo=timezone.utc).timestamp()
        except ValueError:
            continue
    return time.time()


@adapter("nga", kept_hours=1.0)
def fetch_nga():
    doc = fetch_json(API, timeout=20, what="NGA navigational warnings")
    rows = doc.get("broadcast-warn") if isinstance(doc, dict) else doc
    if not isinstance(rows, list):
        raise ValueError("the warnings were not a list")
    zones = []
    for w in rows:
        if isinstance(w, dict) and str(w.get("navArea", "")) in ("4", "12", "A", "P", "IV", "XII"):
            z = parse_warning(w)
            if z:
                zones.append(z)
    return zones


def chk_nga():
    try:
        doc = fetch_json(API + "&navArea=4", timeout=15, what="NGA navigational warnings")
        rows = doc.get("broadcast-warn") if isinstance(doc, dict) else doc
        n = sum(1 for w in rows if isinstance(w, dict) and SPACE_RE.search(str(w.get("text", ""))))
        return "ok", "%d NAVAREA IV warnings in force, %d about rockets or debris" % (len(rows), n)
    except Exception as e:                                              # noqa: BLE001
        return "error", str(e)[:120]
