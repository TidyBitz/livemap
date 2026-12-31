"""The hazards framework: one zone shape from every source, merged when two sources describe one event; the
FAA adapter on its XML; the NGA parser on a warning written in the NAVAREA conventions and on NGA's real daily
memoranda of 29 Dec 2026 (tests/fixtures/nga)."""
import json
import pathlib
import re

from livemap_helper import faa_tfr, hazards, nga_navwarn, spaceops

FIX = pathlib.Path(__file__).parent / "fixtures"
LAUNCH = (FIX / "uscg_bnm_9168-26.txt").read_text()

FAA_XML = """<?xml version="1.0"?><XNOTAM-Update><Group><Add><Not>
<txtNameAcctFac>FDC</txtNameAcctFac><dateIndexYear>2026</dateIndexYear><noSeqNo>4159</noSeqNo>
<dateIssued>2026-12-18T15:00:00</dateIssued><dateEffective>2026-12-28T01:30:00</dateEffective><dateExpire>2026-12-28T06:45:00</dateExpire>
<codeTimeZone>UTC</codeTimeZone>
<TfrNot><codeFacility>ZLA</codeFacility><txtDescrUSNS>TEMPORARY FLIGHT RESTRICTIONS FOR SPACE OPERATIONS AREA DEFINED AS ...</txtDescrUSNS>
<TFRAreaGroup><aseTFRArea><valDistVerUpper>18000</valDistVerUpper><uomDistVerUpper>FT</uomDistVerUpper></aseTFRArea>
<abdMergedArea><Avx><geoLat>32.10N</geoLat><geoLong>119.10W</geoLong></Avx><Avx><geoLat>34.60N</geoLat><geoLong>120.60W</geoLong></Avx>
<Avx><geoLat>34.30N</geoLat><geoLong>120.60W</geoLong></Avx><Avx><geoLat>32.10N</geoLat><geoLong>119.10W</geoLong></Avx></abdMergedArea></TFRAreaGroup>
</TfrNot></Not></Add></Group></XNOTAM-Update>"""

NGA_WARNING = {"msgYear": 2026, "msgNumber": 1234, "navArea": "4", "subregion": "11,26", "status": "A", "issueDate": "201500Z DEC 2026",
               "text": "NAVAREA IV 1234/26(11,26).\nWESTERN NORTH ATLANTIC.\nFLORIDA.\n1. HAZARDOUS OPERATIONS, ROCKET LAUNCHING\n"
                       "   281200Z TO 281600Z DEC, ALTERNATE\n   291200Z TO 291600Z DEC IN AREAS BOUND BY:\n"
                       "   A. 28-35.00N 080-33.00W, 28-50.00N 079-30.00W,\n      27-50.00N 079-30.00W, 28-25.00N 080-33.00W.\n"
                       "   B. 30-00.00N 075-00.00W, 31-00.00N 074-00.00W, 30-30.00N 073-00.00W.\n2. CANCEL THIS MSG 291700Z DEC 26.\n"}


def test_faa_detail_becomes_a_zone():
    z = faa_tfr.parse_detail(FAA_XML, "6/4159", "Vandenberg SFB, CA, Monday, December 28, 2026 Local")
    assert z["kind"] == "launch" and z["mission"] == "Vandenberg SFB, CA" and z["sources"][0]["ref"] == "FDC 6/4159"
    a = z["areas"][0]
    assert a["ring"] == [[32.1, -119.1], [34.6, -120.6], [34.3, -120.6]] and a["name"] == "to 18000 ft"
    assert a["windows"] == [[1798421400, 1798440300]] and z["first"] == 1798421400    # 28 Dec 2026 01:30-06:45 Z


