"""The companion widget, from the wallpaper's settings: is it installed, is it on a desktop, put it there.

Plasma's shell scripting (the same interface `plasma-apply-*` and the desktop scripting console use) runs through
D-Bus: org.kde.plasmashell /PlasmaShell evaluateScript. `widget` reports; `widget --add` places one on the current
screen's desktop (every desktop containment on screen 0, which is where the settings dialog opens from).
"""
import json
import os
import shutil
import subprocess
from pathlib import Path

from .common import emit

WIDGET_ID = "io.github.tidybitz.livemap.events"
STORE_URL = "https://store.kde.org/search?search=Live%20World%20Map"

LIST_SCRIPT = """
var out = [];
var ds = desktops();
for (var i = 0; i < ds.length; i++) {
    var d = ds[i], ids = d.widgetIds;
    for (var j = 0; j < ids.length; j++) { var w = d.widgetById(ids[j]); if (w && w.type === "%s") out.push(d.screen); }
}
print(JSON.stringify(out));
""" % WIDGET_ID

ADD_SCRIPT = """
var done = false;
var ds = desktops();
for (var i = 0; i < ds.length && !done; i++) {
    var d = ds[i];
    if (d.screen !== 0) continue;
    var w = d.addWidget("%s");
    if (w) done = true;
}
if (!done && ds.length > 0) { ds[0].addWidget("%s"); done = true; }
print(done ? "added" : "no desktop");
""" % (WIDGET_ID, WIDGET_ID)


# `widget --set ShowPlates=false --set CloudOpacity=30`: the widget writing the wallpaper's own settings, so a chip in the
# widget and the switch on the settings page are one and the same. Written through Plasma's desktop scripting on
# every desktop that runs this wallpaper; the running wallpaper picks the change up at once.
SET_SCRIPT = """
var n = 0;
var ds = desktops();
for (var i = 0; i < ds.length; i++) {
    var d = ds[i];
    if (d.wallpaperPlugin !== "%s") continue;
    d.currentConfigGroup = ["Wallpaper", "%s", "General"];
    %s
    n++;
}
print(n);
"""
WALLPAPER_ID = "io.github.tidybitz.livemap.wallpaper"
SETTABLE = {"ShowDayNight", "ShowClouds", "ShowBorders", "ShowRivers", "ShowTimeZones", "ShowPlates", "ShowInfra",
            "ShowQuakes", "ShowVolcanoes", "ShowStorms", "ShowFires", "ShowFloods", "ShowTsunami", "ShowAirAlerts", "ShowMaritime",
            "ShowSats", "ShowLaunches", "ShowNetwork", "CloudOpacity"}


def set_settings(pairs):
    """{"ShowPlates": False, "CloudOpacity": 30} -> how many desktops took it (None: plasmashell could not be asked).
    Only the keys in SETTABLE, and only booleans and whole numbers, so a widget cannot write arbitrary config."""
    lines = []
    for key, value in pairs.items():
        if key not in SETTABLE:
            continue
        if key == "CloudOpacity":
            value = max(0, min(100, int(value)))
        else:
            value = str(value).strip().lower() in ("1", "true", "on", "yes")
        lines.append('d.writeConfig("%s", %s);' % (key, json.dumps(value)))
    if not lines:
        return 0
    out = evaluate(SET_SCRIPT % (WALLPAPER_ID, WALLPAPER_ID, "\n    ".join(lines)))
    try:
        return int(out) if out is not None else None
    except ValueError:
        return None


CONFIGURE_SCRIPT = """
var ds = desktops();
var d = null;
for (var i = 0; i < ds.length; i++) if (ds[i].screen === 0) { d = ds[i]; break; }
if (!d && ds.length > 0) d = ds[0];
if (d) { d.showConfigurationInterface(); print("opened"); } else print("no desktop");
"""


def installed():
    home = Path(os.environ.get("XDG_DATA_HOME") or Path.home() / ".local/share")
    for base in (home / "plasma/plasmoids", Path("/usr/share/plasma/plasmoids"), Path("/usr/local/share/plasma/plasmoids")):
        if (base / WIDGET_ID / "metadata.json").exists():
            return True
    return False


def evaluate(script):
    """Run a shell script in plasmashell and return what it printed; None when the shell is not reachable."""
    if shutil.which("gdbus"):
        cmd = ["gdbus", "call", "--session", "--dest", "org.kde.plasmashell", "--object-path", "/PlasmaShell",
               "--method", "org.kde.PlasmaShell.evaluateScript", script]
    else:
        qdbus = shutil.which("qdbus6") or shutil.which("qdbus")
        if not qdbus:
            return None
        cmd = [qdbus, "org.kde.plasmashell", "/PlasmaShell", "org.kde.PlasmaShell.evaluateScript", script]
    try:
        r = subprocess.run(cmd, capture_output=True, text=True, timeout=15)
    except (OSError, subprocess.SubprocessError):
        return None
    if r.returncode != 0:
        return None
    out = r.stdout.strip()
    if cmd[0] == "gdbus":                      # gdbus prints ('...',)
        if out.startswith("('") and out.endswith("',)"):
            out = out[2:-3].encode("utf-8").decode("unicode_escape")
        elif out.startswith("(") and out.endswith(",)"):
            out = out[1:-2].strip("'\"")
    return out


def placed_on():
    out = evaluate(LIST_SCRIPT)
    if out is None:
        return None
    try:
        return json.loads(out.strip())
    except ValueError:
        return None


def cmd_widget(args):
    """`widget` -> {installed, placed (screens it is on, or null when plasmashell could not be asked), store};
    `widget --add` places it on the desktop and reports again."""
    result = {"installed": installed(), "store": STORE_URL, "id": WIDGET_ID}
    sets = dict(p.split("=", 1) for p in (getattr(args, "set", None) or []) if "=" in p)
    if sets:
        n = set_settings(sets)
        result["set"] = {k: v for k, v in sets.items() if k in SETTABLE}
        if n is None:
            result["error"] = "plasmashell could not be asked (D-Bus): change it in the wallpaper's settings instead"
        elif n == 0:
            result["error"] = "No desktop runs the Live World Map wallpaper right now"
    if getattr(args, "configure", False):                # open the desktop's settings dialog (the wallpaper page is in it)
        out = evaluate(CONFIGURE_SCRIPT)
        result["configure"] = out if out is not None else "plasmashell could not be asked (D-Bus): right-click the desktop > Configure Desktop and Wallpaper"
    if getattr(args, "add", False):
        if not result["installed"]:
            result["error"] = "The widget is not installed: install it first (livemap.sh install, or the KDE Store)"
        else:
            out = evaluate(ADD_SCRIPT)
            if out is None:
                result["error"] = "plasmashell could not be asked (D-Bus): add the widget from the desktop's Add Widgets panel"
            elif "added" not in out:
                result["error"] = "No desktop to put it on: " + out
            else:
                result["added"] = True
    result["placed"] = placed_on()
    try:                                                 # days since the first start (setup.json), for the desktop's tip
        import time
        from .setup import read_state
        first = float(read_state().get("first") or 0)
        result["days"] = round((time.time() - first) / 86400, 2) if first else None
    except Exception:
        result["days"] = None
    emit(result)
