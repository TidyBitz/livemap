"""Two guards for the QML, which nothing here can run (no Plasma in CI): the mistakes that a text sweep makes and
that only show up as a dead widget on a desktop.

1. Settings keys: every key the QML reads (cfg.X, Plasmoid.configuration.X, configuration.X, cfg_X) is declared in
   the package's main.xml, and every declared key is read somewhere (the QML, or the helper by name).
2. Properties: no object sets one property twice ("Property value set multiple times" refuses the whole file), and no
   property's binding refers to itself through its object's id (a loop QML drops silently, so the value is never
   what the setting says).
"""
import re
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
PACKAGES = {
    "wallpaper": (ROOT / "livemap" / "contents", ROOT / "livemap" / "contents" / "helper"),
    "widget": (ROOT / "livemap-widget" / "contents", ROOT / "livemap" / "contents" / "helper"),
}
USE_RE = re.compile(r"(?:\bcfg|\bPlasmoid\.configuration|\bwallpaper\.configuration|\bconfiguration)\.([A-Z][A-Za-z0-9]*)|\bcfg_([A-Z][A-Za-z0-9]*)")


def declared(package):
    xml = (PACKAGES[package][0] / "config" / "main.xml").read_text(encoding="utf-8")
    return set(re.findall(r'<entry name="([A-Za-z0-9]+)"', xml))


def used(package):
    out = set()
    for f in (PACKAGES[package][0] / "ui").rglob("*.qml"):
        for a, b in USE_RE.findall(f.read_text(encoding="utf-8")):
            out.add(a or b)
    return out


def mentioned_in_helper(key):
    """The helper reads some keys by name (styles.py's buckets, widget.py, the layers file)."""
    for f in (ROOT / "livemap" / "contents" / "helper").rglob("*.py"):
        if re.search(r'"%s"' % key, f.read_text(encoding="utf-8")):
            return True
    return False


@pytest.mark.parametrize("package", ["wallpaper", "widget"])
def test_every_key_the_qml_reads_is_declared(package):
    missing = sorted(used(package) - declared(package))
    assert not missing, "read in QML, not in main.xml (a typo, or a key never added): %s" % missing


@pytest.mark.parametrize("package", ["wallpaper", "widget"])
def test_every_declared_key_is_read_somewhere(package):
    idle = sorted(k for k in declared(package) - used(package) if not mentioned_in_helper(k))
    assert not idle, "in main.xml, read nowhere (dead setting, or a rename that missed the readers): %s" % idle


# ---- properties ------------------------------------------------------------------------------------------------

def objects(text):
    """Every { ... } object body at its own depth: (start line, id or '', the lines that belong to it directly)."""
    out, stack, depth_lines = [], [], {}
    line_no = 1
    i = 0
    in_str = None
    while i < len(text):
        ch = text[i]
        if ch == "\n":
            line_no += 1
        if in_str:
            if ch == "\\":
                i += 2; continue
            if ch == in_str:
                in_str = None
        elif ch in "\"'":
            in_str = ch
        elif ch == "/" and not text.startswith("//", i) and not text.startswith("/*", i) and _regex_starts(text, i):
            i = _regex_end(text, i); continue                        # a regex literal: quotes and braces inside it are not syntax
        elif text.startswith("//", i):
            j = text.find("\n", i); i = j if j > 0 else len(text); continue
        elif text.startswith("/*", i):
            j = text.find("*/", i); line_no += text.count("\n", i, j); i = j + 2; continue
        elif ch == "{":
            stack.append((line_no, i)); depth_lines[len(stack)] = []
        elif ch == "}" and stack:
            start, pos = stack.pop()
            out.append((start, text[pos + 1:i], len(stack) + 1))
        i += 1
    return out


def _regex_starts(text, i):
    """A '/' opens a regex literal when what precedes it cannot end an expression."""
    j = i - 1
    while j >= 0 and text[j] in " \t":
        j -= 1
    if j < 0:
        return True
    if text[j] in "(,=:;!&|?{}[\n":
        return True
    return text[max(0, j - 5):j + 1].endswith("return")


