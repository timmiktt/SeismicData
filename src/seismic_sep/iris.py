"""Station coordinates from the IRIS FDSN station web service.

Service documentation: http://service.iris.edu/fdsnws/station/1/
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Iterable

import requests
from obspy import UTCDateTime

STATION_URL = "https://service.iris.edu/fdsnws/station/1/query"


@dataclass(frozen=True)
class StationInfo:
    network: str
    station: str
    latitude: float
    longitude: float
    elevation_m: float
    site_name: str
    start: UTCDateTime | None
    end: UTCDateTime | None

    def active_at(self, t: UTCDateTime) -> bool:
        """True if this station epoch was operating at time t."""
        return (self.start is None or self.start <= t) and (self.end is None or t <= self.end)


def _parse_time(text: str) -> UTCDateTime | None:
    text = text.strip()
    return UTCDateTime(text) if text else None


def parse_station_text(text: str) -> list[StationInfo]:
    """Parse the pipe-delimited ``format=text`` response (level=station).

    Columns: Network|Station|Latitude|Longitude|Elevation|SiteName|StartTime|EndTime
    """
    out = []
    for line in text.splitlines():
        if not line.strip() or line.startswith("#"):
            continue
        f = [p.strip() for p in line.split("|")]
        out.append(
            StationInfo(
                network=f[0],
                station=f[1],
                latitude=float(f[2]),
                longitude=float(f[3]),
                elevation_m=float(f[4]),
                site_name=f[5],
                start=_parse_time(f[6]),
                end=_parse_time(f[7]) if len(f) > 7 else None,
            )
        )
    return out


def query_stations(
    stations: Iterable[str],
    network: str = "*",
    timeout: float = 30.0,
) -> list[StationInfo]:
    """Return every station epoch IRIS knows for the given station codes."""
    params = {
        "network": network,
        "station": ",".join(stations),
        "level": "station",
        "format": "text",
        "nodata": "404",
    }
    resp = requests.get(STATION_URL, params=params, timeout=timeout)
    if resp.status_code == 404:  # FDSN "no data" response
        return []
    resp.raise_for_status()
    return parse_station_text(resp.text)


def _distance_km(a: StationInfo, b: StationInfo) -> float:
    """Great-circle distance (haversine)."""
    lat1, lon1, lat2, lon2 = map(math.radians, (a.latitude, a.longitude, b.latitude, b.longitude))
    h = math.sin((lat2 - lat1) / 2) ** 2 + math.cos(lat1) * math.cos(lat2) * math.sin((lon2 - lon1) / 2) ** 2
    return 2 * 6371.0 * math.asin(math.sqrt(h))


def select_stations(
    candidates: list[StationInfo],
    wanted: Iterable[str],
    preferred_network: str,
    reference_time: UTCDateTime,
    anchor: StationInfo | None = None,
) -> list[StationInfo]:
    """Pick one entry per wanted station code.

    Station codes are only unique within a network, and stations can have
    several epochs, so for each code we rank candidates by:
      1. same network as the recorded data,
      2. epoch active at ``reference_time`` (the data's date),
      3. closest to ``anchor`` (the recording station),
      4. most recent start date.
    """
    def rank(c: StationInfo) -> tuple[bool, bool, float, float]:
        """Sort key: lower is better."""
        return (
            c.network != preferred_network,
            not c.active_at(reference_time),
            _distance_km(c, anchor) if anchor else 0.0,
            -(c.start.timestamp if c.start else 0.0),
        )

    chosen = []
    for code in wanted:
        options = [c for c in candidates if c.station == code]
        if options:
            chosen.append(min(options, key=rank))
    return chosen
