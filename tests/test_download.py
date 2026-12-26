"""download() keeps nothing it cannot vouch for: a body cut short, an empty answer, or a page of HTML saved under
a picture's name used to land as a "present" file that the queue never fetched again (it only looked for the
file's existence). A fake server stands in for urlopen."""
import io
import urllib.request

import pytest

from livemap_helper import common, setup


class _Answer(io.BytesIO):
    def __init__(self, body, length=None):
        super().__init__(body)
        self.headers = {"Content-Length": str(len(body) if length is None else length)}

    def __enter__(self):
        return self

    def __exit__(self, *a):
        self.close()


def _serve(monkeypatch, body, length=None):
    monkeypatch.setattr(urllib.request, "urlopen", lambda req, timeout=0: _Answer(body, length))


JPEG = b"\xff\xd8\xff\xe0" + b"\0" * 2000


def test_a_good_download_lands(monkeypatch, data_dir):
    _serve(monkeypatch, JPEG)
    dest = data_dir / "base" / "01.jpg"
    common.download("https://example.org/a.jpg", dest)
    assert dest.read_bytes() == JPEG and not list(dest.parent.glob("*.part"))


def test_a_short_download_lands_nowhere(monkeypatch, data_dir):
    _serve(monkeypatch, JPEG[:1000], length=len(JPEG))
    dest = data_dir / "base" / "01.jpg"
    with pytest.raises(ValueError, match="cut short"):
        common.download("https://example.org/a.jpg", dest)
    assert not dest.exists() and not list(dest.parent.glob("*.part"))
    assert setup.missing("maps")


def test_html_under_a_pictures_name_is_refused(monkeypatch, data_dir):
    _serve(monkeypatch, b"<html><body>Sign in to the hotel wifi</body></html>")
    for name in ("base/01.jpg", "borders/x.geojson", "lights.png", "geo.mmdb.gz"):
        dest = data_dir / name
        with pytest.raises(ValueError, match="not a"):
            common.download("https://example.org/" + name, dest)
        assert not dest.exists()


def test_an_empty_answer_is_refused(monkeypatch, data_dir):
    _serve(monkeypatch, b"")
    with pytest.raises(ValueError, match="empty"):
        common.download("https://example.org/a.json", data_dir / "a.json")


def test_http_is_refused_before_any_request(monkeypatch, data_dir):
    def boom(*a, **k):
        raise AssertionError("must not be called")
    monkeypatch.setattr(urllib.request, "urlopen", boom)
    with pytest.raises(ValueError, match="https"):
        common.download("http://example.org/a.json", data_dir / "a.json")


def test_a_short_geoip_file_counts_as_missing(data_dir):
    pytest.importorskip("maxminddb")
    common.GEOIP.write_bytes(b"\0" * 100)
    assert setup.missing("geoip")


def test_safe_xml_reads_the_whole_text():
    comment = "<!-- " + "x" * 5000 + " -->"
    bad = comment + '<!DOCTYPE a [<!ENTITY e "eeee">]><a>&e;</a>'
    with pytest.raises(ValueError):
        common.safe_xml(bad)
    with pytest.raises(ValueError):
        common.safe_xml(bad.encode())
    assert common.safe_xml(comment + "<a/>") == comment + "<a/>"


def test_write_json_leaves_the_old_file_when_the_dump_fails(data_dir):
    f = data_dir / "x.json"
    common.write_json(f, {"a": 1})
    assert f.read_text() == '{"a": 1}' and not list(data_dir.glob("x.json.*.tmp"))
    with pytest.raises(TypeError):
        common.write_json(f, {"a": object()})                 # not serialisable: nothing replaced, no temp file left
    assert f.read_text() == '{"a": 1}' and not list(data_dir.glob("x.json.*.tmp"))


def test_no_bare_json_write_is_left_in_the_helper():
    """Every JSON file goes through write_json (whole-file rename), except a style export to a path the user chose."""
    import pathlib
    import re
    helper = pathlib.Path(common.__file__).parent
    bare = []
    for f in helper.glob("*.py"):
        for i, line in enumerate(f.read_text(encoding="utf-8").splitlines(), 1):
            if re.search(r"\.write_text\(json\.dumps", line) and "tmp.write_text" not in line and "args.path" not in line:
                bare.append("%s:%d" % (f.name, i))
    assert not bare, bare


def test_every_write_json_call_has_a_path_and_an_object():
    """The 0.58 rewrite of the JSON writes once left `(write_json(dest / "frame.json"), meta)` - a tuple, not a call
    with two arguments - and fetch-frame died with a TypeError on the desktop. The AST says so before that."""
    import ast
    import pathlib
    helper = pathlib.Path(common.__file__).parent
    bad = []
    for f in helper.glob("*.py"):
        tree = ast.parse(f.read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            if isinstance(node, ast.Call) and getattr(node.func, "id", "") == "write_json" and len(node.args) < 2:
                bad.append("%s:%d" % (f.name, node.lineno))
    assert not bad, bad


def test_the_mirror_answers_for_the_fixed_files_only():
    from livemap_helper.common import mirror_for, NE, NASA, PLATES_URL, MIRROR_RAW, MIRROR_RELEASE
    assert mirror_for(NE + "ne_50m_lakes.geojson") == MIRROR_RAW + "borders/ne_50m_lakes.geojson"
    assert mirror_for(PLATES_URL) == MIRROR_RAW + "plates/PB2002_boundaries.geojson"
    assert mirror_for(NASA + "/bmng/bmng-topography-bathymetry/may/world.topo.bathy.200405.3x5400x2700.jpg") == MIRROR_RELEASE + "world.topo.bathy.200405.3x5400x2700.jpg"
    assert mirror_for(NASA + "/imagerecords/144000/144898/BlackMarble_2016_3km.jpg") == MIRROR_RELEASE + "BlackMarble_2016_3km.jpg"
    assert mirror_for("https://earthquake.usgs.gov/feed.geojson") is None        # live feeds are never mirrored


def test_download_falls_back_to_the_mirror(monkeypatch, tmp_path):
    from livemap_helper import common
    calls = []
    def fake(url, dest):
        calls.append(url)
        if "nasa.gov" in url:
            raise OSError("connection refused")
        dest.write_bytes(b"\xff\xd8\xff" + b"x" * 10)
    monkeypatch.setattr(common, "_download", fake)
    dest = tmp_path / "01.jpg"
    common.download(common.NASA + "/bmng/bmng-topography-bathymetry/january/world.topo.bathy.200401.3x5400x2700.jpg", dest)
    assert len(calls) == 2 and calls[1].startswith(common.MIRROR_RELEASE) and dest.exists()
    # a file with no mirror: the source's error comes through
    calls.clear()
    def refuse(url, dest):
        raise OSError("down")
    monkeypatch.setattr(common, "_download", refuse)
    import pytest
    with pytest.raises(OSError):
        common.download("https://example.org/other.json", tmp_path / "o.json")
