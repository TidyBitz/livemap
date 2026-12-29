"""NGA navigational warnings: the hazard areas on the open oceans. NAVAREA IV (western North Atlantic) and XII
(eastern Pacific), HYDROLANT, HYDROPAC and HYDROARC, from `msi.nga.mil/api/publications/broadcast-warn`
(status=active, output=json): a list of {msgYear, msgNumber, navArea, subregion, text, status, issueDate,
authority, ...}. When the API does not answer (it served a maintenance page for all of December 2026), the same
warnings come from NGA's daily memoranda - plain text, one file per area, every warning in force, at
`msi.nga.mil/apology_objects/DailyMem<IV|XII|LAN|PAC|ARC>.txt` - which the parser reads with the same rules.

The text is the broadcast itself, in the World-Wide Navigational Warning Service's conventions (verified on
the daily memoranda of 29 Dec 2026, NAVAREA XII 907/26 and 909/26, Vandenberg's Falcon 9 windows):

    202022Z DEC 26
    NAVAREA XII 909/26.
    NORTH PACIFIC.
    CALIFORNIA.
    1. HAZARDOUS OPERATIONS, ROCKET LAUNCHING:
       A. 301821Z TO 302244Z DEC, ALTERNATE
          311807Z TO 312230Z DEC, 011752Z TO 012215Z
          AND 021738Z TO 022201Z JAN 27
          IN AREA BOUND BY
          32-05.00N 119-08.00W, 32-30.00N 119-18.00W, ...
       B. 301821Z TO 302245Z DEC, ALTERNATE ...
    2. CANCEL THIS MSG 022321Z JAN 27.

Each lettered area carries its own windows; a month names the windows before it back to the previous month
("011752Z TO 012215Z AND 021738Z TO 022201Z JAN 27" are both January); Kourou's debris warnings are daily
("0934Z TO 1014Z DAILY 23 DEC THRU 22 JAN 27"). Anything that does not fit is skipped, never guessed at.
US government work, public domain."""
import re
import time
from datetime import datetime, timedelta, timezone

from .common import clean, fetch_json, _http
from .hazards import adapter

API = "https://msi.nga.mil/api/publications/broadcast-warn?status=active&output=json"
MEMOS = (("IV", "https://msi.nga.mil/apology_objects/DailyMemIV.txt"), ("XII", "https://msi.nga.mil/apology_objects/DailyMemXII.txt"),
         ("HYDROLANT", "https://msi.nga.mil/apology_objects/DailyMemLAN.txt"), ("HYDROPAC", "https://msi.nga.mil/apology_objects/DailyMemPAC.txt"),
         ("HYDROARC", "https://msi.nga.mil/apology_objects/DailyMemARC.txt"))
# a space-operations warning: rockets, debris, re-entries. Plain "HAZARDOUS OPERATIONS" alone is a gunnery or
# missile range (XII 844-846/26, the Navy off San Clemente; 745/26, PMRF's W-188), which is not a launch.
SPACE_RE = re.compile(r"ROCKET LAUNCH|SPACE DEBRIS|SPACE VEHICLE|SPACE OPERATIONS|RE-?ENTRY|MISSILE LAUNCH|LAUNCH VEHICLE", re.I)
COORD_RE = re.compile(r"(\d{2,3})-(\d{2}(?:\.\d+)?)([NS])\s+(\d{3})-(\d{2}(?:\.\d+)?)([EW])")
WINDOW_RE = re.compile(r"(\d{2})(\d{2})(\d{2})Z\s+TO\s+(\d{2})(\d{2})(\d{2})Z")
DAILY_RE = re.compile(r"(\d{2})(\d{2})Z\s+TO\s+(\d{2})(\d{2})Z\s+DAILY\s+(\d{1,2})\s+([A-Z]{3})(?:\s+(\d{2}))?\s+THRU\s+(\d{1,2})\s+([A-Z]{3})(?:\s+(\d{2}))?")
MONTH_RE = re.compile(r"\b(JAN|FEB|MAR|APR|MAY|JUN|JUL|AUG|SEP|OCT|NOV|DEC)\b(?:\s+(\d{2})\b)?")
MONTHS = {m: i for i, m in enumerate(("JAN", "FEB", "MAR", "APR", "MAY", "JUN", "JUL", "AUG", "SEP", "OCT", "NOV", "DEC"), 1)}
AREA_HEAD_RE = re.compile(r"(?m)^\s*([A-Z])\.\s")                   # "   A. 301821Z TO ..." - a lettered sub-area
DTG_RE = re.compile(r"(?m)^(\d{6}Z [A-Z]{3} \d{2})\s*$")             # a memo message starts at its date-time group
ID_RE = re.compile(r"^(NAVAREA\s+[IVX]+|HYDROLANT|HYDROPAC|HYDROARC)\s+(\d+)/(\d{2})", re.M)