def test_faa_detail_of_another_type_is_a_flight_restriction():
    z = faa_tfr.parse_detail(FAA_XML.replace("SPACE OPERATIONS", "SECURITY"), "6/5945", "Washington, DC, Monday, December 28, 2026 Local", "SECURITY")
    assert z["kind"] == "tfr" and z["id"] == "tfr:6/5945" and z["type"] == "Security" and z["raw_type"] == "SECURITY"
    assert z["name"] == "Washington, DC" and z["region"] == "Washington" and z["state"] == "DC" and z["notam"] == "6/5945"
    assert z["areas"][0]["altitude"] == "surface to 18000 ft" and z["url"].endswith("detail_6_5945")
    assert z["first"] == 1798421400 and z["last"] == 1798440300 and z["lat"] == round((32.1 + 34.6 + 34.3) / 3, 3)
    fl = FAA_XML.replace("SPACE OPERATIONS", "SECURITY").replace("<valDistVerUpper>18000</valDistVerUpper><uomDistVerUpper>FT</uomDistVerUpper>",
                                                                "<valDistVerUpper>200</valDistVerUpper><uomDistVerUpper>FL</uomDistVerUpper>")
    assert faa_tfr.parse_detail(fl, "6/1", "Andersen AFB, GU", "SECURITY")["areas"][0]["altitude"] == "surface to FL200 (20,000 ft)"
    # issued: the document's dateIssued; without it the list's creation_date; without both the window's start - never now
    plain = FAA_XML.replace("SPACE OPERATIONS", "SECURITY")
    assert faa_tfr.parse_detail(plain, "6/1", "X, GA", "SECURITY")["issued"] == 1797606000
    nodate = re.sub(r"<dateIssued>[^<]*</dateIssued>", "", plain)
    assert faa_tfr.parse_detail(nodate, "6/1", "X, GA", "SECURITY", "12/20/2026 10:30:00")["issued"] == 1797762600
    assert faa_tfr.parse_detail(nodate, "6/1", "X, GA", "SECURITY", "12/20/2026 10:30")["issued"] == 1797762600
    z0 = faa_tfr.parse_detail(nodate, "6/1", "X, GA", "SECURITY")
    assert z0["issued"] == z0["first"]
    longer = FAA_XML.replace("SPACE OPERATIONS", "SECURITY").replace("AREA DEFINED AS ...", "AREA DEFINED AS " + "X " * 300)
    assert len(faa_tfr.parse_detail(longer, "6/1", "Salt Lake City, UT", "SECURITY")["text"]) > 400     # the notice is kept whole, not cut at 160
    # the same document with the space-operations type is a launch zone for the hazards framework, and a
    # "Space operations" restriction when the flight-restriction list asks for it as one
    assert faa_tfr.parse_detail(FAA_XML, "6/5945", "Vandenberg SFB, CA", "SPACE OPERATIONS")["kind"] == "launch"
    sp = faa_tfr.parse_detail(FAA_XML, "6/5945", "Vandenberg SFB, CA", "SPACE OPERATIONS", as_tfr=True)
    assert sp["kind"] == "tfr" and sp["type"] == "Space operations" and sp["raw_type"] == "SPACE OPERATIONS" and sp["name"] == "Vandenberg SFB, CA"


def test_flight_restriction_facts_and_chart_span():
    from livemap_helper.charts import tfr_span
    from livemap_helper.feed import facts_for
    z = faa_tfr.parse_detail(FAA_XML.replace("SPACE OPERATIONS", "SECURITY"), "6/5945", "Washington, DC, Monday, December 28, 2026 Local", "SECURITY")
    facts = dict((r[0], r[1]) for r in facts_for("tfr", z, None)["facts"])
    assert facts["Type"] == "Security" and facts["Place"] == "Washington, DC" and facts["Altitude"] == "Surface to 18000 ft"
    assert facts["NOTAM"] == "FDC 6/5945 \u00b7 FAA" and "Areas" not in facts            # one area: no Areas row
    from livemap_helper.common import clean
    long = clean({"facts": [["Notice", "X" * 900]]})["facts"][0][1]
    assert len(long) == 900                                                              # the notice is a long row: not cut at 160
    assert 0.6 <= tfr_span(z) <= 7.0 and tfr_span({"areas": [], "lon": 0}) == 1.6