def _regex_end(text, i):
    """The index just past the regex literal that opens at text[i]."""
    j, in_class = i + 1, False
    while j < len(text):
        ch = text[j]
        if ch == "\\":
            j += 2; continue
        if ch == "\n":
            return j                                                 # not a regex after all (a division); stop at the line's end
        if in_class:
            in_class = ch != "]"
        elif ch == "[":
            in_class = True
        elif ch == "/":
            j += 1
            while j < len(text) and text[j].isalpha():               # the flags
                j += 1
            return j
        j += 1
    return j


def direct_lines(body):
    """The statements at the body's own depth, nested braces blanked out."""
    depth, buf, cur = 0, [], []
    for ch in body:
        if ch == "{":
            depth += 1
        elif ch == "}":
            depth -= 1
        elif depth == 0:
            cur.append(ch)
        if depth == 0 and ch in "\n;":
            buf.append("".join(cur)); cur = []
    buf.append("".join(cur))
    return [s.strip() for s in buf if s.strip()]


PROP_RE = re.compile(r"^(?:readonly\s+|required\s+|default\s+)?(?:property\s+\S+\s+)?([A-Za-z_][\w.]*)\s*:(?!:)")
SKIP = {"id", "else"}


def qml_files():
    for pkg in PACKAGES.values():
        yield from (pkg[0] / "ui").rglob("*.qml")


@pytest.mark.parametrize("path", sorted(qml_files()), ids=lambda p: p.relative_to(ROOT).as_posix())
def test_no_property_is_set_twice_in_one_object(path):
    text = path.read_text(encoding="utf-8")
    bad = []
    for start, body, _depth in objects(text):
        seen = {}
        for st in direct_lines(body):
            if st.startswith(("function ", "signal ", "on", "component ", "import ")) or "=>" in st.split(":")[0]:
                continue
            m = PROP_RE.match(st)
            if not m or m.group(1) in SKIP or "?" in st.split(":")[0]:
                continue
            name = m.group(1)
            if name in seen and not name.startswith("Layout.") and not name.startswith("anchors."):
                bad.append("line %d: %s" % (start, name))
            seen[name] = True
    assert not bad, "a property set twice in one object (QML refuses the whole file): %s" % bad


@pytest.mark.parametrize("path", sorted(qml_files()), ids=lambda p: p.relative_to(ROOT).as_posix())
def test_no_property_binds_to_itself(path):
    text = path.read_text(encoding="utf-8")
    bad = []
    for start, body, _depth in objects(text):
        lines = direct_lines(body)
        obj_id = next((re.sub(r"^id:\s*", "", s).strip() for s in lines if s.startswith("id:")), "")
        if not obj_id:
            continue
        for st in lines:
            m = re.match(r"^(?:readonly\s+)?property\s+\S+\s+(\w+)\s*:(.*)$", st, re.S)
            if m and re.search(r"\b%s\.%s\b" % (re.escape(obj_id), m.group(1)), m.group(2)):
                bad.append("line %d: %s.%s" % (start, obj_id, m.group(1)))
    assert not bad, "a property whose binding reads itself (a loop QML drops silently): %s" % bad


# ---- the guards themselves, on the two mistakes of 26 December -------------------------------------------------

def test_the_guards_catch_what_they_are_for():
    twice = 'Item {\n    PC3.Label {\n        font.pointSize: root.pt\n        text: "x"\n        font.pointSize: root.smallPt\n    }\n}\n'
    objs = [(s, b) for s, b, _d in objects(twice)]
    inner = direct_lines(objs[0][1])
    names = [PROP_RE.match(st).group(1) for st in inner if PROP_RE.match(st)]
    assert names.count("font.pointSize") == 2
    loop = 'PlasmoidItem {\n    id: root\n    readonly property real pt: root.pt * textScale\n    readonly property real ok: Kirigami.Theme.defaultFont.pointSize\n}\n'
    body = objects(loop)[0][1]
    lines = direct_lines(body)
    hits = [st for st in lines if re.match(r"^(?:readonly\s+)?property\s+\S+\s+(\w+)\s*:(.*)$", st, re.S) and re.search(r"\broot\.pt\b", st.split(":", 1)[1])]
    assert len(hits) == 1 and "pt:" in hits[0].replace(" ", "")
    # regex literals with quotes and braces inside do not derail the brace count
    tricky = 'Item {\n    id: a\n    function f(u) { return u.replace(/\'/g, "").match(/[?&]v=([\\w-]{6,})/) }\n    Item { id: b; visible: true }\n}\n'
    assert len(objects(tricky)) == 3


