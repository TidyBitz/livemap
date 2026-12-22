"""maritime.py: a position is believed only inside its named sea area; the common slips are repaired."""
from livemap_helper import maritime


def test_ukmto_248_the_tanker_in_the_sahara():
    # UKMTO 248, 16 Dec 2026: "96 NM east of Ras Al Khafji", Northern Arabian Gulf, given as 28.25 N 5.0388 E
    lat, lon, note = maritime.check_position(28.25, 5.0388888, "Northern Arabian Gulf")
    assert (round(lat, 2), round(lon, 2)) == (28.25, 50.39)
    assert note.startswith("position corrected: the report gives 28.2\u00b0N 5.0\u00b0E")
    assert "28.2\u00b0N 50.4\u00b0E" in note


def test_a_good_position_is_untouched():
    assert maritime.check_position(29.6, 48.75, "Northern Arabian Gulf") == (29.6, 48.75, "")
    assert maritime.check_position(12.5, 44.0, "Gulf of Aden") == (12.5, 44.0, "")
    assert maritime.check_position(4.2, 6.9, "off Bonny", "GoG") == (4.2, 6.9, "")        # MDAT: the region's box
    assert maritime.check_position(1.2, 104.0, "Singapore Strait", "Asia") == (1.2, 104.0, "")


def test_swapped_lat_lon_is_repaired():
    lat, lon, note = maritime.check_position(44.0, 12.5, "Gulf of Aden")
    assert (lat, lon) == (12.5, 44.0) and "corrected" in note


def test_unrepairable_goes_off_the_map_not_elsewhere():
    lat, lon, note = maritime.check_position(28.25, 5.0388888, "Somali Basin")
    assert lat is None and lon is None and note.startswith("position not shown")


def test_unknown_area_is_believed():
    assert maritime.check_position(28.25, 5.0388888, "Somewhere New") == (28.25, 5.0388888, "")


def test_parse_incidents_applies_the_guard():
    data = [{"incidentNumber": 248, "locationLatitude": 28.25, "locationLongitude": 5.0388888, "place": "Northern Arabian Gulf",
             "incidentTypeName": "Attack", "utcDateOfIncident": "2026-12-16T05:55:00Z", "pinColour": "Yellow", "otherDetails": "96NM east of Ras Al Khafji"}]
    out = maritime.parse_incidents(data)
    assert len(out) == 1 and round(out[0]["lon"], 1) == 50.4 and out[0]["pos_note"].startswith("position corrected")