def test_nga_warning_in_the_navarea_conventions():
    z = nga_navwarn.parse_warning(NGA_WARNING)
    assert z["kind"] == "launch" and z["mission"] == "Rocket Launching" and z["region"] == "Western North Atlantic Florida"
    assert [a["label"] for a in z["areas"]] == ["A", "B"]
    assert z["areas"][0]["ring"][0] == [28.5833, -80.55] and len(z["areas"][1]["ring"]) == 3
    assert z["areas"][0]["windows"] == [[1798459200, 1798473600], [1798545600, 1798560000]]   # 28 and 29 Dec 2026, 12:00-16:00 Z
    assert nga_navwarn.parse_warning({"text": "ICEBERG BULLETIN. 1. ICEBERGS SIGHTED 45-00N 050-00W.", "issueDate": "201500Z DEC 2026"}) is None


def test_two_sources_describing_one_event_merge_into_one_zone():
    uscg = spaceops.parse_notice(LAUNCH, "70729284", spaceops._issued(LAUNCH), 11)
    faa = faa_tfr.parse_detail(FAA_XML, "6/4159", "Vandenberg SFB, CA, Monday, December 28, 2026 Local")
    other = nga_navwarn.parse_warning(NGA_WARNING)             # Florida: a different event
    merged = hazards.merge([faa, other, uscg])
    assert len(merged) == 2
    west = next(z for z in merged if z["mission"] == "SPACEX R-9")
    assert sorted(s["source"] for s in west["sources"]) == ["faa", "uscg"]
    assert west["areas"][0]["label"] == "A" and len(west["areas"]) == 3            # the Coast Guard's boxes, named
    assert west["first"] == min(uscg["first"], faa["first"]) and west["last"] == max(uscg["last"], faa["last"])
    east = next(z for z in merged if z["mission"] == "Rocket Launching")
    assert [s["source"] for s in east["sources"]] == ["nga"]


def test_fetch_all_survives_a_source_that_fails(monkeypatch, data_dir):
    monkeypatch.setattr(hazards, "ADAPTERS", {})
    good = spaceops.parse_notice(LAUNCH, "1", 1798404905, 11)

    @hazards.adapter("uscg")
    def ok():
        return [good]

    @hazards.adapter("faa")
    def bad():
        raise OSError("no route")
    import importlib
    monkeypatch.setattr(importlib, "import_module", lambda *a, **k: None)
    monkeypatch.setattr(hazards.time, "time", lambda: 1798400000.0)
    out = hazards.fetch_all()
    assert [z["mission"] for z in out["zones"]] == ["SPACEX R-9"] and out["sources"] == {"uscg": 1}
    assert out["problems"] and out["problems"][0].startswith("faa: ")
    hazards.write_json(hazards.ZONES, out)
    assert json.loads(hazards.ZONES.read_text())["zones"][0]["sources"][0]["source"] == "uscg"


def _zone(zid, mission, t0, src="uscg", ring=None):
    ring = ring or [[34.5, -120.7], [33.0, -120.0], [32.5, -121.0]]
    return {"id": zid, "kind": "launch", "mission": mission, "areas": [{"label": "A", "name": "", "ring": ring, "windows": [[t0, t0 + 7200]]}],
            "first": t0, "last": t0 + 7200, "issued": t0 - 86400, "sources": [{"source": src, "ref": zid, "url": ""}], "region": "na"}


def test_twin_notices_fold_into_one_named_for_both():
    """The Coast Guard's notice for a launch that slipped beside the one for the launch that took its slot."""
    folded = hazards.fold_twins([_zone("1", "SPACEX STARLINK G15-19", 1000), _zone("2", "SPACEX STARLINK G15-21", 1060), _zone("3", "SPACEX USSF-494", 500000)])
    assert [z["mission"] for z in folded] == ["SPACEX STARLINK G15-19 / G15-21", "SPACEX USSF-494"]
    assert folded[0]["areas"][0]["windows"] == [[1000, 8200], [1060, 8260]]
    # the same corridor on another night is another launch (R-9 two days after the Starlinks), not a twin
    nights = hazards.fold_twins([_zone("1", "SPACEX STARLINK G15-21", 1000), _zone("2", "SPACEX R-9", 1000 + 2 * 86400)])
    assert [z["mission"] for z in nights] == ["SPACEX STARLINK G15-21", "SPACEX R-9"]
    # different boxes stay apart even with the same window
    apart = hazards.fold_twins([_zone("1", "A", 1000), _zone("2", "B", 1000, ring=[[30, -80], [29, -79], [28, -80]])])
    assert len(apart) == 2