def test_no_property_set_twice_on_one_line():
    """QML refuses to load a file that sets a property twice in one object ("Property value set multiple times"),
    and the widget showed its error page for it once after a mechanical sweep. One-line objects are checked here:
    a property name followed by a colon may appear once per line (strings are stripped first)."""
    import re
    from pathlib import Path
    prop = re.compile(r"(?<![\w.$])((?:Layout|anchors|font)\.\w+|[a-z]\w*):(?=\s)")
    bad = []
    for path in Path(".").glob("livemap*/contents/ui/*.qml"):
        for n, line in enumerate(path.read_text().splitlines(), 1):
            if "{" not in line or line.lstrip().startswith("//"):
                continue
            line = re.sub(r'"(?:[^"\\]|\\.)*"', '""', line.split("//")[0])
            for piece in re.split(r"}\s*(?:,|:)?\s*{", line):            # one object at a time (JS literals in a list)
                names = [m.group(1) for m in prop.finditer(piece) if m.group(1) not in ("case", "default")]
                dup = {x for x in names if names.count(x) > 1}
                if dup:
                    bad.append("%s:%d %s" % (path, n, ", ".join(sorted(dup))))
    assert not bad, bad


def test_no_property_set_twice_in_one_object():
    """The multi-line version of the check above: within one object (tracked by brace depth), a property or
    signal handler that starts a line may appear once. SkyTab had two onActiveChanged handlers once (one old,
    one added) and the widget would not load."""
    import re
    from pathlib import Path
    starter = re.compile(r"^\s*((?:Layout|anchors|font)\.\w+|[a-z]\w*)\s*:(?!:)")
    bad = []
    for path in Path(".").glob("livemap*/contents/ui/*.qml"):
        depth, objects, seen = 0, [0], {}                                  # objects: an id per open brace level
        counter = 0
        for n, raw in enumerate(path.read_text().splitlines(), 1):
            line = re.sub(r'"(?:[^"\\]|\\.)*"', '""', raw.split("//")[0])
            m = starter.match(line)
            if m and m.group(1) not in ("case", "default", "else"):
                key = (objects[-1], m.group(1))
                if key in seen:
                    bad.append("%s:%d %s (also line %d)" % (path, n, m.group(1), seen[key]))
                seen[key] = n
            for ch in line:
                if ch == "{":
                    counter += 1; objects.append(counter); depth += 1
                elif ch == "}":
                    if len(objects) > 1:
                        objects.pop()
                    depth -= 1
    assert not bad, bad


def test_qml_parses_with_qmldom():
    """Qt's own parser over every QML file (scripts/qmlcheck.py): parse errors and a property or handler set twice
    in one object - what plasmashell refuses at load. Skipped where qt6-declarative-dev-tools is not installed;
    CI always has it."""
    import importlib.util
    import pytest
    from pathlib import Path
    spec = importlib.util.spec_from_file_location("qmlcheck", Path("scripts/qmlcheck.py"))
    qmlcheck = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(qmlcheck)
    qmldom = qmlcheck.find_qmldom()
    if not qmldom:
        pytest.skip("qmldom (qt6-declarative-dev-tools) not installed")
    problems = []
    for f in sorted(Path(".").glob("livemap*/contents/ui/*.qml")):
        problems += ["%s: %s" % (f, p) for p in qmlcheck.check(qmldom, str(f))]
    assert not problems, problems
