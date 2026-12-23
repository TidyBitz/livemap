"""What qmllint would catch, without qmllint: a QML object with the same handler or property twice fails to load
("Property value set multiple times") and takes the whole widget or wallpaper down with it."""
import pathlib
import re

ROOT = pathlib.Path(__file__).resolve().parents[1]
QML = sorted(list((ROOT / "livemap").rglob("*.qml")) + list((ROOT / "livemap-widget").rglob("*.qml")))


def _duplicates(path):
    found = []
    shown = path.relative_to(ROOT) if ROOT in path.parents else path
    stack = [{}]
    for i, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
        code = re.sub(r'"(?:\\.|[^"\\])*"', '""', line.split("//")[0])
        m = re.match(r"\s*((?:on[A-Z]\w*)|(?:[a-z]\w*))\s*:(?!:)", code)
        decl = re.match(r"\s*(?:readonly\s+|required\s+|default\s+)?property\s+\w+\s+(\w+)", code)
        if decl:                                   # a property declared twice in one object: "Duplicate property name", the file fails
            key = "property " + decl.group(1)
            if key in stack[-1]:
                found.append("%s:%d %s (first at %d)" % (shown, i, key, stack[-1][key]))
            stack[-1][key] = i
        elif m and not code.strip().startswith(("property", "readonly", "signal", "function", "default", "required")):
            key = m.group(1)
            if key in ("id",) or key in stack[-1]:
                if key in stack[-1]:
                    found.append("%s:%d %s (first at %d)" % (shown, i, key, stack[-1][key]))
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


def _objects(path, type_name):
    """Every `<type_name> {` block in a file as (line, text), brace-matched."""
    text = path.read_text(encoding="utf-8")
    out = []
    for m in re.finditer(r"\b%s\s*\{" % re.escape(type_name), text):
        depth, j = 0, m.end() - 1
        while j < len(text):
            if text[j] == "{":
                depth += 1
            elif text[j] == "}":
                depth -= 1
                if depth == 0:
                    break
            j += 1
        out.append((text.count("\n", 0, m.start()) + 1, text[m.start():j + 1]))
    return out


def test_icon_only_buttons_have_a_name_for_screen_readers():
    """A ToolButton with an icon and no text is announced by its Accessible.name; a tooltip alone is not read out."""
    missing = []
    for f in QML:
        for line, block in _objects(f, "ToolButton"):
            head = block.split("\n")[0] + "\n" + "\n".join(block.split("\n")[1:12])
            if re.search(r"\btext:", block) and "IconOnly" not in block:
                continue
            if "Accessible.name" in block or "InfoButton" in head:
                continue
            missing.append("%s:%d" % (f.relative_to(ROOT), line))
    assert not missing, "icon-only ToolButtons without Accessible.name:\n" + "\n".join(missing)


def test_duplicate_property_declaration_is_caught(tmp_path):
    bad = tmp_path / "Dup.qml"
    bad.write_text("import QtQuick\nItem {\n    Rectangle {\n        property int foo: 1\n        property int foo: 2\n    }\n}\n")
    assert any("property foo" in d for d in _duplicates(bad))