def test_a_notice_for_a_slipped_launch_is_marked():
    launches = [{"name": "Falcon 9 Block 5 | Starlink Group 15-21", "mission": "Starlink Group 15-21", "net": 2000},
                {"name": "Falcon 9 Block 5 | Starlink Group 15-19", "mission": "Starlink Group 15-19", "net": 700000}]
    assert hazards.mark_slipped([_zone("9", "SPACEX STARLINK G15-19", 1000)], launches)[0]["slipped"] is True
    assert hazards.mark_slipped([_zone("9", "SPACEX STARLINK G15-21", 1000)], launches)[0]["slipped"] is False
    # folded twins: one of them is on time, so the boxes are live
    assert hazards.mark_slipped([_zone("9", "SPACEX STARLINK G15-19 / G15-21", 1000)], launches)[0]["slipped"] is False
    # a rocket that has flown: the notice's backup days are moot, and the map keeps the box only through the flight's window
    flown = hazards.mark_slipped([_zone("9", "SPACEX STARLINK G15-21", 1000)], [{"name": "Starlink Group 15-21", "mission": "", "net": 2000, "status": "Success"}])[0]
    assert flown["flown_at"] == 2000
    # a mission the list does not know is left alone
    assert "slipped" not in hazards.mark_slipped([_zone("9", "NROL-99", 1000)], launches)[0]


def test_the_launch_bubble_lists_its_notices():
    import time
    now = time.time()
    z = _zone("1", "SPACEX STARLINK G15-19 / G15-21", now - 600)
    z["areas"] = [dict(z["areas"][0], label=l) for l in "ABC"]
    rows, live = hazards.zones_for_launch({"name": "Falcon 9 Block 5 | Starlink Group 15-21", "mission": "Starlink Group 15-21"}, [z], now)
    assert live == 1 and rows[0][0] == "Hazard areas" and rows[0][1].startswith("3 (A, B, C) \u00b7 Coast Guard \u00b7 live ")
    assert hazards.zones_for_launch({"name": "Electron | BlackSky", "mission": "BlackSky Gen-3 7"}, [z], now) == ([], 0)
    old = _zone("2", "SPACEX STARLINK G15-21", now - 3 * 86400)      # last week's attempt: not this flight's business
    assert hazards.zones_for_launch({"name": "Starlink Group 15-21", "mission": ""}, [old], now) == ([], 0)


FIXTURES = pathlib.Path(__file__).parent / "fixtures" / "nga"


