"""Launch and reentry hazard zones from the US Coast Guard's Broadcast Notices to Mariners.

Before every launch, booster landing and capsule reentry off the US coasts, the Coast Guard district posts a
"SPACE OPERATIONS" notice: the mission by name, each hazard area as a ring of corner coordinates, and the hazard
windows in Zulu time for the primary day and every backup day. A later "CANCELLATION" notice withdraws one.
The notices are plain pages at navcen.uscg.gov; the search page is a GET with the district and a date range and
its table is in the HTML, so no browser is needed. Three districts cover the US launch sites: Southeast (Cape
Canaveral), Heartland (Starship, the Gulf) and Southwest (Vandenberg).

What the map gets: zones with their rings and windows, so the layer can draw a box only in the hour around a
window - dashed before, solid while the hazard is live - and say "SpaceX R-9 · hazard zone · window in 40 min".
Nothing downloaded is code: the pages are read with regular expressions, never rendered.
"""
import json
import re
import time
from datetime import datetime, timezone

from .common import DATA, _http, clean, emit, last_good, write_json
from .hazards import adapter

NAVCEN = "https://navcen.uscg.gov"
SEARCH = NAVCEN + "/broadcast-notice-to-mariners-search-results?district=%d&sector=0&date-range=%s:%s&page=%d"
MESSAGE = NAVCEN + "/broadcast-notice-to-mariners-message?guid=%s"
DISTRICTS = {7: "Southeast", 8: "Heartland", 11: "Southwest"}      # Cape Canaveral; Starship and the Gulf; Vandenberg
ZONES = DATA / "spaceops.json"
NOTICES = DATA / "spaceops-notices.json"                            # notice text by guid: a notice never changes once posted
PAGES = 3                                                           # result pages per district per run (10 rows each)
LOOK_BACK_DAYS, LOOK_AHEAD_DAYS = 21, 1                             # notices are posted up to three weeks ahead

ROW_RE = re.compile(r'href="[^"]*?broadcast-notice-to-mariners-message\?guid=(\d+)"[^>]*>\s*([^<]*?)\s*<', re.I)
MONTHS = {m: i for i, m in enumerate(("JAN", "FEB", "MAR", "APR", "MAY", "JUN", "JUL", "AUG", "SEP", "OCT", "NOV", "DEC"), 1)}
COORD_RE = re.compile(r"(\d{2,3})-(\d{2})(?:-(\d{2}(?:\.\d+)?))?\s*([NS])\s*/\s*(\d{2,3})-(\d{2})(?:-(\d{2}(?:\.\d+)?))?\s*([EW])")
DECIMAL_RE = re.compile(r"(-?\d{1,2}\.\d{3,})\s+(-?\d{1,3}\.\d{3,})")   # "33.578555 -119.182983" in the Southwest's other format
AREA_RE = re.compile(r"(?:^|\n|\s)([A-Z])[.:]\s*(?:([A-Z][A-Z /&-]{3,60}?):\s*)?FROM\s+(.*?)(?:TO BEGINNING|\n\s*[A-Z][.:]\s|\n\s*2\.)", re.S)
WINDOW_RE = re.compile(r"(\d{2})/(\d{4})\s+([A-Z]{3})\s+(\d{2})\s+TO\s+(\d{2})/(\d{4})\s+([A-Z]{3})\s+(\d{2})")
MISSION_RES = (re.compile(r"HAZARD AREAS? FOR\s+(.+?)\s+(?:LAUNCH|MISSION|OPERATIONS)", re.S),
               re.compile(r"FOR THE RE-?ENTRY OF\s+(.+?)\s+(?:RE-?ENTRY\s+)?WITHIN", re.S),
               re.compile(r"FOR\s+(?:THE\s+)?(.+?)\s+(?:RE-?ENTRY|RECOVERY)", re.S))
CANCEL_RE = re.compile(r"CANCEL(?:LATION OF|S|LED)?\s+(?:CGD-?\w+\s+)?BNM\s+(\d{3,4}-\d{2})", re.I)
MSGID_RE = re.compile(r"\b(CGD-?[A-Z0-9]+)\s+BNM\s+(\d{3,4}-\d{2})\b")


def _dms(d, m, s, hemi):
    v = int(d) + int(m) / 60 + (float(s) if s else 0) / 3600
    return -v if hemi in "SW" else v


def parse_ring(text):
    """Every coordinate in `text`, in order, as [lat, lon]; the two formats the districts use."""
    pts = [[round(_dms(a, b, c, h), 4), round(_dms(d, e, f, g), 4)] for a, b, c, h, d, e, f, g in COORD_RE.findall(text)]
    if not pts:
        pts = [[float(a), float(b)] for a, b in DECIMAL_RE.findall(text) if -90 <= float(a) <= 90 and -180 <= float(b) <= 180]
    if len(pts) > 1 and pts[0] == pts[-1]:
        pts.pop()
    return pts


