"""The data a layer needs, fetched by itself.

A fresh install has none of the downloaded data: the seasonal maps and night lights (NASA, about 35 MB), the
border files with the plate boundaries (Natural Earth and PB2002, about 12 MB), the GeoIP database (DB-IP,
about 20 MB) and the oil and gas infrastructure (BSEE and OpenStreetMap, a few MB). Until 0.49 each waited for a
Download button on the Status page, so a layer switched on - even by default - stayed empty. Now the wallpaper
asks `setup --check --what ...` for what its switched-on layers lack and runs `setup --what ...` to fetch it,
with the first start always fetching the maps and borders. The Status page's buttons become Update: fetch the
latest files again. The hi-res seasonal set (330 MB) stays a button.

State in DATA/setup.json: {"running": [...], "tried": {what: epoch}, "failed": {what: "why"}, "first": epoch,
"took": {what: seconds}}.
A failed download is tried again after six hours, not sooner, so an offline machine is left alone. The status
command reads `running` to say "downloading now" beside the source.
"""
import argparse
import contextlib
import json
import os
import sys
import time

from .common import BORDERS, DATA, GEOIP, NE_FILES, PLATES_FILE, ROADS_FILE, emit, write_json

STATE = DATA / "setup.json"
RETRY = 6 * 3600
SIZE = {"maps": "about 35 MB", "hires": "about 330 MB, several minutes", "borders": "about 26 MB", "geoip": "about 20 MB",
        "infrastructure": "a few MB, but several minutes"}
LABEL = {"maps": "the seasonal maps and night lights", "hires": "the hi-res seasonal maps", "borders": "the border data", "geoip": "the GeoIP database",
         "infrastructure": "the oil and gas infrastructure"}
FIRST = ["maps", "borders"]                        # what every install gets, whatever is switched on


def read_state():
    try:
        s = json.loads(STATE.read_text(encoding="utf-8"))
        return s if isinstance(s, dict) else {}
    except (OSError, ValueError):
        return {}


def write_state(s):
    DATA.mkdir(parents=True, exist_ok=True)
    write_json(STATE, s)


def _alive(pid):
    """Whether a process with this pid exists (Linux: /proc). A pid of 0 or an unreadable /proc counts as alive, so an
    odd system falls back to the time limit alone."""
    if not pid:
        return True
    try:
        return os.path.exists("/proc/%d" % int(pid))
    except (ValueError, OSError):
        return True


def running():
    """What is being downloaded right now, as a set. The state carries the pid of the run and the time of its last
    heartbeat (refreshed per item): a run whose process is gone, or silent for an hour, is a dead one. The pid is what
    lets a long infrastructure sweep keep its lock, and a run killed with plasmashell release it at once."""
    s = read_state()
    if not _alive(s.get("running_pid")):
        return set()
    if time.time() - float(s.get("running_since") or 0) > 3600:
        return set()
    return set(s.get("running") or [])


def geoip_opens():
    """The GeoIP file is there and the reader accepts it (a short or wrong file is as good as missing)."""
    if not GEOIP.exists():
        return False
    try:
        import maxminddb
    except ImportError:
        return True                                   # cannot be checked without the reader; existence will do
    try:
        with maxminddb.open_database(str(GEOIP)):
            return True
    except Exception:                                 # noqa: BLE001 - any reader error means "not usable"
        return False


def missing(what):
    if what == "maps":
        return not (all((DATA / "base" / ("%02d.jpg" % i)).exists() for i in range(1, 13)) and (DATA / "night.jpg").exists())
    if what == "hires":
        from .common import have_hires
        return not have_hires()
    if what == "borders":
        return not all((BORDERS / (n + ".geojson")).exists() for n in NE_FILES + [PLATES_FILE, ROADS_FILE])
    if what == "geoip":
        return not geoip_opens()
    if what == "infrastructure":
        from .infra import INFRA
        if not INFRA.exists():
            return True
        try:                                          # a partial set (the time budget ran out) wants another pass
            return bool(json.loads(INFRA.read_text(encoding="utf-8")).get("partial"))
        except (OSError, ValueError):
            return True
    return False


def needed(wanted, state):
    """Of `wanted` (plus the first-start set when nothing was ever fetched): what is missing, not being fetched,
    and not tried within the last six hours."""
    now = time.time()
    run = running()
    want = list(wanted)
    if not state.get("first"):
        want = FIRST + [w for w in want if w not in FIRST]
    out = []
    for w in want:
        if w not in SIZE or w in out or w in run or not missing(w):
            continue
        if now - float((state.get("tried") or {}).get(w) or 0) < RETRY:
            continue
        out.append(w)
    return out


def fetch(what):
    """One download, the fetch command's own chatter sent to stderr (stdout is the JSON answer)."""
    with contextlib.redirect_stdout(sys.stderr):
        if what == "maps":
            from .fetch import cmd_fetch_maps
            cmd_fetch_maps(argparse.Namespace(hires=False, ocean_from=None))
        elif what == "hires":
            from .fetch import cmd_fetch_maps
            cmd_fetch_maps(argparse.Namespace(hires=True, ocean_from=None))
        elif what == "borders":
            from .borders import cmd_fetch_borders
            cmd_fetch_borders(None)
        elif what == "geoip":
            from .fetch import cmd_fetch_geoip
            cmd_fetch_geoip(None)
        elif what == "infrastructure":
            from .infra import cmd_fetch_infrastructure
            cmd_fetch_infrastructure(None)


def _short(e):
    return str(e).strip().split("\n")[0][:140]


def cmd_setup(args):
    wanted = [w for w in (args.what or "").split(",") if w]
    state = read_state()
    todo = needed(wanted, state)
    if args.check:
        emit({"needed": todo, "running": sorted(running()), "size": {w: SIZE[w] for w in todo},
              "failed": {w: v for w, v in (state.get("failed") or {}).items() if missing(w)},
              "took": state.get("took") or {}})
        return
    if not state.get("first"):
        state["first"] = time.time()
    done, failed = [], {}
    state["running"] = list(todo); state["running_since"] = time.time(); state["running_pid"] = os.getpid()   # the whole queue spins, not just the one transferring
    write_state(state)
    for w in todo:
        state.setdefault("tried", {})[w] = time.time()
        state["running"] = [x for x in todo if x not in done and x not in failed]
        state["running_since"] = time.time()                 # the heartbeat: each item starts the hour afresh
        write_state(state)
        t0 = time.time()
        try:
            fetch(w)
            if missing(w):
                raise RuntimeError("the files did not arrive")
            done.append(w)
            (state.get("failed") or {}).pop(w, None)
        except SystemExit as e:                                 # the fetch commands exit with a message
            failed[w] = _short(e.code if e.code is not None else "")
        except Exception as e:                                  # no network, a server away, a full disk
            failed[w] = _short(e)
        # how long each one took, kept in the state and said in the journal: the first run on a Store install
        # took 41 minutes once, and the time has to be seen per item before it can be cut
        took = round(time.time() - t0)
        state.setdefault("took", {})[w] = took
        print("setup: %s %s in %d:%02d" % (w, "failed" if w in failed else "done", took // 60, took % 60), file=sys.stderr)
        state["running"] = [x for x in todo if x not in done and x not in failed]
        state.setdefault("failed", {}).update(failed)
        write_state(state)
    state["running"] = []
    write_state(state)
    emit({"needed": todo, "done": done, "failed": failed, "took": {w: state["took"][w] for w in todo if w in (state.get("took") or {})}})
