#!/usr/bin/env python3
"""Parse every QML file with Qt's own parser (qmldom, from qt6-declarative-dev-tools) and fail on what plasmashell
would refuse at load: a parse error, or a property or signal handler bound twice in one object ("Property value
set multiple times" - the widget's error page, twice in one evening). The runner has no Plasma, so the KDE types
cannot be resolved and nothing else is judged; this is the "compile" for a language that is not compiled.

    python3 scripts/qmlcheck.py            # all QML files of both packages; exit 1 on a problem
    python3 scripts/qmlcheck.py a.qml ...  # just these
"""
import glob
import json
import os
import shutil
import subprocess
import sys

CANDIDATES = ("qmldom", "/usr/lib/qt6/bin/qmldom", "/usr/lib/x86_64-linux-gnu/qt6/bin/qmldom", "/usr/lib64/qt6/bin/qmldom", "qmldom6")


def find_qmldom():
    for c in CANDIDATES:
        p = shutil.which(c) if "/" not in c else (c if os.access(c, os.X_OK) else None)
        if p:
            return p
    return None


def _walk(node, found):
    if isinstance(node, dict):
        if node.get("~type~") == "QmlObject":
            for name, lst in (node.get("bindings") or {}).items():
                lst = [b for b in lst if b.get("bindingType", 0) == 0] if isinstance(lst, list) else []   # not "Behavior on x", which is a second entry by design
                if len(lst) > 1:
                    lines = sorted(((b.get("value") or {}).get("localOffset") or {}).get("startLine", 0) for b in lst)
                    found.append("%s { id: %s }: %s is set %d times (lines %s)" % (node.get("name"), node.get("idStr") or "-", name, len(lst), ", ".join(str(n) for n in lines)))
        if node.get("~type~") == "QmlFile":
            for err in (node.get("errors") or {}).values():
                loc = (err.get("location") or {}) if isinstance(err, dict) else {}
                line = loc.get("startLine") or (err.get("localOffset") or {}).get("startLine") if isinstance(err, dict) else None
                found.append("parse error%s: %s" % (" at line %s" % line if line else "", (err.get("message") if isinstance(err, dict) else str(err))[:200]))
            if not node.get("errors") and node.get("isValid") is False:
                found.append("qmldom says the file is not valid")
        for v in node.values():
            _walk(v, found)
    elif isinstance(node, list):
        for v in node:
            _walk(v, found)


def check(qmldom, path):
    """The problems in one file, as strings; [] when it is clean."""
    try:
        out = subprocess.run([qmldom, "-d", path], capture_output=True, text=True, timeout=120)
    except (OSError, subprocess.TimeoutExpired) as e:
        return ["qmldom failed: %s" % e]
    if not out.stdout.strip():
        return ["qmldom gave no model (%s)" % (out.stderr.strip().splitlines() or ["no output"])[-1][:200]]
    try:
        doc = json.loads(out.stdout)
    except ValueError as e:
        return ["qmldom's model is not JSON: %s" % e]
    found = []
    _walk(doc, found)
    return found


def main(argv):
    qmldom = find_qmldom()
    if not qmldom:
        print("qmldom not found (qt6-declarative-dev-tools): nothing checked")
        return 2
    files = argv or sorted(glob.glob("livemap/contents/ui/*.qml") + glob.glob("livemap-widget/contents/ui/*.qml"))
    bad = 0
    for f in files:
        problems = check(qmldom, f)
        for p in problems:
            print("%s: %s" % (f, p))
        bad += len(problems)
    print("%d file%s parsed with %s, %d problem%s" % (len(files), "" if len(files) == 1 else "s", qmldom, bad, "" if bad == 1 else "s"))
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