def parse_windows(text, issued):
    """'28/0148 DEC 26 TO 28/0611 DEC 26.' lines -> [[start, end], ...] as unix times (Zulu)."""
    out = []
    for d1, t1, mo1, y1, d2, t2, mo2, y2 in WINDOW_RE.findall(text):
        try:
            a = datetime(2000 + int(y1), MONTHS[mo1], int(d1), int(t1[:2]), int(t1[2:]), tzinfo=timezone.utc).timestamp()
            b = datetime(2000 + int(y2), MONTHS[mo2], int(d2), int(t2[:2]), int(t2[2:]), tzinfo=timezone.utc).timestamp()
        except (KeyError, ValueError):
            continue
        if b < a:
            b += 86400
        if a > issued - 7 * 86400:                                  # a window well before the notice is a typo
            out.append([int(a), int(b)])
    return out


def parse_notice(text, guid="", issued=0.0, district=0):
    """One notice's text -> a zone, or None when it is not a space-operations notice with areas and windows.

    Areas come as 'A. FROM lat/lon TO ... TO BEGINNING' (launches: one letter per box) or 'A: TRUNK / STAGE
    SEPARATION HAZARD AREA: FROM ...' (reentries: a name per box). Windows come in a later numbered paragraph,
    'A.' then its lines, or, in reentry notices, on the same line as the area's name. Each area gets the windows
    under its own letter; when there are none, every window in the notice."""
    t = text.replace("\r", "")
    body = t
    kind = "reentry" if re.search(r"RE-?ENTRY", t) and not re.search(r"LAUNCH OPERATIONS", t) else "launch"
    mission = ""
    for rx in MISSION_RES:
        m = rx.search(t)
        if m:
            mission = " ".join(m.group(1).split())
            break
    mission = re.sub(r"^(?:THE\s+)?", "", mission)[:60]
    areas = []
    for letter, name, coords in AREA_RE.findall(body):
        ring = parse_ring(coords)
        if len(ring) >= 3:
            areas.append({"label": letter, "name": (name or "").strip().title(), "ring": ring})
    if not areas:
        return None
    # windows: the paragraph after the areas, split by the same letters
    tail = body[body.find("HAZARD PERIOD"):] if "HAZARD PERIOD" in body else body
    by_letter = {}
    for m in re.finditer(r"(?:^|\n)\s*([A-Z])[.:]\s*([^\n]*(?:\n(?!\s*[A-Z][.:]\s)[^\n]*)*)", tail):
        wins = parse_windows(m.group(2), issued)
        if wins:
            by_letter.setdefault(m.group(1), []).extend(wins)
    all_windows = parse_windows(tail, issued)
    if not all_windows:
        return None
    for a in areas:
        a["windows"] = by_letter.get(a["label"]) or all_windows
    ids = MSGID_RE.search(t)
    msg, office = (ids.group(2) if ids else ""), (ids.group(1) if ids else "")
    return {"id": "uscg:" + str(guid), "guid": str(guid), "msg": msg, "office": office,
            "district": district, "kind": kind, "mission": clean(mission) or ("Reentry" if kind == "reentry" else "Launch"),
            "areas": areas, "issued": int(issued), "url": MESSAGE % guid if guid else "",
            "first": min(w[0] for a in areas for w in a["windows"]), "last": max(w[1] for a in areas for w in a["windows"]),
            "sources": [{"source": "uscg", "ref": "%s BNM %s" % (office, msg), "url": MESSAGE % guid if guid else ""}]}


def parse_cancellation(text):
    m = CANCEL_RE.search(text)
    return m.group(1) if m else ""


def _notice_text(html):
    """The notice body out of its page: the text between 'Message Originator' and 'BT', tags stripped."""
    s = re.sub(r"<(script|style)[^>]*>.*?</\1>", " ", html, flags=re.S | re.I)
    s = re.sub(r"<br\s*/?>|</p>|</div>|</tr>", "\n", s, flags=re.I)
    s = re.sub(r"<[^>]+>", " ", s)
    s = s.replace("&amp;", "&").replace("&nbsp;", " ").replace("&#039;", "'").replace("&quot;", '"')
    i = s.find("Message Originator")
    if i >= 0:
        s = s[i:]
    j = s.rfind("\nBT")
    if j > 0:
        s = s[:j + 3]
    return "\n".join(line.strip() for line in s.split("\n") if line.strip())