def test_nga_daily_memoranda_real_files():
    """NGA's daily memoranda of 29 Dec 2026 (the API's maintenance outage): the memo splitter and the warning
    parser on real text. XII carries Vandenberg's two Falcon 9 warnings with three lettered areas each and their
    own window lists (a month names the windows before it); IV carries Kourou's daily debris windows."""
    from livemap_helper import nga_navwarn as N
    xii = N.parse_memo((FIXTURES / "DailyMemXII.txt").read_text(), "XII")
    assert len(xii) == 21 and xii[0]["msgNumber"] == "912" and xii[0]["issueDate"] == "290832Z DEC 26" and xii[0]["navArea"] == "XII"
    zones = {z["id"]: z for z in N._zones(xii)}
    assert set(zones) == {"nga:XII-909/26", "nga:XII-907/26"}            # the Navy ranges (844-846) and PMRF (745) are not launches
    z = zones["nga:XII-909/26"]
    assert z["kind"] == "launch" and z["mission"] == "Rocket Launching" and z["region"] == "North Pacific California"
    assert [(a["label"], len(a["ring"]), len(a["windows"])) for a in z["areas"]] == [("A", 10, 4), ("B", 6, 4), ("C", 11, 4)]
    a = z["areas"][0]
    assert a["ring"][0] == [32.0833, -119.1333]
    assert a["windows"][0] == [1798654860, 1798670640]                    # 301821Z TO 302244Z DEC 26
    assert a["windows"][2] == [1798825920, 1798841700]                    # 011752Z TO 012215Z, January 2027 named two windows later
    assert a["windows"][3] == [1798911480, 1798927260]                    # 021738Z TO 022201Z JAN 27
    assert zones["nga:XII-909/26"]["areas"][2]["windows"][0][1] - zones["nga:XII-909/26"]["areas"][0]["windows"][0][1] == 20 * 60   # C closes 20 min after A
    assert z["issued"] == 1797798120                                      # 202022Z DEC 26
    iv = N.parse_memo((FIXTURES / "DailyMemIV.txt").read_text(), "IV")
    assert len(iv) == 109                                                 # the six GENADMIN-headed relics at the end have no DTG and are left out
    zones = {z["id"]: z for z in N._zones(iv)}
    assert set(zones) == {"nga:IV-2033/26", "nga:IV-2032/26"}
    z = zones["nga:IV-2033/26"]
    assert z["kind"] == "reentry" and len(z["areas"]) == 1 and len(z["areas"][0]["windows"]) == 31   # 23 Dec thru 22 Jan, daily
    assert z["areas"][0]["windows"][0] == [1798018440, 1798020840]        # 0934Z TO 1014Z on 23 Dec 2026
    assert z["areas"][0]["windows"][-1][0] == 1800610440                  # 22 Jan 2027 09:34Z


def test_unnamed_notice_attaches_to_the_launch_by_pad_and_hour():
    """NGA's warnings and the FAA's TFRs name no mission: they join the launch whose time one window covers and
    whose pad an area lies near; a named notice still goes by its name (0.59)."""
    now = 1798600000
    vafb = {"name": "Falcon 9 Block 5", "mission": "USSF-494", "net": now + 4 * 3600, "lat": 34.632, "lon": -120.611}
    ring = [[34.3167, -120.5667], [34.45, -120.6167], [32.0833, -119.1333]]
    nga = {"id": "nga:XII-907/26", "kind": "launch", "mission": "Rocket Launching", "areas": [{"label": "A", "ring": ring, "windows": [[now + 2 * 3600, now + 7 * 3600]]}],
           "sources": [{"source": "nga", "ref": "NAVAREA XII 907/26"}]}
    rows, live = hazards.zones_for_launch(vafb, [nga], now)
    assert len(rows) == 1 and rows[0][0] == "Hazard areas" and "NGA" in rows[0][1] and live == 0 and "UTC" not in rows[0][1] and "(5 h)" in rows[0][1]
    # the same warning on another day, or far from the pad, is not this launch's
    later = dict(nga, areas=[{"label": "A", "ring": ring, "windows": [[now + 30 * 3600, now + 35 * 3600]]}])
    assert hazards.zones_for_launch(vafb, [later], now) == ([], 0)
    canaveral = dict(vafb, lat=28.562, lon=-80.577)
    assert hazards.zones_for_launch(canaveral, [nga], now) == ([], 0)
    # a named notice for another mission on the same pad and hour stays with its own mission
    named = dict(nga, id="uscg:1", mission="Starlink Group 15-19", sources=[{"source": "uscg", "ref": "x"}])
    assert hazards.zones_for_launch(vafb, [named], now) == ([], 0)


def test_backup_windows_before_a_slipped_launch_are_not_live():
    """Starlink 15-19 slipped to 2 Jan while its Coast Guard notice still listed today's window: the bubble said
    "live" for a launch four days off. Windows that end over 12 h before the launch are left out (0.59)."""
    now = 1798600000
    launch = {"name": "Falcon 9 Block 5", "mission": "Starlink Group 15-19", "net": now + 4 * 86400, "lat": 34.632, "lon": -120.611}
    ring = [[34.3, -120.6], [34.4, -120.7], [32.0, -119.1]]
    z = {"id": "uscg:1", "kind": "launch", "mission": "Starlink 15-19", "sources": [{"source": "uscg", "ref": "x"}],
         "areas": [{"label": "A", "ring": ring, "windows": [[now - 600, now + 3600], [now + 4 * 86400 - 1800, now + 4 * 86400 + 3600]]}]}
    rows, live = hazards.zones_for_launch(launch, [z], now)
    assert live == 0 and len(rows) == 1 and "live" not in rows[0][1]


