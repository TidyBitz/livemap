"""What qmllint would catch, without qmllint: a QML object with the same handler or property twice fails to load
("Property value set multiple times") and takes the whole widget or wallpaper down with it."""
import pathlib
import re

ROOT = pathlib.Path(__file__).resolve().parents[1]
QML = sorted(list((ROOT / "livemap").rglob("*.qml")) + list((ROOT / "livemap-widget").rglob("*.qml")))


def _duplicates(path):
    found = []
    stack = [{}]
    for i, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
        code = re.sub(r'"(?:\\.|[^"\\])*"', '""', line.split("//")[0])
        m = re.match(r"\s*((?:on[A-Z]\w*)|(?:[a-z]\w*))\s*:(?!:)", code)
        if m and not code.strip().startswith(("property", "readonly", "signal", "function", "default", "required")):
            key = m.group(1)
            if key in ("id",) or key in stack[-1]:
                if key in stack[-1]:
                    found.append("%s:%d %s (first at %d)" % (path.relative_to(ROOT), i, key, stack[-1][key]))
            stack[-1][key] = i
        for ch in code:
            if ch == "{":
                stack.append({})
            elif ch == "}" and len(stack) > 1:
                stack.pop()
    return found


def test_no_qml_object_sets_a_property_or_handler_twice():
    assert QML, "no QML files found"
    problems = [d for f in QML for d in _duplicates(f)]
    assert not problems, "\n".join(problems)
