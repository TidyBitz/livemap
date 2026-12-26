"""styles.py: ids are file stems in a folder the user can drop files into, so only slug stems become ids and a
non-slug id is refused at the path; a built-in applies with every colour and base key completed from main.xml so
switching styles resets what the previous one set; the tiles follow the base; save/read/delete/export/import."""
import base64
import json
import types

import pytest

from livemap_helper import styles


def _run(**kw):
    out = []
    styles.emit = lambda obj: out.append(obj)       # the command writes JSON; keep it
    args = types.SimpleNamespace(action="list", id=None, name=None, includes=3, values=None, path=None)
    for k, v in kw.items():
        setattr(args, k, v)
    styles.cmd_styles(args)
    return out[-1] if out else None


def _values(d):
    return base64.b64encode(json.dumps(d).encode()).decode()


def test_only_slug_stems_become_ids(data_dir):
    styles.STYLES.mkdir(parents=True, exist_ok=True)
    good = {"name": "Mine", "includes": 3, "values": {"MapStyle": 3, "OceanColor": "#000000"}}
    (styles.STYLES / "mine.json").write_text(json.dumps(good))
    (styles.STYLES / "a;touch pwned.json").write_text(json.dumps(good))
    (styles.STYLES / "With Space.json").write_text(json.dumps(good))
    ids = [r["id"] for r in styles.list_styles() if not r["builtin"]]
    assert "user:mine" in ids and len([i for i in ids if i.startswith("user:")]) == 1


def test_a_non_slug_id_is_refused_everywhere(data_dir):
    for bad in ("user:a;touch pwned", "user:../../etc/passwd", "user:With Space", "user:"):
        with pytest.raises(ValueError):
            styles._style_path(bad)
        assert styles.read_style(bad) is None
        assert "error" in _run(action="delete", id=bad)
        assert "error" in _run(action="save", id=bad, name="x", values=_values({"MapStyle": 3}))
    assert styles._style_path("user:fine-1").name == "fine-1.json"


def test_builtins_complete_the_base_and_colour_keys():
    defaults = styles.config_defaults()
    matrix = styles.read_style("builtin:matrix")["values"]
    atlas = styles.read_style("builtin:atlas")["values"]
    for key in styles.BASE_KEYS - styles.NIGHT_KEYS:
        assert key in matrix and key in atlas, key
    # the night side stays the user's: Relief (which says only MapStyle) must not switch day and night back on
    relief = styles.read_style("builtin:relief")["values"]
    for key in styles.NIGHT_KEYS:
        assert key not in relief, key
    assert "NightDarkness" in styles.read_style("builtin:atlas")["values"]    # unless a style sets it itself
    # a colour Atlas sets and Matrix does not comes back to the default when Matrix is applied after Atlas
    assert atlas["PlateColor"] != defaults["PlateColor"]
    assert matrix["PlateColor"] == defaults["PlateColor"]
    # Matrix's own readability keys, and the halo that resets with the base
    assert matrix["NameHalo"] == 10 and atlas["NameHalo"] == defaults["NameHalo"]
    assert atlas["CloudTone"] == 1 and matrix["CloudTone"] == defaults["CloudTone"]
    # sizes and label styles are never part of a built-in
    assert "NameSize" not in matrix and "NameOpacity" not in atlas


def test_every_builtin_loads_and_has_a_tile():
    rows = [r for r in styles.list_styles() if r["builtin"]]
    assert len(rows) == 15
    for r in rows:
        assert styles.read_style(r["id"]) is not None, r["id"]
        t = r["tile"]
        assert set(t) >= {"ocean", "land", "imagery", "tint", "tintOpacity", "picture", "border", "text", "quake"}
    picture = {r["id"]: r["tile"]["imagery"] for r in rows}
    assert picture["builtin:seasonal"] and picture["builtin:classic"] and not picture["builtin:matrix"]


def test_save_read_export_import_delete(data_dir, tmp_path):
    saved = _run(action="save", name="My Look", includes=3, values=_values({"MapStyle": 3, "OceanColor": "#010203", "NameSize": 12}))
    assert saved["id"] == "user:my-look"
    s = styles.read_style("user:my-look")
    assert s["values"]["OceanColor"] == "#010203" and s["includes"] == 3
    out = tmp_path / "x.json"
    assert "error" not in (_run(action="export", id="user:my-look", path=str(out)) or {})
    assert json.loads(out.read_text())["values"]["OceanColor"] == "#010203"
    assert _run(action="delete", id="user:my-look").get("deleted") == "user:my-look"
    assert styles.read_style("user:my-look") is None
    imported = _run(action="import", path=str(out))
    assert imported["id"] == "user:my-look" and styles.read_style("user:my-look")["values"]["OceanColor"] == "#010203"
    assert "error" in _run(action="delete", id="builtin:matrix")