def test_reentry_strip_follows_its_launch():
    """NGA's HYDROPAC 3836/26 (a second stage's disposal strip, 30 Dec 20:08Z) opens two hours after XII 909/26's
    30 Dec window; 909/26 is tied to Starlink 15-19, which The Space Devs moved to 2 Jan. The strip takes the
    launch's time, so the map skips the 30 Dec window, and the launch's bubble lists it as a Debris area (0.59)."""
    day = 86400
    t0 = 1798654860                                                   # 30 Dec 2026 18:21Z
    launch_zone = {"id": "nga:XII-909/26", "kind": "launch", "mission": "Rocket Launching", "sources": [{"source": "nga", "ref": "NAVAREA XII 909/26"}],
                   "areas": [{"label": "A", "ring": [[34.3, -120.6], [34.4, -120.7], [32.0, -119.1]], "windows": [[t0 + i * day, t0 + i * day + 4 * 3600] for i in range(4)]}]}
    # the Coast Guard names the mission; folded, the zone carries the name
    launch_zone["mission"] = "Starlink 15-19"
    strip = {"id": "nga:HYDROPAC-3836/26", "kind": "reentry", "mission": "Space Debris", "region": "South Pacific", "sources": [{"source": "nga", "ref": "HYDROPAC 3836/26"}],
             "areas": [{"label": "A", "ring": [[-30.0, -110.0], [-40.0, -100.0], [-45.0, -95.0]], "windows": [[t0 + i * day + 2 * 3600, t0 + i * day + 6 * 3600] for i in range(4)]}]}
    launches = [{"name": "Falcon 9 Block 5", "mission": "Starlink Group 15-19", "net": t0 + 3 * day + 20 * 60, "lat": 34.632, "lon": -120.611, "status": "Go"}]
    zones = hazards.mark_slipped([launch_zone, strip], launches)
    assert launch_zone["net"] == launches[0]["net"] and not launch_zone["slipped"]
    assert strip["net"] == launches[0]["net"] and not strip["slipped"]  # tied through the launch zone's windows
    rows, live = hazards.zones_for_launch(launches[0], zones, t0 + 3600)
    assert [r[0] for r in rows] == ["Hazard areas", "Debris area"] and "the stage comes down here" in rows[1][1]


