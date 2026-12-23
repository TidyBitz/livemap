"""Launch and reentry hazard zones from the Coast Guard's notices: the two notice formats (a launch with lettered
boxes and a hazard-period paragraph; a capsule reentry with named boxes and windows on the same line), a
cancellation, the HTML-to-text step, and a whole run against a stubbed site."""
import json
import pathlib
import time

from livemap_helper import spaceops as S

FIX = pathlib.Path(__file__).parent / "fixtures"
LAUNCH = (FIX / "uscg_bnm_9168-26.txt").read_text()
REENTRY = (FIX / "uscg_bnm_reentry.txt").read_text()


def test_launch_notice_boxes_and_windows():
    z = S.parse_notice(LAUNCH, "70729284", S._issued(LAUNCH), 11)
    assert z["mission"] == "SPACEX R-9" and z["kind"] == "launch" and z["msg"] == "9168-26" and z["office"] == "CGD-SW"
    assert [a["label"] for a in z["areas"]] == ["A", "B", "C"]
    a, b, c = z["areas"]
    assert len(a["ring"]) == 10 and a["ring"][0] == [32.0833, -119.1333] and a["ring"][-1] == [32.0833, -119.15]
    assert len(b["ring"]) == 6 and len(c["ring"]) == 11
    # seven windows each, under their own letter: B's first window ends a minute after A's
    assert len(a["windows"]) == 7 and len(b["windows"]) == 7 and len(c["windows"]) == 7
    assert a["windows"][0] == [1798422480, 1798438260] and b["windows"][0][1] == 1798438320 and c["windows"][0][1] == 1798439460
    assert a["windows"][4][0] == 1798764720                     # 01/0052 JAN 27: the year rolls over
    assert z["first"] == 1798422480 and z["last"] == 1798952880
    assert z["url"].endswith("guid=70729284") and z["issued"] == 1797886505     # 21 Dec 2026 15:55:05 -0500


def test_reentry_notice_named_areas_and_inline_windows():
    z = S.parse_notice(REENTRY, "7", S._issued(REENTRY), 11)
    assert z["kind"] == "reentry" and z["mission"] == "SPACEX CRS-35"
    names = [a["name"] for a in z["areas"]]
    assert names == ["Trunk / Stage Separation Hazard Area", "Re-Entry Hazard Area"]
    assert len(z["areas"][0]["ring"]) == 5 and len(z["areas"][1]["ring"]) == 4
    assert z["areas"][0]["windows"] == [[1794957300, 1794960000], [1795042200, 1795044900]]
    assert z["areas"][1]["windows"][0] == [1794958200, 1794960900]


def test_cancellation_names_the_withdrawn_message():
    assert S.parse_cancellation("CANCELLATION / Pacific ocean / SPACE OPERATIONS / CGD-SW BNM 9163-26\n1. CANCEL CGD-SW BNM 9164-26. LAUNCH COMPLETE.") == "9164-26"
    assert S.parse_cancellation("nothing here") == ""
    assert S.parse_notice("1. ROUTINE BUOY MAINTENANCE AT 32-00-00N/118-00-00W.", "1", time.time(), 11) is None


def test_notice_text_out_of_the_page():
    html = "<html><head><script>x()</script></head><body><div>menu</div><p><b>Message Originator:</b> Southwest District</p>" \
           "<p>SAFETY / Pacific Ocean / SPACE OPERATIONS / CGD-SW BNM 1-26 / Mon, 21 Dec 2026 15:55:05 -0500</p>" \
           "<p>1. HAZARD AREAS FOR TEST LAUNCH OPERATIONS:<br>A. FROM 032-05-00N/119-08-00W<br>TO 033-00-00N/119-00-00W<br>TO 032-00-00N/118-00-00W TO BEGINNING" \
           "<br>2. HAZARD PERIODS:<br>A.<br>28/0148 DEC 26 TO 28/0611 DEC 26.<br>BT</p><footer>f</footer></body></html>"
    text = S._notice_text(html)
    assert text.startswith("Message Originator") and text.endswith("BT") and "menu" not in text and "x()" not in text
    z = S.parse_notice(text, "9", S._issued(text), 11)
    assert z and z["mission"] == "TEST" and len(z["areas"][0]["ring"]) == 3 and z["areas"][0]["windows"] == [[1798422480, 1798438260]]


def _page(rows):
    cells = []
    for guid, msgid, crit in rows:
        cells.append('<tr><td>1</td><td>Southwest District</td><td>%s</td><td>Pacific Ocean</td><td>SPACE OPERATIONS</td>'
                     '<td><a href="/broadcast-notice-to-mariners-message?guid=%s">%s</a></td></tr>' % (crit, guid, msgid))
    return "<html><table>" + "".join(cells) + "</table></html>"


def test_a_whole_run_against_a_stubbed_site(monkeypatch, data_dir):
    pages = {}
    launch_html = "<html><body><p>Message Originator: Southwest District</p><pre>" + LAUNCH.replace("Message Originator: Southwest District\n", "") + "</pre></body></html>"
    cancel_html = "<html><body><p>Message Originator: Southwest District</p><pre>CANCELLATION / Pacific ocean / SPACE OPERATIONS / CGD-SW BNM 9170-26 / Mon, 22 Dec 2026 10:00:00 -0500\n1. CANCEL CGD-SW BNM 9144-26.\nBT</pre></body></html>"
    reentry_html = "<html><body><p>Message Originator: Southwest District</p><pre>" + REENTRY.replace("Message Originator: Southwest District\n", "") + "</pre></body></html>"

    def http(url, timeout=6, **k):
        if "search-results" in url:
            if "district=11" in url and "page=0" in url:
                body = _page([("1", "CGD-SW BNM 9168-26", "SAFETY"), ("2", "CGD-SW BNM 9170-26", "CANCELLATION"), ("3", "CGD-SW BNM 9144-26", "SAFETY")])
            else:
                body = "<html><table></table></html>"
        elif "guid=1" in url:
            body = launch_html
        elif "guid=2" in url:
            body = cancel_html
        elif "guid=3" in url:
            body = reentry_html
        else:
            raise AssertionError(url)
        pages[url] = pages.get(url, 0) + 1
        return 200, {}, body.encode(), 0.1
    monkeypatch.setattr(S, "_http", http)
    monkeypatch.setattr(S.time, "time", lambda: 1798400000.0)          # 22 Dec 2026: the launch is ahead, the reentry long past
    out = S.fetch_zones(log=lambda m: None)
    assert out["cancelled"] == ["9144-26"]
    assert [z["msg"] for z in out["zones"]] == ["9168-26"]            # the reentry was cancelled (and is in the past anyway)
    assert out["zones"][0]["region"] == "Southwest" and out["problems"] == []
    # the notice pages are cached: a second run reads the search pages only
    before = sum(1 for u in pages if "guid=" in u)
    S.fetch_zones(log=lambda m: None)
    assert sum(1 for u in pages if "guid=" in u) == before and all(n == 1 for u, n in pages.items() if "guid=" in u)
    assert json.loads(S.NOTICES.read_text())["1"].startswith("Message Originator")
