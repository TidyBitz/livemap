"""The infrastructure sweep stops starting new bands once its time budget is spent, says which bands it skipped,
marks the file partial, and setup asks for another pass while it is. The layer is off by default, as the
Guide has always said, because this download is the slow one."""
import json
import re
import time

from livemap_helper import infra, setup



def test_budget_skips_the_bands_it_cannot_reach(monkeypatch):
    calls = []

    def slow(query, bbox=None, log=print):
        calls.append(bbox)
        return [[bbox[1] + 1.0, 10.0, "x"]]
    monkeypatch.setattr(infra, "fetch_overpass", slow)
    # a deadline already in the past: nothing is tried, every band is reported
    got, failed = infra.fetch_overpass_world("q;", log=lambda m: None, deadline=time.time() - 1)
    assert got == [] and len(failed) == len(infra.WORLD_BANDS) and all("time budget" in f for f in failed)
    assert calls == []
    # no deadline: every band is tried
    got, failed = infra.fetch_overpass_world("q;", log=lambda m: None)
    assert failed == [] and len(calls) == len(infra.WORLD_BANDS)


def test_a_partial_file_asks_for_another_pass(data_dir):
    infra.INFRA.parent.mkdir(parents=True, exist_ok=True)
    infra.INFRA.write_text(json.dumps({"platforms": [[1, 2, "a"]], "refineries": [], "at": time.time(), "problems": ["x"], "partial": True}))
    assert setup.missing("infrastructure")
    infra.INFRA.write_text(json.dumps({"platforms": [[1, 2, "a"]], "refineries": [], "at": time.time(), "problems": [], "partial": False}))
    assert not setup.missing("infrastructure")


def test_infrastructure_is_off_by_default_as_the_guide_says():
    import pathlib
    root = pathlib.Path(__file__).resolve().parent.parent
    xml = (root / "livemap" / "contents" / "config" / "main.xml").read_text()
    m = re.search(r'<entry name="ShowInfra" type="Bool"><default>(\w+)</default>', xml)
    assert m and m.group(1) == "false"
    guide = (root / "docs" / "GUIDE.md").read_text()
    assert "Oil and gas infrastructure" in guide and "off by default" in guide