def test_notice_without_its_boilerplate():
    """A security NOTAM's legal paragraph (49 USC 40103(b)(3) through the deadly-force clause) is the same in every
    one; the tidy notice keeps the place, the restriction, the reason, the exceptions and the contact (0.59)."""
    t = ("!FDC 6/5548 ZLA CA..AIRSPACE PASADENA, CA..TEMPORARY FLIGHT RESTRICTIONS. JANUARY 2, 2027 LOCAL. PURSUANT TO 49 USC 40103(B)(3), "
         "THE FEDERAL AVIATION ADMINISTRATION (FAA) CLASSIFIES THE AIRSPACE DEFINED IN THIS NOTAM AS 'NTL DEFENSE AIRSPACE'. PILOTS WHO DO NOT "
         "ADHERE TO THE FOLLOWING PROC MAY BE INTERCEPTED, DETAINED AND INTERVIEWED BY LAW ENFORCEMENT/SECURITY PERSONNEL. ANY OF THE FOLLOWING "
         "ADDITIONAL ACTIONS MAY ALSO BE TAKEN AGAINST A PILOT WHO DOES NOT COMPLY WITH THE RQMNTS OR ANY SPECIAL INSTRUCTIONS OR PROC ANNOUNCED "
         "IN THIS NOTAM: A) THE FAA MAY TAKE ADMINISTRATIVE ACTION, INCLUDING IMPOSING CIVIL PENALTIES AND THE SUSPENSION OR REVOCATION OF AIRMEN "
         "CERTIFICATES; OR B) THE UNITED STATES GOVERNMENT MAY PURSUE CRIMINAL CHARGES, INCLUDING CHARGES UNDER 49 USC SECTION 46307; OR C) THE "
         "UNITED STATES GOVERNMENT MAY USE DEADLY FORCE AGAINST THE AIRBORNE ACFT, IF IT IS DETERMINED THAT THE ACFT POSES AN IMMINENT SECURITY "
         "THREAT. PURSUANT TO 14 CFR 99.7, SPECIAL SECURITY INSTRUCTIONS, ALL ACFT FLT OPS ARE PROHIBITED: WI 2NM FM ANY POINT ALONG A LINE "
         "STARTING AT 340826N1180933W ENDING AT 340937N1180536W SFC-2000FT AGL EFFECTIVE 2701021600 UTC (0600 LOCAL 01/02/27) UNTIL 2701022200 "
         "UTC (1400 LOCAL 01/02/27). ROSE PARADE. EXC ACFT OPERATING DIRECTLY TO/FROM AN AIRPORT WITHIN THE TFR, LAW ENFORCEMENT, MILITARY AND "
         "AIR AMBULANCE WITH ATC AUTHORIZATION. SOCAL TRACON, 310-725-3600, IS THE FAA CDN FACILITY.")
    out = faa_tfr.tidy_notice(t)
    assert out.startswith("AIRSPACE PASADENA, CA JANUARY 2, 2027 LOCAL. ALL ACFT FLT OPS ARE PROHIBITED")
    assert "ROSE PARADE" in out and "SOCAL TRACON, 310-725-3600" in out and "EXC ACFT" in out
    for gone in ("DEADLY FORCE", "PURSUANT", "CLASSIFIES", "INTERCEPTED", "ADMINISTRATIVE ACTION", "CRIMINAL CHARGES", "SPECIAL SECURITY INSTRUCTIONS", "!FDC"):
        assert gone not in out
    assert len(out) < 560 < len(t)
    h = ("!FDC 6/9001 ZHU TX..AIRSPACE BROWNSVILLE, TX..TEMPORARY FLIGHT RESTRICTIONS WI AN AREA DEFINED AS 3NM RADIUS OF 260000N0970000W "
         "SFC-5000FT. TO PROVIDE A SAFE ENVIRONMENT FOR FIRE FIGHTING ACFT OPS. PURSUANT TO 14 CFR SECTION 91.137(A)(2) TEMPORARY FLIGHT "
         "RESTRICTIONS ARE IN EFFECT. HOUSTON ARTCC TEL 281-230-5560 IS THE FAA CDN FACILITY.")
    out = faa_tfr.tidy_notice(h)
    assert "FIRE FIGHTING" in out and "HOUSTON ARTCC TEL 281-230-5560" in out and "PURSUANT" not in out and "ARE IN EFFECT" not in out


def test_unnamed_notice_of_a_flown_rocket_keeps_no_backup_days():
    """NGA's 907/26 named no mission; USSF-494 flew in its 30 Dec window, and the 31 Dec backup window lit up the
    next evening. An unnamed zone is tied to the launch by pad and hour, so flown_at is set (0.59)."""
    t0 = 1798594800                                                   # 30 Dec 2026 01:20Z, the window USSF-494 used
    z = {"id": "nga:XII-907/26", "kind": "launch", "mission": "Rocket Launching", "sources": [{"source": "nga", "ref": "NAVAREA XII 907/26"}],
         "areas": [{"label": "A", "ring": [[34.3, -120.6], [34.4, -120.7], [32.0, -119.1]], "windows": [[t0 + i * 86400 - 14 * 60 * i, t0 + i * 86400 + 4 * 3600] for i in range(3)]}]}
    launches = [{"name": "Falcon 9 Block 5", "mission": "USSF-494", "net": t0 + 2 * 3600, "lat": 34.632, "lon": -120.611, "status": "Success"}]
    hazards.mark_slipped([z], launches)
    assert z.get("flown_at") == t0 + 2 * 3600 and z.get("net") == t0 + 2 * 3600 and not z["slipped"]