def _dm(d, m, hemi):
    v = int(d) + float(m) / 60
    return round(-v if hemi in "SW" else v, 4)


def _year_for(month, base):
    """The year of a month named without one: the issue's year, or the next when the month is well behind it."""
    return base.year + 1 if month < base.month - 6 else base.year


def parse_windows(text, issued):
    """The hazard windows in a piece of text, [[start, end], ...] in epoch seconds.

    '281200Z TO 281600Z DEC' is day-hour-minute; a month token names every window before it back to the previous
    month token, so '011752Z TO 012215Z AND 021738Z TO 022201Z JAN 27' gives two January windows; a window with no
    month after it at all takes the issue's month. 'HHMMZ TO HHMMZ DAILY d MON THRU d MON' is one window a day."""
    base = datetime.fromtimestamp(issued, timezone.utc)
    out = []
    for h1, m1, h2, m2, d1, mon1, y1, d2, mon2, y2 in DAILY_RE.findall(text):
        if mon1 not in MONTHS or mon2 not in MONTHS:
            continue
        ya = 2000 + int(y1) if y1 else (2000 + int(y2) if y2 and MONTHS[mon2] >= MONTHS[mon1] else _year_for(MONTHS[mon1], base))
        yb = 2000 + int(y2) if y2 else (ya + 1 if MONTHS[mon2] < MONTHS[mon1] else ya)
        try:
            first = datetime(ya, MONTHS[mon1], int(d1), tzinfo=timezone.utc)
            last = datetime(yb, MONTHS[mon2], int(d2), tzinfo=timezone.utc)
        except ValueError:
            continue
        day = first
        while day <= last and len(out) < 62:
            a = day.replace(hour=int(h1), minute=int(m1))
            b = day.replace(hour=int(h2), minute=int(m2))
            if b < a:
                b += timedelta(days=1)
            out.append([int(a.timestamp()), int(b.timestamp())])
            day += timedelta(days=1)
    plain = DAILY_RE.sub(" ", text)
    months = [(m.start(), MONTHS[m.group(1)], m.group(2)) for m in MONTH_RE.finditer(plain)]
    for w in WINDOW_RE.finditer(plain):
        after = [(mo, yy) for pos, mo, yy in months if pos > w.end()]
        month, yy = after[0] if after else (base.month, None)
        year = 2000 + int(yy) if yy else _year_for(month, base)
        d1, h1, m1, d2, h2, m2 = w.groups()
        try:
            a = datetime(year, month, int(d1), int(h1), int(m1), tzinfo=timezone.utc)
            b = datetime(year, month, int(d2), int(h2), int(m2), tzinfo=timezone.utc)
        except ValueError:
            continue
        if b < a:
            b += timedelta(days=1)
        out.append([int(a.timestamp()), int(b.timestamp())])
    return out


def _ring(text):
    return [[_dm(a, b, h), _dm(c, d, g)] for a, b, h, c, d, g in COORD_RE.findall(text)]


def parse_warning(w):
    """One warning record {navArea, msgNumber, msgYear, issueDate, text} -> a zone, or None when it is not a
    space-operations warning with at least one window and one area of three or more positions."""
    text = str(w.get("text") or "")
    if not SPACE_RE.search(text):
        return None
    issued = _issue_epoch(w.get("issueDate"))
    body = re.sub(r"CANCEL (?:THIS MSG|[A-Z ]+ \d+/\d+)[^\n]*", "", text, flags=re.I)   # cancellations are not windows
    body = body.split("HAZARDOUS OPERATIONS", 1)[-1] if "HAZARDOUS OPERATIONS" in body else body
    whole = parse_windows(body, issued)
    areas = []
    heads = list(AREA_HEAD_RE.finditer(body))
    if heads:
        for i, h in enumerate(heads):                          # each lettered area: its own windows, else the message's
            seg = body[h.end():heads[i + 1].start() if i + 1 < len(heads) else len(body)]
            ring = _ring(seg)
            windows = parse_windows(seg, issued) or whole
            if len(ring) >= 3 and windows:
                areas.append({"label": h.group(1), "name": "", "ring": ring, "windows": windows})
    if not areas:
        ring = _ring(body)
        if len(ring) >= 3 and whole:
            areas.append({"label": "A", "name": "", "ring": ring, "windows": whole})
    if not areas:
        return None
    windows = [x for a in areas for x in a["windows"]]
    kind = "reentry" if re.search(r"SPACE DEBRIS|RE-?ENTRY|SPACE VEHICLE", text, re.I) and not re.search(r"ROCKET LAUNCH", text, re.I) else "launch"
    what = re.search(r"HAZARDOUS OPERATIONS[,.]?\s*([A-Z][A-Z ]{3,40}?)(?:[:.]|\n|\d)", text)
    lines = [ln.strip(". ") for ln in text.split("\n") if ln.strip()]
    place = [ln for ln in lines[1:4] if ln.isupper() and not ln[0].isdigit() and "HAZARDOUS" not in ln][:2]
    mission = (what.group(1).strip().title() if what else ("Space debris" if kind == "reentry" else "Rocket launching"))
    ref = "%s %s/%s" % (w.get("navArea", ""), w.get("msgNumber", ""), str(w.get("msgYear", ""))[-2:])
    return {"id": "nga:" + ref.replace(" ", "-"), "kind": kind, "mission": clean(mission)[:60], "areas": areas,
            "first": min(x[0] for x in windows), "last": max(x[1] for x in windows), "issued": int(issued),
            "region": clean(" ".join(place).title())[:40],
            "sources": [{"source": "nga", "ref": ("NAVAREA " if str(w.get("navArea", "")).isalpha() and len(str(w.get("navArea", ""))) <= 3 else "") + ref, "url": "https://msi.nga.mil/NavWarnings"}]}


