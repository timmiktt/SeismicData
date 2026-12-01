from obspy import UTCDateTime

from seismic_sep.iris import parse_station_text, select_stations

# Coordinates below are invented for testing the parser and selection logic.
SAMPLE = """\
#Network | Station | Latitude | Longitude | Elevation | SiteName | StartTime | EndTime
CC|SEP|46.2|-122.19|2100.0|Test site A|2004-01-01T00:00:00|
CC|SUG|46.21|-122.17|1900.0|Test site B|2005-01-01T00:00:00|2010-01-01T00:00:00
CC|SUG|46.22|-122.18|1950.0|Test site B new|2010-01-01T00:00:00|
XX|SUG|10.0|10.0|5.0|Other network|2000-01-01T00:00:00|
"""


def test_parse():
    rows = parse_station_text(SAMPLE)
    assert len(rows) == 4
    assert rows[0].network == "CC" and rows[0].latitude == 46.2
    assert rows[0].end is None
    assert rows[1].end == UTCDateTime("2010-01-01")


def test_select_prefers_same_network_and_active_epoch():
    rows = parse_station_text(SAMPLE)
    anchor = rows[0]
    chosen = select_stations(rows, ["SUG", "HOA"], "CC", UTCDateTime("2023-11-11"), anchor)
    assert len(chosen) == 1  # HOA absent from the sample
    assert (chosen[0].network, chosen[0].site_name) == ("CC", "Test site B new")