def test_notice_no_launch_claims_is_an_orphan():
    """A notice that fits no launch in the list is marked orphan: the map draws its first window only (0.59)."""
    z = {"id": "nga:XII-1/27", "kind": "launch", "mission": "Rocket Launching", "sources": [{"source": "nga", "ref": "x"}],
         "areas": [{"label": "A", "ring": [[34.3, -120.6], [34.4, -120.7], [32.0, -119.1]], "windows": [[1798594800, 1798609200], [1798681200, 1798695600]]}]}
    hazards.mark_slipped([z], [{"name": "Electron", "mission": "X", "net": 1798594800 + 3600, "lat": -39.26, "lon": 177.86, "status": "Go"}])
    assert z.get("orphan") is True and "net" not in z


def test_two_notams_for_one_place_and_dates_fold_into_one_row():
    """Coyote Wells, CA: 6/2652 and 6/2656, two strips, same kind, same dates -> one restriction with two areas and
    both numbers; Pasadena's two notices on different days stay two (0.59)."""
    from livemap_helper.feed import fold_tfrs
    t = 1798600000
    mk = lambda n, name, first, last: {"id": "tfr:" + n, "notam": n, "raw_type": "SECURITY", "type": "Security", "name": name, "first": first, "last": last, "issued": t,
                                       "areas": [{"label": "A", "ring": [[32.7, -115.5], [32.7, -115.4], [32.6, -115.4]], "windows": [[first, last]]}]}
    folded = fold_tfrs([mk("6/2652", "Coyote Wells, CA", t, t + 86400), mk("6/2656", "Coyote Wells, CA", t + 600, t + 86400 + 600),
                        mk("6/5548", "Pasadena, CA", t + 86400, t + 90000), mk("6/5549", "Pasadena, CA", t + 2 * 86400, t + 180000)])
    assert len(folded) == 3
    cw = next(z for z in folded if "Coyote" in z["name"])
    assert cw["notams"] == ["6/2652", "6/2656"] and [a["label"] for a in cw["areas"]] == ["A", "B"] and cw["id"] == "tfr:6/2652+6/2656"


def test_place_names_in_capitals_are_set_in_title_case():
    tp = faa_tfr.tidy_place
    assert tp("ANDERSEN AFB, GU") == "Andersen AFB, GU" and tp("NE BRYAN, TX") == "NE Bryan, TX" and tp("MAYPORT, FL") == "Mayport, FL"
    assert tp("GRAND FORKS AFB, ND") == "Grand Forks AFB, ND" and tp("LIBBY AAF, AZ") == "Libby AAF, AZ" and tp("SAN ANGELO, TX") == "San Angelo, TX"
    assert tp("Pasadena, CA") == "Pasadena, CA" and tp("Coyote Wells, CA") == "Coyote Wells, CA"           # already names: untouched
    assert tp("WASHINGTON, DC") == "Washington, DC" and tp("PORT OF LOS ANGELES, CA") == "Port of Los Angeles, CA"


def test_a_long_notam_is_kept_whole():
    """The NOTAM text is not cut at a screen's worth any more: the bubble scrolls (NOTICE_LEN, LONG_LEN)."""
    from livemap_helper.common import clean
    from livemap_helper.faa_tfr import NOTICE_LEN
    assert NOTICE_LEN >= 4000
    long = clean({"facts": [["Notice", "X" * 4000]]})["facts"][0][1]
    assert len(long) == 4000


def test_tidy_notice_keeps_web_addresses_whole():
    """The sentence spacing ("8276.E. THE" -> "8276. E. THE") must not break "HTTPS://TFR.FAA.GOV/" into pieces."""
    from livemap_helper.faa_tfr import tidy_notice
    out = tidy_notice("CTC THE SOSC AT 202-267-8276.E. REVIEW AT HTTPS://TFR.FAA.GOV/ OR HTTPS://WWW.1800WXBRIEF.COM. 2701010500-2701010900")
    assert "8276. E. REVIEW" in out and "HTTPS://TFR.FAA.GOV/" in out and "HTTPS://WWW.1800WXBRIEF.COM." in out