def _issued(text):
    m = re.search(r"/\s*\w{3},\s*(\d{1,2}\s+\w{3}\s+\d{4}\s+\d{2}:\d{2}:\d{2})\s*([+-]\d{4})", text)
    if not m:
        return time.time()
    try:
        return datetime.strptime(m.group(1) + " " + m.group(2), "%d %b %Y %H:%M:%S %z").timestamp()
    except ValueError:
        return time.time()


def fetch_zones(log=print):
    """The three districts' space-operations notices for the past three weeks and the day ahead: SAFETY notices
    parsed into zones, CANCELLATION notices applied. Notice pages are cached by guid for good."""
    try:
        cache = json.loads(NOTICES.read_text(encoding="utf-8")) if NOTICES.exists() else {}
    except (OSError, ValueError):
        cache = {}
    now = time.time()
    since = datetime.fromtimestamp(now - LOOK_BACK_DAYS * 86400, timezone.utc).strftime("%Y-%m-%d")
    until = datetime.fromtimestamp(now + LOOK_AHEAD_DAYS * 86400, timezone.utc).strftime("%Y-%m-%d")
    zones, cancelled, problems = [], set(), []
    for district, name in DISTRICTS.items():
        rows = []
        for page in range(PAGES):
            try:
                status, _h, body, _t = _http(SEARCH % (district, since, until, page), timeout=20)
            except Exception as e:                                      # noqa: BLE001 - one district down is a note, not a stop
                problems.append("%s district: %s" % (name, str(e)[:80]))
                break
            html = body.decode("utf-8", "replace")
            found = 0
            for tr in re.split(r"<tr[\s>]", html, flags=re.I)[1:]:       # one table row per notice
                m = ROW_RE.search(tr)
                if not m:
                    continue
                found += 1
                cells = re.sub(r"<[^>]+>", " ", tr).upper()
                if "SPACE OPERATIONS" in cells:
                    rows.append((m.group(1), m.group(2).strip(), "CANCELLATION" in cells))
            if found < 10:
                break
        for guid, msgid, is_cancel in rows:
            text = cache.get(guid)
            if text is None:
                try:
                    status, _h, body, _t = _http(MESSAGE % guid, timeout=20)
                    text = _notice_text(body.decode("utf-8", "replace"))
                    cache[guid] = text
                except Exception as e:                                  # noqa: BLE001
                    problems.append("notice %s: %s" % (msgid, str(e)[:80]))
                    continue
            if is_cancel or "CANCELLATION" in text[:300].upper():
                target = parse_cancellation(text)
                if target:
                    cancelled.add(target)
                continue
            zone = parse_notice(text, guid, _issued(text), district)
            if zone:
                zone["region"] = name
                zones.append(zone)
    # a cancellation names the message number; the newest SAFETY notice with that number is the one withdrawn
    live = [z for z in zones if z["msg"] not in cancelled and z["last"] > now - 6 * 3600]
    live.sort(key=lambda z: z["first"])
    # the cache keeps a month of notices
    keep = {g: t for g, t in cache.items()}
    if len(keep) > 400:
        keep = dict(list(keep.items())[-400:])
    write_json(NOTICES, keep)
    return {"zones": live, "problems": problems, "at": int(now), "cancelled": sorted(cancelled)}


@adapter("uscg", kept_hours=1.0)
def fetch_uscg():
    """The hazards framework's view of this source: the live zones only."""
    return fetch_zones(log=lambda m: None)["zones"]


def cmd_spaceops(args):
    """Print the live hazard zones (cached for an hour; the notices are posted days ahead)."""
    max_age = getattr(args, "max_age", 1.0) or 1.0
    try:
        if ZONES.exists() and time.time() - ZONES.stat().st_mtime < max_age * 3600:
            emit(json.loads(ZONES.read_text(encoding="utf-8")))
            return
    except (OSError, ValueError):
        pass
    result, hours, err = last_good("spaceops", lambda: fetch_zones(log=lambda m: None))
    if result is None:
        result = {"zones": [], "problems": [err or "no answer"], "at": int(time.time())}
    elif err:
        result = dict(result, note="stale: %s" % err)
    write_json(ZONES, result)
    emit(result)


def chk_spaceops():
    try:
        status, _h, body, t = _http(SEARCH % (11, "2026-12-01", "2026-12-31", 0), timeout=15)
        n = len(ROW_RE.findall(body.decode("utf-8", "replace")))
        return ("ok", "%d notices listed (%.1f s)" % (n, t)) if n else ("warn", "the search page listed no notices")
    except Exception as e:                                              # noqa: BLE001
        return "error", str(e)[:120]
