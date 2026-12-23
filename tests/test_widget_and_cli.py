"""widget.py's desktop-script writer is the one place the widget writes into the wallpaper's config: only the keys
in SETTABLE, only booleans and bounded ints, through an argument list (no shell). cli.py's parser must accept
every command the QML sends."""
from livemap_helper import cli, widget


def test_set_settings_writes_only_the_allowed_keys(monkeypatch):
    scripts = []
    monkeypatch.setattr(widget, "evaluate", lambda script: scripts.append(script) or "2")
    n = widget.set_settings({"ShowPlates": "false", "CloudOpacity": 250, "Nope": True, "ShowQuakes": 1,
                             "HelperPath": "/tmp/evil", "ShowFires": 'x"); evil(); d.writeConfig("y', })
    assert n == 2 and len(scripts) == 1
    s = scripts[0]
    assert 'd.writeConfig("ShowPlates", false);' in s and 'd.writeConfig("CloudOpacity", 100);' in s and 'd.writeConfig("ShowQuakes", true);' in s
    assert 'd.writeConfig("ShowFires", false);' in s                  # a string that is not a yes is false, never pasted
    assert "Nope" not in s and "HelperPath" not in s and "evil" not in s
    assert widget.set_settings({"Nope": 1}) == 0 and len(scripts) == 1


def test_evaluate_uses_an_argument_list(monkeypatch):
    import subprocess
    calls = []

    class R:
        returncode, stdout, stderr = 0, "1\n", ""
    monkeypatch.setattr(subprocess, "run", lambda argv, **k: calls.append((argv, k)) or R())
    monkeypatch.setattr(widget.shutil, "which", lambda name: "/usr/bin/" + name if name == "qdbus6" else None)
    widget.evaluate('print("hi")')
    assert calls and isinstance(calls[0][0], list) and not calls[0][1].get("shell")


def test_the_parser_accepts_every_command_the_qml_sends():
    """The command lines the wallpaper and widget build, as the QML writes them (minus the helper path)."""
    import pathlib
    import re
    root = pathlib.Path(__file__).resolve().parent.parent
    ap = cli.build_parser()
    seen = set()
    for f in list((root / "livemap" / "contents" / "ui").glob("*.qml")) + list((root / "livemap-widget" / "contents" / "ui").glob("*.qml")):
        for m in re.finditer(r"""livemap-helper\.py'?\s+([a-z-]+)""", f.read_text(encoding="utf-8")):
            seen.add(m.group(1))
        for m in re.finditer(r'''helperShell \+ "([a-z-]+)''', f.read_text(encoding="utf-8")):
            seen.add(m.group(1))
    known = set(ap._subparsers._group_actions[0].choices)
    assert seen and seen <= known, "QML sends commands the helper does not know: %s" % sorted(seen - known)