def parse_memo(text, area):
    """A daily memorandum -> warning records like the API's. A message starts at a line that is only a date-time
    group ("290832Z DEC 26"); its second line names it ("NAVAREA XII 909/26."). The banner above the first DTG
    and the old GENADMIN-headed messages at the end (no DTG, 2021-22 lights) are left out."""
    out = []
    parts = DTG_RE.split(text)
    for i in range(1, len(parts) - 1, 2):
        dtg, body = parts[i], parts[i + 1].strip("\n")
        m = ID_RE.search(body)
        if not m:
            continue
        out.append({"navArea": m.group(1).replace("NAVAREA", "").strip() or area, "msgNumber": m.group(2), "msgYear": "20" + m.group(3),
                    "issueDate": dtg, "text": body})
    return out


def _issue_epoch(text):
    raw = str(text or "").strip()
    for fmt in ("%d%H%MZ %b %y", "%d%H%MZ %b %Y", "%Y-%m-%dT%H:%M:%S"):
        try:
            return datetime.strptime(raw[:19].upper() if "Z" in raw else raw[:19], fmt).replace(tzinfo=timezone.utc).timestamp()
        except ValueError:
            continue
    return time.time()


def _zones(rows):
    zones = []
    for w in rows:
        if not isinstance(w, dict):
            continue
        try:
            z = parse_warning(w)
        except (ValueError, TypeError, KeyError, IndexError):
            continue                                           # one unreadable warning does not take the list down
        if z:
            zones.append(z)
    return zones


def fetch_memos():
    """The five daily memoranda -> (records, notes): a file that fails is a note, not the end of the fetch."""
    rows, notes = [], []
    for area, url in MEMOS:
        try:
            _status, _hdrs, body, _t = _http(url, timeout=15)
            rows += parse_memo(body.decode("utf-8", "replace"), area)
        except Exception as e:                                  # noqa: BLE001
            notes.append("%s: %s" % (area, str(e)[:80]))
    return rows, notes


@adapter("nga", kept_hours=1.0)
def fetch_nga():
    try:
        doc = fetch_json(API, timeout=20, what="NGA navigational warnings")
        rows = doc.get("broadcast-warn") if isinstance(doc, dict) else doc
        if not isinstance(rows, list):
            raise ValueError("the warnings were not a list")
    except Exception as api_err:                                # noqa: BLE001 - the API is down: the daily memoranda
        rows, notes = fetch_memos()
        if not rows:
            raise ValueError("API: %s; memoranda: %s" % (str(api_err)[:80], "; ".join(notes) or "empty")) from None
    return _zones(rows)


def chk_nga():
    try:
        doc = fetch_json(API + "&navArea=4", timeout=15, what="NGA navigational warnings")
        rows = doc.get("broadcast-warn") if isinstance(doc, dict) else doc
        n = sum(1 for w in rows if isinstance(w, dict) and SPACE_RE.search(str(w.get("text", ""))))
        return "ok", "%d NAVAREA IV warnings in force, %d about rockets or debris" % (len(rows), n)
    except Exception as e:                                      # noqa: BLE001
        rows, notes = fetch_memos()
        if rows:
            n = sum(1 for w in rows if SPACE_RE.search(str(w.get("text", ""))))
            return "ok", "API down (%s); the daily memoranda: %d warnings in force, %d about rockets or debris" % (str(e)[:50], len(rows), n)
        return "error", "API: %s; memoranda: %s" % (str(e)[:60], "; ".join(notes)[:80] or "nothing")
