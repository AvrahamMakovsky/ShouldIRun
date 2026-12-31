#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Should I Run? Route Lab v26 - route verifier core.
Author: Avraham Makovsky

Purpose
- Rebuild the app around route validation, not arrival display.
- First prove direct route candidates between source and destination.
- Only then attach SIRI/live evidence.
- Keep SIRI-only evidence separate so irrelevant buses do not pollute the main result.

This is intentionally a diagnostic MVP, not the full Google Maps-like UI yet.
"""

from __future__ import annotations

import json
import hashlib
from pathlib import Path
import math
import os
import re
import socket
import sys
import threading
import time
import traceback
import urllib.error
import urllib.parse
import urllib.request
import webbrowser
from dataclasses import dataclass, asdict
from datetime import datetime, timedelta, timezone
import mot_history
import historical_prior
import historical_hourly
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any, Dict, Iterable, List, Optional, Sequence, Tuple

try:
    from zoneinfo import ZoneInfo
except Exception:  # pragma: no cover
    ZoneInfo = None  # type: ignore

BASE_URL = "https://open-bus-stride-api.hasadna.org.il"
APP_NAME = "Should I Run? Route Verifier Core v26"
USER_AGENT = "ShouldIRunRouteVerifier/0.26 (+local Python app)"
JERUSALEM_TZ_NAME = "Asia/Jerusalem"
DEFAULT_CITY = "ירושלים"
DEFAULT_ORIGIN_CODE = ""
DEFAULT_DEST_CODE = ""
DEFAULT_ORIGIN_LABEL = ""
DEFAULT_DEST_LABEL = ""
DEFAULT_SOURCE_RADIUS_M = 350
DEFAULT_DEST_RADIUS_M = 650
DEFAULT_MINUTES = 90
DEFAULT_LIMIT = 80
REQUEST_TIMEOUT = 18
# SIRI endpoints can be much slower than GTFS/stop endpoints. Keep them bounded so
# route validation does not wait minutes just to populate live-evidence sections.
SIRI_REQUEST_TIMEOUT = 6
MAX_NEARBY_STOPS_PER_SIDE = 7
MAX_ORIGIN_ARRIVAL_FETCHES = 6
MAX_DEST_ARRIVAL_FETCHES = 7
# This is now a safety cap. v25 also caches validation by route variant so it should
# usually fetch far fewer ride paths than this.
MAX_PATH_FETCHES = 32
MAX_SIRI_STOP_FETCHES = 3
SIRI_LIMIT = 30
MAX_SIRI_ROUTE_MAPPINGS = 12
# A SIRI route/line match is not enough. To count as live evidence for a
# specific planned bus, the SIRI trip start must be close to the GTFS ride
# start or share strong journey identity. Otherwise old SIRI rows can make
# future planned trips look falsely verified.
SIRI_TRIP_START_TOLERANCE_MIN = 25
SIRI_STOP_ORDER_TOLERANCE = 1
JERUSALEM_CENTER = {"lat": 31.792065, "lon": 35.220651}

# In-memory caches. Safe for local prototype. They reset when the server restarts.
STOP_DISCOVERY_CACHE: Dict[str, Dict[str, Any]] = {}
CITY_STOPS_CACHE: Dict[str, List[Dict[str, Any]]] = {}
STOP_ARRIVALS_CACHE: Dict[str, List[Dict[str, Any]]] = {}
RIDE_PATH_CACHE: Dict[str, List[Dict[str, Any]]] = {}
SIRI_STOP_CACHE: Dict[str, List[Dict[str, Any]]] = {}
SIRI_ROUTE_CACHE: Dict[str, Dict[str, Any]] = {}
GTFS_ROUTE_LOOKUP_CACHE: Dict[str, Dict[str, Any]] = {}
VALIDATION_VARIANT_CACHE: Dict[str, PathValidation] = {}


@dataclass
class ApiResult:
    title: str
    url: str
    status_code: int
    error: Optional[str]
    row_count: int
    elapsed_ms: int


@dataclass
class StopCandidate:
    code: str
    name: str
    city: str
    gtfs_stop_id: str
    siri_stop_id: str
    lat: Optional[float]
    lon: Optional[float]
    distance_m: Optional[int]
    source: str

    def label(self) -> str:
        parts = []
        if self.name:
            parts.append(self.name)
        if self.code:
            parts.append(self.code)
        return " - ".join(parts) if parts else self.gtfs_stop_id


@dataclass
class PlannedArrival:
    line: str
    arrival_raw: str
    arrival_time: str
    minutes: Optional[int]
    gtfs_ride_id: str
    journey_ref: str
    route_long_name: str
    agency: str
    line_ref: str
    operator_ref: str
    route_mkt: str
    route_direction: str
    route_alternative: str
    gtfs_route_id: str
    origin_stop_code: str
    origin_gtfs_stop_id: str
    origin_stop_name: str
    raw: Dict[str, Any]


@dataclass
class PathValidation:
    state: str
    valid: bool
    reason: str
    origin_index: Optional[int]
    destination_index: Optional[int]
    point_count: int
    path_points_preview: List[Dict[str, Any]]
    trip_start_raw: str = ""
    origin_order: Optional[int] = None
    destination_order: Optional[int] = None


@dataclass
class RouteCandidate:
    status: str
    line: str
    confidence: int
    recommendation: str
    origin_stop: StopCandidate
    destination_stop: StopCandidate
    planned: PlannedArrival
    validation: PathValidation
    siri_matches: List[Dict[str, Any]]
    warnings: List[str]


def local_tz():
    if ZoneInfo is not None:
        try:
            return ZoneInfo(JERUSALEM_TZ_NAME)
        except Exception:
            pass
    return timezone(timedelta(hours=3))


def now_local() -> datetime:
    return datetime.now(local_tz())


def service_date() -> str:
    return now_local().date().isoformat()


def iso(dt: datetime) -> str:
    return dt.replace(microsecond=0).isoformat(timespec="seconds")


def parse_dt(value: Any) -> Optional[datetime]:
    if value in (None, ""):
        return None
    try:
        return datetime.fromisoformat(str(value).replace("Z", "+00:00")).astimezone(local_tz())
    except Exception:
        return None


def fmt_time(value: Any) -> str:
    dt = parse_dt(value)
    return dt.strftime("%H:%M") if dt else ("" if value in (None, "") else str(value)[:16])


def minutes_until(value: Any) -> Optional[int]:
    dt = parse_dt(value)
    if not dt:
        return None
    return int(round((dt - now_local()).total_seconds() / 60.0))


def stringify(value: Any) -> str:
    if value is None:
        return ""
    if isinstance(value, (dict, list)):
        return json.dumps(value, ensure_ascii=False)[:500]
    return str(value)


def first_list(data: Any) -> List[Dict[str, Any]]:
    if isinstance(data, list):
        return [x for x in data if isinstance(x, dict)]
    if isinstance(data, dict):
        for key in ("data", "results", "items", "rows"):
            if isinstance(data.get(key), list):
                return [x for x in data[key] if isinstance(x, dict)]
    return []


def find_first_key(obj: Any, keys: Sequence[str]) -> Any:
    """Recursively find the first non-empty value for likely field names."""
    if isinstance(obj, dict):
        for key in keys:
            if key in obj and obj[key] not in (None, ""):
                return obj[key]
        for value in obj.values():
            found = find_first_key(value, keys)
            if found not in (None, ""):
                return found
    elif isinstance(obj, list):
        for item in obj:
            found = find_first_key(item, keys)
            if found not in (None, ""):
                return found
    return None


def as_float(value: Any) -> Optional[float]:
    if value in (None, ""):
        return None
    try:
        return float(value)
    except Exception:
        return None


def haversine_m(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    r = 6371000.0
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dp = math.radians(lat2 - lat1)
    dl = math.radians(lon2 - lon1)
    a = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return 2 * r * math.atan2(math.sqrt(a), math.sqrt(1 - a))


def dedupe_by(items: Iterable[Any], key_func) -> List[Any]:
    out = []
    seen = set()
    for item in items:
        key = key_func(item)
        if key in seen:
            continue
        seen.add(key)
        out.append(item)
    return out


class OpenBusClient:
    def __init__(self):
        self.results: List[ApiResult] = []

    def reset_log(self):
        self.results.clear()

    def get(self, path: str, params: Dict[str, Any], retries: int = 1, timeout: int = REQUEST_TIMEOUT) -> Tuple[Any, ApiResult]:
        clean = {k: v for k, v in params.items() if v not in (None, "", [], {})}
        url = f"{BASE_URL}{path}?{urllib.parse.urlencode(clean, doseq=True)}"
        headers = {
            "User-Agent": USER_AGENT,
            "Accept": "application/json",
            "Accept-Language": "he,en;q=0.9",
        }
        last_error: Optional[str] = None
        start_all = time.monotonic()
        for attempt in range(retries + 1):
            start = time.monotonic()
            try:
                req = urllib.request.Request(url, headers=headers)
                with urllib.request.urlopen(req, timeout=timeout) as resp:
                    text = resp.read().decode(resp.headers.get_content_charset() or "utf-8", errors="replace")
                    data: Any
                    try:
                        data = json.loads(text)
                    except Exception:
                        data = {"raw_text": text}
                    rows = first_list(data)
                    elapsed_ms = int((time.monotonic() - start) * 1000)
                    result = ApiResult(path, url, resp.status, None, len(rows), elapsed_ms)
                    self.results.append(result)
                    return data, result
            except urllib.error.HTTPError as exc:
                last_error = f"HTTP {exc.code}: {exc.reason}"
                if exc.code in (429, 500, 502, 503, 504) and attempt < retries:
                    time.sleep(0.7 * (attempt + 1))
                    continue
            except Exception as exc:
                last_error = f"Request error: {exc}"
                if attempt < retries:
                    time.sleep(0.5 * (attempt + 1))
                    continue
        elapsed_ms = int((time.monotonic() - start_all) * 1000)
        result = ApiResult(path, url, 0, last_error, 0, elapsed_ms)
        self.results.append(result)
        return {}, result


CLIENT = OpenBusClient()


def stop_from_row(row: Dict[str, Any], distance_m: Optional[int] = None, source: str = "api") -> StopCandidate:
    code = stringify(find_first_key(row, ("code", "stop_code", "gtfs_stop__code")))
    gtfs_id = stringify(find_first_key(row, ("id", "gtfs_stop_id", "gtfs_stop__id")))
    name = stringify(find_first_key(row, ("name", "stop_name", "gtfs_stop__name")))
    city = stringify(find_first_key(row, ("city", "gtfs_stop__city")))
    lat = as_float(find_first_key(row, ("lat", "gtfs_stop__lat")))
    lon = as_float(find_first_key(row, ("lon", "gtfs_stop__lon")))
    return StopCandidate(
        code=code,
        name=name,
        city=city,
        gtfs_stop_id=gtfs_id,
        siri_stop_id="",
        lat=lat,
        lon=lon,
        distance_m=distance_m,
        source=source,
    )


def discover_stop(code: str) -> StopCandidate:
    code = stringify(code).strip()
    cache_key = f"{service_date()}|{code}"
    if cache_key in STOP_DISCOVERY_CACHE:
        return StopCandidate(**STOP_DISCOVERY_CACHE[cache_key])

    gtfs_rows: List[Dict[str, Any]] = []
    # Prefer service-date row, but fallback because GTFS date availability has been inconsistent in testing.
    for params in (
        {"code": code, "date_from": service_date(), "date_to": service_date(), "limit": 20},
        {"code": code, "limit": 20},
    ):
        data, res = CLIENT.get("/gtfs_stops/list", params, retries=1)
        rows = first_list(data) if not res.error else []
        if rows:
            gtfs_rows = rows
            break

    siri_id = ""
    data, res = CLIENT.get("/siri_stops/list", {"codes": code, "limit": 10}, retries=0)
    siri_rows = first_list(data) if not res.error else []
    if siri_rows:
        siri_id = stringify(find_first_key(siri_rows[0], ("id", "siri_stop_id")))

    stop = stop_from_row(gtfs_rows[0], distance_m=0, source="exact code") if gtfs_rows else StopCandidate(
        code=code,
        name="",
        city="",
        gtfs_stop_id="",
        siri_stop_id=siri_id,
        lat=None,
        lon=None,
        distance_m=0,
        source="exact code unresolved",
    )
    stop.siri_stop_id = siri_id
    STOP_DISCOVERY_CACHE[cache_key] = asdict(stop)
    return stop


def fetch_city_stops(city: str, max_rows: int = 20000) -> List[StopCandidate]:
    city = city or DEFAULT_CITY
    cache_key = f"{service_date()}|{city}|{max_rows}"
    if cache_key in CITY_STOPS_CACHE:
        return [StopCandidate(**x) for x in CITY_STOPS_CACHE[cache_key]]

    rows: List[Dict[str, Any]] = []
    page_size = 5000
    for offset in range(0, max_rows, page_size):
        data, res = CLIENT.get("/gtfs_stops/list", {
            "city": city,
            "date_from": service_date(),
            "date_to": service_date(),
            "limit": page_size,
            "offset": offset,
        }, retries=1)
        page = first_list(data) if not res.error else []
        rows.extend(page)
        if len(page) < page_size:
            break

    # Fallback without date if current date did not return city rows.
    if not rows:
        data, res = CLIENT.get("/gtfs_stops/list", {"city": city, "limit": min(max_rows, 20000)}, retries=1)
        rows = first_list(data) if not res.error else []

    stops = [stop_from_row(row, source="city stops") for row in rows]
    stops = [s for s in stops if s.code and s.gtfs_stop_id and s.lat is not None and s.lon is not None]
    stops = dedupe_by(stops, lambda s: (s.code, s.gtfs_stop_id))
    CITY_STOPS_CACHE[cache_key] = [asdict(s) for s in stops]
    return stops


def nearby_stops(anchor: StopCandidate, city: str, radius_m: int, max_count: int, side: str) -> List[StopCandidate]:
    candidates: List[StopCandidate] = []
    if anchor.gtfs_stop_id:
        candidates.append(anchor)
    if anchor.lat is None or anchor.lon is None:
        return candidates[:max_count]

    city_stops = fetch_city_stops(city)
    for s in city_stops:
        if s.lat is None or s.lon is None:
            continue
        d = int(round(haversine_m(float(anchor.lat), float(anchor.lon), float(s.lat), float(s.lon))))
        if d <= radius_m:
            s.distance_m = d
            s.source = f"nearby {side}"
            candidates.append(s)
    candidates = dedupe_by(candidates, lambda s: s.code)
    candidates.sort(key=lambda s: (999999 if s.distance_m is None else s.distance_m, s.code))
    return candidates[:max_count]


def normalize_planned(row: Dict[str, Any], stop: StopCandidate) -> Optional[PlannedArrival]:
    line = stringify(find_first_key(row, ("gtfs_route__route_short_name", "route_short_name", "line_number"))).strip()
    if not line:
        return None
    arrival = find_first_key(row, ("arrival_time", "gtfs_ride_stop__arrival_time", "planned_arrival_time", "planned_time"))
    # In some user-case rows, the only available time may be the ride planned start. Keep it but mark via raw details.
    if arrival in (None, ""):
        arrival = find_first_key(row, ("planned_start_time", "gtfs_ride__start_time", "start_time"))
    arrival_s = stringify(arrival)
    gtfs_ride_id = stringify(find_first_key(row, ("gtfs_ride_id", "gtfs_ride_stop__gtfs_ride_id", "id")))
    gtfs_route_id = stringify(find_first_key(row, ("gtfs_ride__gtfs_route_id", "gtfs_route_id", "gtfs_route__id")))
    return PlannedArrival(
        line=line,
        arrival_raw=arrival_s,
        arrival_time=fmt_time(arrival_s),
        minutes=minutes_until(arrival_s),
        gtfs_ride_id=gtfs_ride_id,
        journey_ref=stringify(find_first_key(row, ("gtfs_ride__journey_ref", "journey_ref"))),
        route_long_name=stringify(find_first_key(row, ("gtfs_route__route_long_name", "route_long_name"))),
        agency=stringify(find_first_key(row, ("gtfs_route__agency_name", "agency_name"))),
        line_ref=stringify(find_first_key(row, ("gtfs_route__line_ref", "line_ref"))),
        operator_ref=stringify(find_first_key(row, ("gtfs_route__operator_ref", "operator_ref"))),
        route_mkt=stringify(find_first_key(row, ("gtfs_route__route_mkt", "route_mkt"))),
        route_direction=stringify(find_first_key(row, ("gtfs_route__route_direction", "route_direction"))),
        route_alternative=stringify(find_first_key(row, ("gtfs_route__route_alternative", "route_alternative"))),
        gtfs_route_id=gtfs_route_id,
        origin_stop_code=stop.code,
        origin_gtfs_stop_id=stop.gtfs_stop_id,
        origin_stop_name=stop.name,
        raw=row,
    )


def fetch_planned_arrivals_for_stop(stop: StopCandidate, minutes: int, limit: int) -> List[PlannedArrival]:
    if not stop.gtfs_stop_id:
        return []
    cache_key = f"{service_date()}|{stop.gtfs_stop_id}|{minutes}|{limit}"
    if cache_key in STOP_ARRIVALS_CACHE:
        return [planned_from_dict(x) for x in STOP_ARRIVALS_CACHE[cache_key]]

    rows: List[Dict[str, Any]] = []
    # User-case endpoint first. It is smaller and intended for stop arrivals.
    data, res = CLIENT.get("/stop_arrivals/list", {
        "gtfs_stop_id": stop.gtfs_stop_id,
        "limit": limit,
    }, retries=1)
    rows = first_list(data) if not res.error else []

    # Fallback to raw GTFS ride stops with a bounded time range.
    if not rows:
        now = now_local()
        data, res = CLIENT.get("/gtfs_ride_stops/list", {
            "gtfs_stop_ids": stop.gtfs_stop_id,
            "arrival_time_from": iso(now - timedelta(minutes=5)),
            "arrival_time_to": iso(now + timedelta(minutes=minutes)),
            "limit": limit,
        }, retries=1)
        rows = first_list(data) if not res.error else []

    arrivals: List[PlannedArrival] = []
    for row in rows:
        p = normalize_planned(row, stop)
        if not p:
            continue
        # Keep rows with missing time for diagnostics, but drop clearly old rows.
        if p.minutes is not None and p.minutes < -3:
            continue
        arrivals.append(p)

    arrivals.sort(key=lambda x: (999999 if x.minutes is None else x.minutes, x.line))
    STOP_ARRIVALS_CACHE[cache_key] = [planned_to_dict(p) for p in arrivals]
    return arrivals


def planned_to_dict(p: PlannedArrival) -> Dict[str, Any]:
    d = asdict(p)
    return d


def planned_from_dict(d: Dict[str, Any]) -> PlannedArrival:
    return PlannedArrival(**d)


def fetch_ride_path(gtfs_ride_id: str) -> List[Dict[str, Any]]:
    gtfs_ride_id = stringify(gtfs_ride_id).strip()
    if not gtfs_ride_id:
        return []
    if gtfs_ride_id in RIDE_PATH_CACHE:
        return RIDE_PATH_CACHE[gtfs_ride_id]
    data, res = CLIENT.get("/gtfs_ride_stops/list", {"gtfs_ride_ids": gtfs_ride_id, "limit": 500}, retries=1)
    rows = first_list(data) if not res.error else []

    def seq(row: Dict[str, Any]) -> int:
        return int(find_first_key(row, ("stop_sequence", "gtfs_ride_stop__stop_sequence", "order")) or 0)

    rows.sort(key=seq)
    RIDE_PATH_CACHE[gtfs_ride_id] = rows
    return rows


def path_point(row: Dict[str, Any]) -> Dict[str, Any]:
    code = stringify(find_first_key(row, ("gtfs_stop__code", "code", "stop_code")))
    name = stringify(find_first_key(row, ("gtfs_stop__name", "name", "stop_name")))
    gtfs_stop_id = stringify(find_first_key(row, ("gtfs_stop_id", "gtfs_stop__id", "id")))
    lat = as_float(find_first_key(row, ("gtfs_stop__lat", "lat")))
    lon = as_float(find_first_key(row, ("gtfs_stop__lon", "lon")))
    seq = int(find_first_key(row, ("stop_sequence", "gtfs_ride_stop__stop_sequence", "order")) or 0)
    arrival = stringify(find_first_key(row, ("arrival_time", "gtfs_ride_stop__arrival_time")))
    return {"code": code, "name": name, "gtfs_stop_id": gtfs_stop_id, "lat": lat, "lon": lon, "seq": seq, "arrival": arrival}


def validate_path(planned: PlannedArrival, dest: StopCandidate) -> PathValidation:
    if not planned.gtfs_ride_id:
        return PathValidation("no_ride_id", False, "No GTFS ride ID available for path validation.", None, None, 0, [])
    rows = fetch_ride_path(planned.gtfs_ride_id)
    pts = [path_point(r) for r in rows]
    preview = pts[:4] + ([{"ellipsis": True, "remaining": max(0, len(pts) - 8)}] if len(pts) > 8 else []) + (pts[-4:] if len(pts) > 4 else [])
    trip_start_raw = stringify(pts[0].get("arrival")) if pts else ""
    if not pts:
        return PathValidation("path_empty", False, "Could not load GTFS ride-stop path.", None, None, 0, preview, trip_start_raw)

    origin_matches = [i for i, p in enumerate(pts) if p.get("code") == planned.origin_stop_code or p.get("gtfs_stop_id") == planned.origin_gtfs_stop_id]
    dest_matches = [i for i, p in enumerate(pts) if p.get("code") == dest.code or p.get("gtfs_stop_id") == dest.gtfs_stop_id]
    origin_index = origin_matches[0] if origin_matches else None
    dest_after = None
    if origin_index is not None:
        for i in dest_matches:
            if i > origin_index:
                dest_after = i
                break

    origin_order = origin_index + 1 if origin_index is not None else None
    dest_order = dest_after + 1 if dest_after is not None else None

    if origin_index is None:
        return PathValidation("origin_missing", False, "Origin stop is not in this ride path.", None, dest_after, len(pts), preview, trip_start_raw, origin_order, dest_order)
    if not dest_matches:
        return PathValidation("destination_missing", False, "Destination stop is not in this ride path.", origin_index, None, len(pts), preview, trip_start_raw, origin_order, dest_order)
    if dest_after is None:
        return PathValidation("destination_before_origin", False, "Destination exists on this ride, but not after origin. Wrong direction likely.", origin_index, dest_matches[0], len(pts), preview, trip_start_raw, origin_order, dest_order)
    return PathValidation("valid", True, "Destination appears after origin on this GTFS ride path.", origin_index, dest_after, len(pts), preview, trip_start_raw, origin_order, dest_order)

def arrival_variant_key(p: PlannedArrival) -> Tuple[str, str, str, str, str, str]:
    return (p.line, p.route_mkt, p.route_direction, p.route_alternative, p.line_ref, p.operator_ref)


def fetch_siri_records_for_stop(stop: StopCandidate, limit: int = SIRI_LIMIT) -> List[Dict[str, Any]]:
    """Fetch SIRI rows for one stop, with a hard performance budget.

    v24 fetched SIRI too early, too broadly, and with the normal long timeout.
    In real testing that caused several 36-second waits before any output.
    v25 keeps this intentionally small. If SIRI is slow or unavailable, route
    validation still returns planned/ghost results quickly.
    """
    if not stop.siri_stop_id:
        return []

    limit = min(max(8, int(limit or SIRI_LIMIT)), SIRI_LIMIT)
    cache_key = f"{stop.siri_stop_id}|{limit}|{int(time.time() // 20)}"
    if cache_key in SIRI_STOP_CACHE:
        return SIRI_STOP_CACHE[cache_key]

    attempts = [
        {"siri_stop_ids": stop.siri_stop_id, "limit": limit},
        # Smaller fallback can succeed when the larger open-ended query times out.
        {"siri_stop_ids": stop.siri_stop_id, "limit": min(12, limit)},
    ]

    all_rows: List[Dict[str, Any]] = []
    for params in attempts:
        data, res = CLIENT.get(
            "/siri_ride_stops/list",
            params,
            retries=0,
            timeout=SIRI_REQUEST_TIMEOUT,
        )
        rows = first_list(data) if not res.error else []
        if rows:
            all_rows = rows
            break

    SIRI_STOP_CACHE[cache_key] = all_rows
    return all_rows


def map_siri_route(route_id: str) -> Dict[str, Any]:
    route_id = stringify(route_id)
    if not route_id:
        return {}
    if route_id in SIRI_ROUTE_CACHE:
        return SIRI_ROUTE_CACHE[route_id]
    data, res = CLIENT.get("/siri_routes/get", {"id": route_id}, retries=0, timeout=SIRI_REQUEST_TIMEOUT)
    obj = data if isinstance(data, dict) else {}
    line_ref = stringify(find_first_key(obj, ("line_ref", "siri_route__line_ref")))
    operator_ref = stringify(find_first_key(obj, ("operator_ref", "siri_route__operator_ref")))
    public_lines: List[str] = []
    if line_ref and operator_ref:
        lookup = lookup_gtfs_public_route(line_ref, operator_ref)
        public_lines = lookup.get("public_lines", [])
    info = {
        "route_id": route_id,
        "line_ref": line_ref,
        "operator_ref": operator_ref,
        "public_lines": public_lines,
        "lookup_error": res.error,
    }
    SIRI_ROUTE_CACHE[route_id] = info
    return info


def lookup_gtfs_public_route(line_ref: str, operator_ref: str) -> Dict[str, Any]:
    key = f"{service_date()}|{line_ref}|{operator_ref}"
    if key in GTFS_ROUTE_LOOKUP_CACHE:
        return GTFS_ROUTE_LOOKUP_CACHE[key]
    data, res = CLIENT.get("/gtfs_routes/list", {
        "line_refs": line_ref,
        "operator_refs": operator_ref,
        "date_from": service_date(),
        "date_to": service_date(),
        "limit": 50,
    }, retries=1)
    rows = first_list(data) if not res.error else []
    if not rows:
        data, res = CLIENT.get("/gtfs_routes/list", {
            "line_refs": line_ref,
            "operator_refs": operator_ref,
            "limit": 50,
        }, retries=1)
        rows = first_list(data) if not res.error else []
    public_lines: List[str] = []
    names: List[str] = []
    for r in rows:
        short = stringify(find_first_key(r, ("route_short_name", "gtfs_route__route_short_name")))
        long_name = stringify(find_first_key(r, ("route_long_name", "gtfs_route__route_long_name")))
        if short and short not in public_lines:
            public_lines.append(short)
        if long_name and long_name not in names:
            names.append(long_name)
    info = {"public_lines": public_lines, "route_names": names[:5], "row_count": len(rows), "error": res.error}
    GTFS_ROUTE_LOOKUP_CACHE[key] = info
    return info


def normalize_siri(row: Dict[str, Any], enrich: bool = True) -> Dict[str, Any]:
    route_id = stringify(find_first_key(row, ("siri_ride__siri_route_id", "siri_route_id", "siri_route__id")))
    route_info = map_siri_route(route_id) if enrich and route_id else {}
    public_lines: List[str] = []
    direct = stringify(find_first_key(row, ("gtfs_route__route_short_name", "route_short_name", "published_line_name", "line_number")))
    if direct:
        public_lines.append(direct)
    for x in route_info.get("public_lines", []) or []:
        if x and x not in public_lines:
            public_lines.append(x)
    vehicle = stringify(find_first_key(row, ("siri_ride__vehicle_ref", "vehicle_ref")))
    journey = stringify(find_first_key(row, ("siri_ride__journey_ref", "journey_ref")))
    scheduled = stringify(find_first_key(row, ("siri_ride__scheduled_start_time", "scheduled_start_time")))
    return {
        "line": "/".join(public_lines) if public_lines else (f"SIRI:{route_id}" if route_id else "SIRI:?"),
        "possible_lines": public_lines,
        "public_line_found": bool(public_lines),
        "vehicle_ref": vehicle,
        "journey_ref": journey,
        "siri_route_id": route_id,
        "line_ref": route_info.get("line_ref", ""),
        "operator_ref": route_info.get("operator_ref", ""),
        "scheduled_start_raw": scheduled,
        "scheduled_start_time": fmt_time(scheduled),
        "minutes_from_start": minutes_until(scheduled),
        "stop_order": find_first_key(row, ("order", "siri_ride_stop__order")),
        "siri_stop_code": stringify(find_first_key(row, ("siri_stop__code", "stop_code", "code"))),
        "raw_preview": {k: row.get(k) for k in list(row.keys())[:14]},
    }


def strict_observation_rows(planned: PlannedArrival, validation: PathValidation,
                            rows: List[Dict[str, Any]], reference_time: datetime,
                            max_age_seconds: int = 120) -> List[Dict[str, Any]]:
    """Offline candidate: require explicit linked vehicle observations.
    Stop/ride relation alone is not a location observation. Unbound or incomplete
    source records remain planned-only; supported upstream retrieval is separate.
    """
    if not validation.valid or not planned.gtfs_ride_id or len(rows)>SIRI_LIMIT:
        return []
    if type(max_age_seconds) is not int or max_age_seconds<0 or reference_time.tzinfo is None:
        return []
    def stamp(value):
        if not isinstance(value,str):
            return None
        try:
            dt=datetime.fromisoformat(value.replace("Z","+00:00"))
            return dt if dt.tzinfo is not None else None
        except (ValueError,TypeError,OverflowError):
            return None
    links={}
    for row in rows:
        sid=stringify(row.get("siri_ride__id"))
        if sid:
            links.setdefault(sid,set()).add(stringify(row.get("siri_ride__gtfs_ride_id")))
    accepted=[]
    for row in rows:
        sid=stringify(row.get("siri_ride__id"))
        if not sid or links.get(sid)!={planned.gtfs_ride_id}:
            continue
        if stringify(row.get("siri_ride__gtfs_ride_id"))!=planned.gtfs_ride_id:
            continue
        if row.get("predeparture") is not False:
            continue
        observed=stamp(row.get("recorded_at_time"))
        start=stamp(row.get("siri_ride__scheduled_start_time"))
        if observed is None or start is None or observed<start:
            continue
        if 0 <= (reference_time-observed).total_seconds() <= max_age_seconds:
            accepted.append(row)
    return accepted


def siri_matches_for_planned(planned: PlannedArrival, validation: PathValidation, siri_records: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """Attach SIRI only after the GTFS route candidate is already valid.

    v25 was too permissive: it treated a same public line / line_ref / operator_ref
    as verified live evidence, even when the SIRI row was from an older trip. v26
    requires temporal identity around the GTFS trip start, or a strong journey-ref
    relationship, plus a reasonable stop-order match when available.
    """
    siri_records = strict_observation_rows(planned, validation, siri_records, now_local())
    matches: List[Tuple[int, Dict[str, Any]]] = []
    # Prefer the route path's first stop time. This is the GTFS trip start and is
    # much better for SIRI matching than arrival time at the user's stop.
    p_start = parse_dt(validation.trip_start_raw)
    if not p_start:
        p_start = parse_dt(planned.raw.get("gtfs_ride__start_time") or planned.raw.get("planned_start_time") or planned.arrival_raw)

    mapped_route_ids: set[str] = set()

    for row in siri_records[:SIRI_LIMIT]:
        route_id = stringify(find_first_key(row, ("siri_ride__siri_route_id", "siri_route_id", "siri_route__id")))
        direct = stringify(find_first_key(row, ("gtfs_route__route_short_name", "route_short_name", "published_line_name", "line_number")))

        raw_s_start = find_first_key(row, ("siri_ride__scheduled_start_time", "scheduled_start_time"))
        s_start_probe = parse_dt(raw_s_start)

        # If both trip-start times exist and they are very far apart, this is almost
        # certainly an older/later bus on the same line, not this planned departure.
        if p_start and s_start_probe:
            diff_probe = abs((s_start_probe - p_start).total_seconds()) / 60
            if diff_probe > 150:
                continue
        else:
            diff_probe = None

        should_enrich = bool(direct) or route_id in SIRI_ROUTE_CACHE or len(mapped_route_ids) < MAX_SIRI_ROUTE_MAPPINGS
        if should_enrich and route_id:
            mapped_route_ids.add(route_id)
        s = normalize_siri(row, enrich=should_enrich)

        possible_lines = s.get("possible_lines") or []
        line_ok = bool(planned.line and planned.line in possible_lines)
        ref_ok = bool(planned.line_ref and planned.line_ref == stringify(s.get("line_ref")) and planned.operator_ref and planned.operator_ref == stringify(s.get("operator_ref")))

        pj = planned.journey_ref
        sj = stringify(s.get("journey_ref"))
        strong_journey = False
        weak_journey = False
        if pj and sj and (pj in sj or sj in pj):
            strong_journey = True
        elif pj and sj:
            pnums = set(re.findall(r"\d{5,}", pj))
            snums = set(re.findall(r"\d{5,}", sj))
            if pnums & snums:
                weak_journey = True

        s_start = parse_dt(s.get("scheduled_start_raw"))
        time_diff_min: Optional[int] = None
        temporal_ok = False
        if p_start and s_start:
            time_diff_min = int(abs((s_start - p_start).total_seconds()) / 60)
            temporal_ok = time_diff_min <= SIRI_TRIP_START_TOLERANCE_MIN

        order_ok = True
        order_diff: Optional[int] = None
        siri_order_raw = s.get("stop_order")
        try:
            siri_order = int(siri_order_raw) if siri_order_raw not in (None, "") else None
        except Exception:
            siri_order = None
        if siri_order is not None and validation.origin_order is not None:
            order_diff = abs(siri_order - validation.origin_order)
            order_ok = order_diff <= SIRI_STOP_ORDER_TOLERANCE

        # Verification gate. Same line/ref is useful but not enough. We need the
        # specific trip identity: time near the GTFS trip start, or very strong
        # journey-ref evidence, and the SIRI stop order should fit the GTFS path.
        identity_ok = (temporal_ok or strong_journey or (weak_journey and time_diff_min is not None and time_diff_min <= 45))
        if not (line_ok or ref_ok):
            continue
        if not identity_ok:
            continue
        if not order_ok:
            continue

        score = 0
        if line_ok:
            score += 45
        if ref_ok:
            score += 30
        if temporal_ok:
            score += 28
        elif strong_journey:
            score += 25
        elif weak_journey:
            score += 12
        if order_ok and siri_order is not None:
            score += 10
        if s.get("vehicle_ref"):
            score += 8

        if score >= 65:
            ss = dict(s)
            ss["match_score"] = score
            ss["match_reason"] = {
                "line_ok": line_ok,
                "ref_ok": ref_ok,
                "temporal_ok": temporal_ok,
                "time_diff_min": time_diff_min,
                "strong_journey": strong_journey,
                "weak_journey": weak_journey,
                "order_ok": order_ok,
                "order_diff": order_diff,
                "gtfs_trip_start": validation.trip_start_raw,
            }
            matches.append((score, ss))

    # Prefer closest trip-time identity first, then score.
    def _sort_key(item: Tuple[int, Dict[str, Any]]) -> Tuple[int, int]:
        score, obj = item
        td = obj.get("match_reason", {}).get("time_diff_min")
        return (td if isinstance(td, int) else 9999, -score)

    matches.sort(key=_sort_key)
    return [m for _, m in matches[:3]]

def route_score(origin: StopCandidate, dest: StopCandidate, planned: PlannedArrival, validation: PathValidation, siri: List[Dict[str, Any]]) -> Tuple[int, str, str, List[str]]:
    warnings: List[str] = []
    score = 0
    if validation.valid:
        score += 55
    else:
        warnings.append(validation.reason)
    if siri:
        score += 30
    else:
        warnings.append("No matching SIRI/live proof yet.")
    if origin.distance_m is not None:
        if origin.distance_m <= 150:
            score += 8
        elif origin.distance_m <= 350:
            score += 4
        else:
            warnings.append(f"Origin walk is {origin.distance_m}m.")
    if dest.distance_m is not None:
        if dest.distance_m <= 250:
            score += 5
        elif dest.distance_m <= 650:
            score += 2
        else:
            warnings.append(f"Destination walk is {dest.distance_m}m.")
    if planned.minutes is not None:
        if planned.minutes < 0:
            warnings.append("Scheduled time may have already passed.")
        elif planned.minutes <= 3 and not siri:
            warnings.append("Very soon but no live proof; do not run based only on schedule.")
            score -= 10
        elif planned.minutes <= 12:
            score += 7
        elif planned.minutes <= 30:
            score += 4
    if validation.valid and siri:
        status = "verified_live"
        recommendation = "Fresh ride observation only; not an arrival prediction"
    elif validation.valid:
        status = "planned_ghost"
        recommendation = "Planned route only - lower confidence"
    else:
        status = "rejected"
        recommendation = "Do not use as main route result"
    return max(0, min(100, score)), status, recommendation, warnings


ARCHIVE_FEED_SHA256 = "5f850305d222140a8fee58078b07ecc7f92d06ba64d073b6722fbeb457f524a0"
ARCHIVE_FEED_MAX_BYTES = 65536


def archive_feed_decode(raw: bytes, expected_sha: str) -> Optional[List[Dict[str, Any]]]:
    """Read only pre-approved byte-pinned local public summary records."""
    if len(raw) > ARCHIVE_FEED_MAX_BYTES or hashlib.sha256(raw).hexdigest() != expected_sha:
        return None
    def unique(pairs):
        out = {}
        for k, v in pairs:
            if k in out:
                raise ValueError("duplicate key")
            out[k] = v
        return out
    try:
        obj = json.loads(raw, object_pairs_hook=unique, parse_constant=lambda _: (_ for _ in ()).throw(ValueError("nonfinite")))
        if not isinstance(obj, dict) or set(obj) != {"schema", "records"} or type(obj["schema"]) is not int or obj["schema"] != 1:
            return None
        records = obj["records"]
        if not isinstance(records, list) or len(records) > 40:
            return None
        seen = set()
        for r in records:
            if not isinstance(r, dict) or set(r) != {"evidence","local_date","origin_code","destination_code","route","operator_ref","line_ref","direction","scheduled_seconds","first_motion","near_terminal_observed","progress_span_seconds","distance_to_terminal_m","second_sample","second_raw_records","second_location_groups","actual_arrival","passenger_duration","passenger_wait","headway","live_eta","source_links","endpoints"}:
                return None
            if r["evidence"] != "ARCHIVED_PROGRESS_ONLY" or any(r[k] is not None for k in ("actual_arrival","passenger_duration","passenger_wait","headway","live_eta")):
                return None
            if any(not isinstance(r[k], str) or not re.fullmatch(r"[0-9]{1,12}", r[k]) for k in ("origin_code","destination_code","route","operator_ref","line_ref","direction")) or r["origin_code"] == r["destination_code"]:
                return None
            day = datetime.strptime(r["local_date"], "%Y-%m-%d").date()
            if day.isoformat() != r["local_date"]:
                return None
            t0 = datetime.strptime(r["first_motion"], "%H:%M:%S")
            t1 = datetime.strptime(r["near_terminal_observed"], "%H:%M:%S")
            if t0.strftime("%H:%M:%S") != r["first_motion"] or t1.strftime("%H:%M:%S") != r["near_terminal_observed"]:
                return None
            if any(type(r[k]) is not int or not 0 < r[k] <= 86400 for k in ("scheduled_seconds","progress_span_seconds","distance_to_terminal_m")) or (t1-t0).total_seconds() != r["progress_span_seconds"]:
                return None
            if r["second_sample"] not in (None,"NO_PROGRESS_EVIDENCE"):
                return None
            if r["second_sample"] is None:
                if r["second_raw_records"] is not None or r["second_location_groups"] is not None:return None
            else:
                if any(type(r[k]) is not int or not 0 < r[k] <= 10000 for k in ("second_raw_records","second_location_groups")) or r["second_location_groups"] > r["second_raw_records"]:return None
            links = r["source_links"]
            # Each declared sample needs its own ordered telemetry + timetable references.
            # This validates reference structure, not the factual accuracy of the sources.
            expected_pairs = 1 if r["second_sample"] is None else 2
            if not isinstance(links, list) or len(links) != 2 * expected_pairs:
                return None
            ids_by_kind = (set(), set())
            for i, link in enumerate(links):
                kind = i % 2
                path, param = (("siri_vehicle_locations", "siri_rides__ids"),
                               ("gtfs_ride_stops", "gtfs_ride_ids"))[kind]
                match = re.fullmatch(
                    rf"https://open-bus-stride-api\.hasadna\.org\.il/{path}/list\?{param}=([1-9][0-9]{{0,19}})&limit=[1-9][0-9]{{0,4}}",
                    link) if isinstance(link, str) else None
                if match is None or match.group(1) in ids_by_kind[kind]:
                    return None
                ids_by_kind[kind].add(match.group(1))
            es=r["endpoints"]
            if not isinstance(es,list) or len(es)!=2:return None
            for i,e in enumerate(es):
                if not isinstance(e,dict) or set(e)!={"code","city","lat","lon"} or e["code"]!=r[("origin_code","destination_code")[i]] or not isinstance(e["city"],str) or not e["city"] or len(e["city"])>80:return None
                if any(type(e[k]) not in (int,float) or not math.isfinite(e[k]) or abs(e[k])>bound for k,bound in (("lat",90),("lon",180))):return None
            key=tuple(r[k] for k in ("local_date","operator_ref","line_ref","direction","origin_code","destination_code"))
            if key in seen:return None
            seen.add(key)
        return records
    except (ValueError,TypeError,KeyError,OverflowError,RecursionError):
        return None


def archived_progress(origin: StopCandidate, destination: StopCandidate) -> Optional[Dict[str, Any]]:
    try:
        with (Path(__file__).resolve().parent / "archive-progress-feed.json").open("rb") as f:
            raw = f.read(ARCHIVE_FEED_MAX_BYTES+1)
    except OSError:
        return None
    records=archive_feed_decode(raw,ARCHIVE_FEED_SHA256)
    if records is None:
        return None
    candidates=[]
    for r in records:
        match=True
        for stop,e in zip((origin,destination),r["endpoints"]):
            if (stop.code!=e["code"] or stop.city!=e["city"] or not stop.gtfs_stop_id or
                type(stop.lat) not in (int,float) or type(stop.lon) not in (int,float) or
                not math.isfinite(stop.lat) or not math.isfinite(stop.lon) or abs(stop.lat)>90 or abs(stop.lon)>180 or
                haversine_m(stop.lat,stop.lon,e["lat"],e["lon"])>25):
                match=False
                break
        if match:candidates.append(r)
    # Multiple route or day examples cannot be mixed or silently preferred.
    if len(candidates)!=1:
        return None
    out={k:v for k,v in candidates[0].items() if k!="endpoints"}
    # Bind displayed fields as one response, independently of the archive hash.
    out["display_binding"] = json.dumps([out[k] for k in ("local_date","route","operator_ref","line_ref","direction","origin_code","destination_code","scheduled_seconds","first_motion","near_terminal_observed","progress_span_seconds","distance_to_terminal_m","second_sample","second_raw_records","second_location_groups")],separators=(",",":"))
    return out


# Preserve the previously tested entry point for the old archive tests.
archived_509_progress = archived_progress


def historical_route_reference(origin: StopCandidate, destination: StopCandidate) -> Optional[Dict[str, Any]]:
    # A separate fixed historical route reference, not confirmation of any current bus.
    if (origin.code, destination.code) != ("1094", "3144") or not origin.gtfs_stop_id or not destination.gtfs_stop_id:
        return None
    return historical_prior.prior(1, 15)


def verify_route(params: Dict[str, Any]) -> Dict[str, Any]:
    CLIENT.reset_log()
    started = time.monotonic()
    origin_code = stringify(params.get("origin_code") or DEFAULT_ORIGIN_CODE).strip()
    dest_code = stringify(params.get("dest_code") or DEFAULT_DEST_CODE).strip()
    city = stringify(params.get("city") or DEFAULT_CITY).strip() or DEFAULT_CITY
    source_radius_m = int(params.get("source_radius_m") or DEFAULT_SOURCE_RADIUS_M)
    dest_radius_m = int(params.get("dest_radius_m") or DEFAULT_DEST_RADIUS_M)
    minutes = int(params.get("minutes") or DEFAULT_MINUTES)
    limit = int(params.get("limit") or DEFAULT_LIMIT)
    include_nearby = stringify(params.get("include_nearby") or "1") != "0"

    if not re.fullmatch(r"[0-9]{1,12}", origin_code) or not re.fullmatch(r"[0-9]{1,12}", dest_code) or origin_code == dest_code:
        raise ValueError("Enter two distinct numeric public stop codes")

    origin_exact = discover_stop(origin_code)
    dest_exact = discover_stop(dest_code)
    origin_candidates = [origin_exact]
    dest_candidates = [dest_exact]
    if include_nearby:
        origin_candidates = nearby_stops(origin_exact, city, source_radius_m, MAX_NEARBY_STOPS_PER_SIDE, "origin")
        dest_candidates = nearby_stops(dest_exact, city, dest_radius_m, MAX_NEARBY_STOPS_PER_SIDE, "destination")
    origin_candidates = [s for s in origin_candidates if s.gtfs_stop_id]
    dest_candidates = [s for s in dest_candidates if s.gtfs_stop_id]

    # Fetch planned arrivals for bounded nearby candidate sets.
    origin_arrivals_by_stop: Dict[str, List[PlannedArrival]] = {}
    dest_lines_by_stop: Dict[str, set] = {}
    dest_arrivals_by_stop: Dict[str, List[PlannedArrival]] = {}

    for stop in origin_candidates[:MAX_ORIGIN_ARRIVAL_FETCHES]:
        origin_arrivals_by_stop[stop.code] = fetch_planned_arrivals_for_stop(stop, minutes, limit)

    for stop in dest_candidates[:MAX_DEST_ARRIVAL_FETCHES]:
        arrs = fetch_planned_arrivals_for_stop(stop, max(minutes + 90, 150), max(limit, 100))
        dest_arrivals_by_stop[stop.code] = arrs
        dest_lines_by_stop[stop.code] = {a.line for a in arrs if a.line}

    # v25 performance rule: do NOT fetch SIRI before route validation.
    # First prove route candidates with GTFS path/order. Then fetch a small amount of
    # SIRI only for origin stops that are actually used by valid candidates.
    siri_raw: List[Dict[str, Any]] = []
    siri_by_stop: Dict[str, List[Dict[str, Any]]] = {}
    siri_fetch_stops: List[StopCandidate] = []

    candidates: List[RouteCandidate] = []
    rejected: List[Dict[str, Any]] = []
    path_fetch_count = 0
    seen_route_keys = set()
    validation_by_variant: Dict[Tuple[str, str, str, str, str, str, str, str], PathValidation] = {}

    for origin in origin_candidates[:MAX_ORIGIN_ARRIVAL_FETCHES]:
        origin_arrivals = origin_arrivals_by_stop.get(origin.code, [])
        if not origin_arrivals:
            continue
        for dest in dest_candidates[:MAX_DEST_ARRIVAL_FETCHES]:
            dest_lines = dest_lines_by_stop.get(dest.code, set())
            if not dest_lines:
                continue
            common_lines = {a.line for a in origin_arrivals if a.line in dest_lines}
            if not common_lines:
                continue
            for arrival in origin_arrivals:
                if arrival.line not in common_lines:
                    continue
                # Reduce duplicate validation work: one row per ride, but keep multiple times if valid.
                if path_fetch_count >= MAX_PATH_FETCHES:
                    break
                key = (origin.code, dest.code, arrival.gtfs_ride_id or arrival.journey_ref, arrival.line, arrival.arrival_raw)
                if key in seen_route_keys:
                    continue
                seen_route_keys.add(key)
                variant_key = (
                    origin.code,
                    dest.code,
                    arrival.line,
                    arrival.line_ref,
                    arrival.operator_ref,
                    arrival.route_mkt,
                    arrival.route_direction,
                    arrival.route_alternative,
                )
                if variant_key in validation_by_variant:
                    validation = validation_by_variant[variant_key]
                else:
                    validation = validate_path(arrival, dest)
                    validation_by_variant[variant_key] = validation
                    path_fetch_count += 1

                # SIRI is attached after route validation is complete. Keep candidates
                # route-safe first; live evidence is a second pass.
                siri_matches: List[Dict[str, Any]] = []
                score, status, rec, warnings = route_score(origin, dest, arrival, validation, siri_matches)
                if validation.valid:
                    candidates.append(RouteCandidate(status, arrival.line, score, rec, origin, dest, arrival, validation, siri_matches, warnings))
                else:
                    rejected.append({
                        "line": arrival.line,
                        "time": arrival.arrival_time,
                        "origin": asdict(origin),
                        "destination": asdict(dest),
                        "state": validation.state,
                        "reason": validation.reason,
                        "planned": planned_public(arrival),
                    })
            if path_fetch_count >= MAX_PATH_FETCHES:
                break
        if path_fetch_count >= MAX_PATH_FETCHES:
            break

    # Deduplicate candidates: keep the best for same line + ride + origin/dest.
    candidates.sort(key=lambda c: (-c.confidence, 999999 if c.planned.minutes is None else c.planned.minutes, c.origin_stop.distance_m or 0, c.destination_stop.distance_m or 0))
    best_candidates: List[RouteCandidate] = []
    seen = set()
    for c in candidates:
        k = (c.line, c.planned.gtfs_ride_id, c.origin_stop.code, c.destination_stop.code)
        if k in seen:
            continue
        seen.add(k)
        best_candidates.append(c)

    # Fetch and attach SIRI after valid route candidates are known.
    # Exact origin first, then route-used origin stops by walking distance.
    route_origin_stops: Dict[str, StopCandidate] = {}
    for c in best_candidates:
        if c.origin_stop.code and c.origin_stop.code not in route_origin_stops:
            route_origin_stops[c.origin_stop.code] = c.origin_stop

    ordered_siri_stops: List[StopCandidate] = []
    if origin_exact.siri_stop_id:
        ordered_siri_stops.append(origin_exact)

    for stop in sorted(route_origin_stops.values(), key=lambda s: 999999 if s.distance_m is None else s.distance_m):
        if not stop.siri_stop_id and stop.code:
            # Discover only for route-used stops, not every nearby candidate.
            s2 = discover_stop(stop.code)
            stop.siri_stop_id = s2.siri_stop_id
        if stop.siri_stop_id and stop.code not in {s.code for s in ordered_siri_stops}:
            ordered_siri_stops.append(stop)

    for stop in ordered_siri_stops[:MAX_SIRI_STOP_FETCHES]:
        rows = fetch_siri_records_for_stop(stop, limit=SIRI_LIMIT) if stop.siri_stop_id else []
        siri_fetch_stops.append(stop)
        siri_by_stop[stop.code] = rows
        siri_raw.extend(rows)

    rescored_candidates: List[RouteCandidate] = []
    for c in best_candidates:
        siri_matches = siri_matches_for_planned(c.planned, c.validation, siri_by_stop.get(c.origin_stop.code, [])) if c.validation.valid else []
        score, status, rec, warnings = route_score(c.origin_stop, c.destination_stop, c.planned, c.validation, siri_matches)
        rescored_candidates.append(RouteCandidate(status, c.line, score, rec, c.origin_stop, c.destination_stop, c.planned, c.validation, siri_matches, warnings))

    rescored_candidates.sort(key=lambda c: (-c.confidence, 999999 if c.planned.minutes is None else c.planned.minutes, c.origin_stop.distance_m or 0, c.destination_stop.distance_m or 0))
    best_candidates = rescored_candidates

    verified = [c for c in best_candidates if c.status == "verified_live"]
    planned_ghost = [c for c in best_candidates if c.status == "planned_ghost"]

    # SIRI-only section: live-ish evidence seen at origin candidates that did not match any route-safe result.
    matched_vehicle_refs = {m.get("vehicle_ref") for c in best_candidates for m in c.siri_matches if m.get("vehicle_ref")}
    unverified_siri: List[Dict[str, Any]] = []
    for raw in siri_raw[:120]:
        # Keep SIRI-only evidence cheap. Do not route-map every nearby SIRI row just
        # to display it in the unverified section. The main recommendation layer
        # performs bounded enrichment only after a route candidate is valid.
        s = normalize_siri(raw, enrich=False)
        if s.get("vehicle_ref") and s.get("vehicle_ref") in matched_vehicle_refs:
            continue
        # Keep compact: this is evidence, not recommendation.
        unverified_siri.append(s)
    unverified_siri = dedupe_by(unverified_siri, lambda s: (s.get("vehicle_ref"), s.get("siri_route_id")))[:25]

    # Correction suggestions: only from validated candidates where selected exact stop was not used.
    corrections = []
    for c in best_candidates[:12]:
        changed_origin = c.origin_stop.code != origin_exact.code
        changed_dest = c.destination_stop.code != dest_exact.code
        if changed_origin or changed_dest:
            corrections.append({
                "line": c.line,
                "confidence": c.confidence,
                "reason": correction_reason(c, origin_exact, dest_exact),
                "use_origin_code": c.origin_stop.code,
                "use_dest_code": c.destination_stop.code,
                "origin": asdict(c.origin_stop),
                "destination": asdict(c.destination_stop),
            })

    elapsed = int((time.monotonic() - started) * 1000)
    origin_lines = sorted({a.line for arrs in origin_arrivals_by_stop.values() for a in arrs})
    dest_lines = sorted({a.line for arrs in dest_arrivals_by_stop.values() for a in arrs})
    common_any = sorted(set(origin_lines) & set(dest_lines), key=lambda x: (len(x), x))

    message = ""
    if verified:
        message = f"Found {len(verified)} route candidates with fresh linked observations (not arrival predictions)."
    elif planned_ghost:
        message = f"Found {len(planned_ghost)} valid planned route candidates, but no matched SIRI proof yet."
    elif common_any:
        message = "Common line numbers exist nearby, but no route path was validated in the correct direction."
    else:
        message = "No route-safe direct candidates found in this bounded search. Check corrections / widen radii."

    return {
        "ok": True,
        "app": APP_NAME,
        "message": message,
        "elapsed_ms": elapsed,
        "query": {
            "origin_code": origin_code,
            "dest_code": dest_code,
            "city": city,
            "source_radius_m": source_radius_m,
            "dest_radius_m": dest_radius_m,
            "minutes": minutes,
            "limit": limit,
            "include_nearby": include_nearby,
        },
        "stops": {
            "origin_exact": asdict(origin_exact),
            "dest_exact": asdict(dest_exact),
            "origin_candidates": [asdict(s) for s in origin_candidates],
            "dest_candidates": [asdict(s) for s in dest_candidates],
        },
        "line_sets": {
            "origin_lines": origin_lines,
            "destination_lines": dest_lines,
            "common_lines_nearby": common_any,
        },
        "archived_progress_observations": archived_progress(origin_exact, dest_exact),
        "historical_route_reference": historical_route_reference(origin_exact, dest_exact),
        "recommended_verified": [candidate_public(c) for c in verified[:20]],
        "planned_ghost": [candidate_public(c) for c in planned_ghost[:25]],
        "unverified_siri_nearby": unverified_siri,
        "corrections": corrections[:10],
        "rejected_path_checks": rejected[:40],
        "debug": {
            "origin_arrivals_by_stop": {k: len(v) for k, v in origin_arrivals_by_stop.items()},
            "dest_arrivals_by_stop": {k: len(v) for k, v in dest_arrivals_by_stop.items()},
            "path_fetch_count": path_fetch_count,
            "validation_variant_count": len(validation_by_variant),
            "siri_fetch_stops": [asdict(s) for s in siri_fetch_stops],
            "siri_rows_by_stop": {k: len(v) for k, v in siri_by_stop.items()},
            "api_calls": [asdict(r) for r in CLIENT.results],
            "cache_sizes": {
                "stops": len(STOP_DISCOVERY_CACHE),
                "city_stops": len(CITY_STOPS_CACHE),
                "arrivals": len(STOP_ARRIVALS_CACHE),
                "ride_paths": len(RIDE_PATH_CACHE),
                "validation_variants": len(VALIDATION_VARIANT_CACHE),
                "siri_routes": len(SIRI_ROUTE_CACHE),
            },
        },
    }


def planned_public(p: PlannedArrival) -> Dict[str, Any]:
    return {
        "line": p.line,
        "arrival_time": p.arrival_time,
        "minutes": p.minutes,
        "route_long_name": p.route_long_name,
        "agency": p.agency,
        "gtfs_ride_id": p.gtfs_ride_id,
        "journey_ref": p.journey_ref,
        "line_ref": p.line_ref,
        "operator_ref": p.operator_ref,
        "route_mkt": p.route_mkt,
        "route_direction": p.route_direction,
        "route_alternative": p.route_alternative,
    }


def candidate_public(c: RouteCandidate) -> Dict[str, Any]:
    return {
        "status": c.status,
        "line": c.line,
        "confidence": c.confidence,
        "recommendation": c.recommendation,
        "origin_stop": asdict(c.origin_stop),
        "destination_stop": asdict(c.destination_stop),
        "planned": planned_public(c.planned),
        "validation": asdict(c.validation),
        "siri_matches": c.siri_matches,
        "warnings": c.warnings,
    }


def correction_reason(c: RouteCandidate, exact_o: StopCandidate, exact_d: StopCandidate) -> str:
    parts = []
    if c.origin_stop.code != exact_o.code:
        parts.append(f"Use origin stop {c.origin_stop.code} instead of {exact_o.code}")
    if c.destination_stop.code != exact_d.code:
        parts.append(f"use destination stop {c.destination_stop.code} instead of {exact_d.code}")
    parts.append("because this pair validates destination-after-origin on the GTFS ride path")
    return "; ".join(parts)


HTML = r"""<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Should I Run? Route Verifier Core v26</title>
<style>
:root { --bg:#f8fafc; --card:#fff; --text:#0f172a; --muted:#64748b; --line:#e2e8f0; --ok:#047857; --warn:#b45309; --bad:#b91c1c; --blue:#1d4ed8; }
* { box-sizing:border-box; }
body { margin:0; font-family:system-ui,-apple-system,Segoe UI,Arial,sans-serif; background:var(--bg); color:var(--text); }
header { padding:16px 18px; background:#fff; border-bottom:1px solid var(--line); position:sticky; top:0; z-index:2; }
h1 { margin:0; font-size:22px; }
.sub { color:var(--muted); font-size:13px; margin-top:4px; }
main { max-width:1180px; margin:0 auto; padding:16px; }
.card { background:var(--card); border:1px solid var(--line); border-radius:16px; padding:14px; margin-bottom:14px; box-shadow:0 1px 2px rgba(0,0,0,.04); }
.grid { display:grid; grid-template-columns:repeat(6,minmax(0,1fr)); gap:10px; align-items:end; }
label { display:block; font-size:12px; color:var(--muted); margin-bottom:4px; }
input, select { width:100%; padding:9px 10px; border:1px solid #cbd5e1; border-radius:10px; font-size:14px; background:#fff; }
button { border:0; border-radius:999px; padding:10px 16px; background:#0f766e; color:white; font-weight:700; cursor:pointer; }
button.secondary { background:#334155; }
button.small { padding:6px 10px; font-size:12px; }
button:disabled { opacity:.6; cursor:not-allowed; }
.row { display:flex; gap:10px; align-items:center; flex-wrap:wrap; }
.pill { display:inline-flex; align-items:center; gap:5px; padding:4px 9px; border-radius:999px; background:#eef2ff; color:#3730a3; font-size:12px; font-weight:650; }
.pill.ok { background:#ecfdf5; color:var(--ok); }
.pill.warn { background:#fffbeb; color:var(--warn); }
.pill.bad { background:#fef2f2; color:var(--bad); }
.section-title { display:flex; justify-content:space-between; align-items:center; margin:16px 0 8px; }
h2 { margin:0; font-size:18px; }
h3 { margin:0 0 8px; font-size:16px; }
.result { border:1px solid var(--line); border-radius:14px; padding:12px; margin:8px 0; background:#fff; }
.result.verified { border-left:6px solid var(--ok); }
.result.ghost { border-left:6px solid var(--warn); }
.result.siri { border-left:6px solid var(--blue); }
.result.reject { border-left:6px solid var(--bad); }
.bigline { font-size:24px; font-weight:800; min-width:60px; }
.muted { color:var(--muted); }
.warntext { color:var(--warn); }
.badtext { color:var(--bad); }
pre { white-space:pre-wrap; word-break:break-word; background:#0f172a; color:#e2e8f0; padding:12px; border-radius:14px; max-height:360px; overflow:auto; font-size:12px; }
details { margin-top:8px; }
summary { cursor:pointer; color:#334155; font-weight:650; }
.cols { display:grid; grid-template-columns:1fr 1fr; gap:12px; }
ul.compact { margin:6px 0; padding-left:18px; }
@media (max-width:900px) { .grid { grid-template-columns:1fr 1fr; } .cols { grid-template-columns:1fr; } }
@media (max-width:520px) { .grid { grid-template-columns:1fr; } }
</style>
</head>
<body>
<header>
  <h1>Should I Run? - Route Verifier Core v26</h1>
  <div class="sub">First prove the bus route. Then attach SIRI/live evidence. SIRI-only stays separate.</div>
</header>
<main>
  <section class="card">
    <div class="grid">
      <div><label>From stop code</label><input id="origin" placeholder="Enter public stop code" value=""></div>
      <div><label>To stop code</label><input id="dest" placeholder="Enter public stop code" value=""></div>
      <div><label>City</label><input id="city" value="ירושלים"></div>
      <div><label>Source radius m</label><input id="orad" type="number" value="350"></div>
      <div><label>Dest radius m</label><input id="drad" type="number" value="650"></div>
      <div><button id="verifyBtn" onclick="verify()">Verify route</button></div>
      <div><label>Minutes</label><input id="minutes" type="number" value="90"></div>
      <div><label>Limit</label><input id="limit" type="number" value="80"></div>
      <div><label>Nearby stops</label><select id="nearby"><option value="1">include nearby</option><option value="0">exact only</option></select></div>
      <div><button class="secondary" onclick="swapStops()">Swap</button></div>
    </div>
    <p class="muted">This version is intentionally diagnostic. It should not show irrelevant buses in the main result.</p>
  </section>

  <section id="status" class="card">Ready.</section>
  <section id="summary"></section>
  <section id="historical" class="card" aria-live="polite">Historical observations not collected yet.</section>
  <section id="historicalRouteReference" class="card" aria-live="polite">Historical whole-route reference not available for this selection.</section>
  <section id="archivedProgress" class="card" aria-live="polite">Archived progress evidence not available for this selection.</section>
  <section id="results"></section>
  <section class="card"><details><summary>Raw JSON / diagnostics</summary><pre id="raw">No data yet.</pre></details></section>
</main>
<script>
let lastData = null;
function qs(id){ return document.getElementById(id); }
function esc(s){ return String(s ?? '').replace(/[&<>"']/g, c => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c])); }
function swapStops(){ const o=qs('origin').value; qs('origin').value=qs('dest').value; qs('dest').value=o; clearArchivedProgress(); clearHistorical(); clearHistoricalRouteReference(); }
async function verify(){
  const btn = qs('verifyBtn'); btn.disabled = true;
  qs('status').innerHTML = '<span class="pill warn">Loading</span> verifying route candidates...';
  qs('results').innerHTML = '';
  clearHistorical();
  clearArchivedProgress();
  clearHistoricalRouteReference();
  const params = new URLSearchParams({
    origin_code: qs('origin').value.trim(),
    dest_code: qs('dest').value.trim(),
    city: qs('city').value.trim(),
    source_radius_m: qs('orad').value,
    dest_radius_m: qs('drad').value,
    minutes: qs('minutes').value,
    limit: qs('limit').value,
    include_nearby: qs('nearby').value
  });
  try {
    const res = await fetch('/api/verify?' + params.toString());
    const data = await res.json();
    lastData = data;
    render(data);
  } catch(e) {
    qs('status').innerHTML = '<span class="pill bad">Error</span> ' + esc(e);
  } finally { btn.disabled = false; }
}
function render(data){
  qs('raw').textContent = JSON.stringify(data, null, 2);
  const cls = data.recommended_verified?.length ? 'ok' : (data.planned_ghost?.length ? 'warn' : 'bad');
  qs('status').innerHTML = `<span class="pill ${cls}">${esc(data.elapsed_ms)} ms</span> ${esc(data.message)}`;
  renderSummary(data);
  renderHistorical(data);
  renderArchivedProgress(data);
  renderHistoricalRouteReference(data);
  let html = '';
  html += renderCandidates('Fresh linked ride observations (not arrivals)', data.recommended_verified || [], 'verified', '🙂');
  html += renderCandidates('Planned / ghost - valid route, no matched SIRI yet', data.planned_ghost || [], 'ghost', '👻');
  html += renderSiri(data.unverified_siri_nearby || []);
  html += renderCorrections(data.corrections || []);
  html += renderRejected(data.rejected_path_checks || []);
  qs('results').innerHTML = html;
}
function clearHistorical(){
  qs('historical').textContent = 'Historical observations not available for this selected route.';
}
function renderHistorical(data){
  clearHistorical();
  const panel = data.historical_observations;
  const origin = data.stops?.origin_exact?.code, dest = data.stops?.dest_exact?.code;
  if (typeof origin !== 'string' || !origin || typeof dest !== 'string' || !dest ||
      origin !== qs('origin').value.trim() || dest !== qs('dest').value.trim() ||
      !panel || panel.origin_code !== origin || panel.destination_code !== dest ||
      panel.evidence !== 'HISTORICAL_OBSERVATIONS' || panel.live_eta !== null ||
      !panel.bucket || typeof panel.bucket.route_id !== 'string' || !panel.bucket.route_id ||
      typeof panel.bucket.direction !== 'string' || !panel.bucket.direction ||
      typeof panel.bucket.local_day_category !== 'string' || !panel.bucket.local_day_category ||
      !Number.isSafeInteger(panel.bucket.hour_bucket) || panel.bucket.hour_bucket < 0 || panel.bucket.hour_bucket > 23 ||
      !Number.isSafeInteger(panel.minimum_sample_count) || panel.minimum_sample_count < 1 ||
      panel.minimum_sample_count > 10000 || !Array.isArray(panel.cards) || panel.cards.length !== 2 ||
      panel.cards[0]?.kind !== 'WAIT' || panel.cards[1]?.kind !== 'SEGMENT') return;
  const cap=604800000000;
  const validCount = n => Number.isSafeInteger(n) && n >= 0 && n <= 10000;
  for(const c of panel.cards){
    if (!validCount(c.observed_count) || !validCount(c.unknown_count) || c.observed_count+c.unknown_count>10000) return;
    const sufficient=c.observed_count >= panel.minimum_sample_count;
    if(sufficient ? (c.status !== 'OK' || !Number.isSafeInteger(c.median_half_microseconds) ||
        c.median_half_microseconds < 0 || c.median_half_microseconds > 2*cap ||
        !Number.isSafeInteger(c.p90_microseconds) || c.p90_microseconds < 0 || c.p90_microseconds > cap)
       : (c.status !== 'INSUFFICIENT' || c.median_half_microseconds !== null || c.p90_microseconds !== null)) return;
  }
  const lines=panel.cards.map(c=> c.kind==='WAIT'?'Observed wait':'Observed in-vehicle time');
  const mins=(x,scale)=>(x/scale/60000000).toFixed(1)+' min';
  const parts=panel.cards.map((c,i)=> lines[i]+': '+c.observed_count+' observations, '+c.unknown_count+' unknown; '+
    (c.status === 'OK'?'median '+mins(c.median_half_microseconds,2)+', p90 '+mins(c.p90_microseconds,1):'insufficient observations'));
  qs('historical').textContent='Historical observations (not a live ETA). Route '+panel.bucket.route_id+
    ' / '+panel.bucket.direction+' / '+panel.bucket.local_day_category+' / '+panel.bucket.hour_bucket+':00. '+parts.join(' | ');
}
function clearHistoricalRouteReference(){
  const el=qs('historicalRouteReference');
  if(el) el.textContent='Historical whole-route reference not available for this selection.';
}
function renderHistoricalRouteReference(data){
  clearHistoricalRouteReference();
  const el=qs('historicalRouteReference'), p=data?.historical_route_reference;
  if(!el || !p || data.stops?.origin_exact?.code!=='1094' || data.stops?.dest_exact?.code!=='3144' ||
      qs('origin').value.trim()!=='1094' || qs('dest').value.trim()!=='3144' ||
      p.schema_version!==1 || p.kind!=='HISTORICAL_DESCRIPTIVE_WHOLE_ROUTE_PRIOR' || p.coverage!=='PARTIAL' ||
      p.route?.operator_id!==16 || p.route?.office_line_id!==11509 || p.route?.line!==509 ||
      p.route?.line_ref!==20272 || p.route?.direction!==1 || p.route?.alternative!==0 ||
      p.origin_stop_code!=='1094' || p.destination_stop_code!=='3144' ||
      p.timezone!=='Asia/Jerusalem' || p.scheduled_departure_hour_local!==15 ||
      p.endpoint_stop_join!=='UNVERIFIED' || p.calibrated_forecast!==false ||
      p.live_eta!==null || p.wait_seconds!==null || p.segment_seconds!==null ||
      p.training_sample_count!==15 || p.holdout_sample_count!==15 ||
      JSON.stringify(p.training_dates)!=='["2026-02-22","2026-02-23","2026-02-24","2026-02-25","2026-02-26"]' ||
      JSON.stringify(p.holdout_dates)!=='["2026-02-15","2026-02-16","2026-02-17","2026-02-18","2026-02-19"]' ||
      p.evidence_archive_sha256!=='2e433c3ed0de2a94679037c4e482634fee70d36ec6cd192af94b52cf596a527c') return;
  const range=p.observed_range_seconds, secs=x=>Number.isSafeInteger(x)&&x>0&&x<=86400;
  if(!Array.isArray(range)||range.length!==2||!range.every(secs)||!secs(p.median_seconds)||
      range[0]>p.median_seconds||p.median_seconds>range[1]||
      !secs(p.scheduled_baseline_seconds)||!secs(p.median_absolute_error_seconds)||
      !secs(p.scheduled_baseline_median_absolute_error_seconds)||
      !Number.isSafeInteger(p.holdout_range_hits)||p.holdout_range_hits<0||p.holdout_range_hits>15||
      p.holdout_range_hit_fraction!==p.holdout_range_hits/15) return;
  const dur=x=>Math.floor(x/60)+'m '+x%60+'s';
  el.textContent='Historical reference: Superbus 509, Har Hotzvim → Malha, direction 1, February 2026 weekday 15:00-hour departures. '+
    'Recorded whole-route median '+dur(p.median_seconds)+' (range '+dur(range[0])+'–'+dur(range[1])+', 15 observations). '+
    'Timetable '+dur(p.scheduled_baseline_seconds)+'. Separate holdout: '+p.holdout_range_hits+'/15 within the historical range; median absolute error '+dur(p.median_absolute_error_seconds)+
    ' versus timetable '+dur(p.scheduled_baseline_median_absolute_error_seconds)+'. Historical data only: not current applicability, passenger duration, wait, segment time or live ETA.';
}
function clearArchivedProgress(){
  qs('archivedProgress').textContent = 'Archived progress evidence not available for this selection.';
}
function renderArchivedProgress(data){
  clearArchivedProgress();
  const a=data.archived_progress_observations;
  const o=data.stops?.origin_exact?.code, d=data.stops?.dest_exact?.code;
  const int=(x,m)=>Number.isSafeInteger(x)&&x>0&&x<=m;
  const digits=x=>typeof x==='string'&&/^[0-9]{1,12}$/.test(x);
  const stamp=x=>typeof x==='string'&&/^([01][0-9]|2[0-3]):[0-5][0-9]:[0-5][0-9]$/.test(x);
  const secs=x=>x.split(':').reduce((v,n)=>v*60+Number(n),0);
  if(!a || a.display_binding!==JSON.stringify(['local_date','route','operator_ref','line_ref','direction','origin_code','destination_code','scheduled_seconds','first_motion','near_terminal_observed','progress_span_seconds','distance_to_terminal_m','second_sample','second_raw_records','second_location_groups'].map(k=>a[k])) || a.evidence!=='ARCHIVED_PROGRESS_ONLY' || !digits(o)||!digits(d)||o===d ||
      o!==qs('origin').value.trim() || d!==qs('dest').value.trim() ||
      a.origin_code!==o || a.destination_code!==d ||
      ![a.route,a.operator_ref,a.line_ref,a.direction].every(digits) ||
      typeof a.local_date!=='string'||!/^\d{4}-\d{2}-\d{2}$/.test(a.local_date) ||
      !int(a.scheduled_seconds,86400)||!int(a.progress_span_seconds,86400)||
      !stamp(a.first_motion)||!stamp(a.near_terminal_observed)||
      secs(a.near_terminal_observed)-secs(a.first_motion)!==a.progress_span_seconds||
      !int(a.distance_to_terminal_m,86400)||
      (a.second_sample===null ? (a.second_raw_records!==null||a.second_location_groups!==null) :
       (a.second_sample!=='NO_PROGRESS_EVIDENCE'||!int(a.second_raw_records,10000)||
        !int(a.second_location_groups,a.second_raw_records))) ||
      a.actual_arrival!==null || a.passenger_duration!==null ||
      a.passenger_wait!==null || a.headway!==null || a.live_eta!==null) return;
  const duration=x=>Math.floor(x/60)+'m '+x%60+'s';
  qs('archivedProgress').textContent =
    'Archived route '+a.route+' example, '+a.local_date+' (not a prediction). Scheduled: '+duration(a.scheduled_seconds)+'. '+
    'Observed progress for '+duration(a.progress_span_seconds)+' after first movement ('+a.first_motion+'–'+a.near_terminal_observed+'), still '+a.distance_to_terminal_m+'m from terminus. '+
    'Actual arrival unknown. '+(a.second_sample===null?'':'The second ride had '+a.second_raw_records+' records but only '+a.second_location_groups+' location groups; no progress established. ')+
    'Neither passenger travel time, wait nor bus frequency was measured.';
}
function renderSummary(data){
  const o = data.stops?.origin_exact || {};
  const d = data.stops?.dest_exact || {};
  const lineSets = data.line_sets || {};
  qs('summary').innerHTML = `<section class="card cols">
    <div><h3>Selected</h3>
      <div><b>From:</b> ${esc(o.name)} - ${esc(o.code)} <span class="muted">GTFS ${esc(o.gtfs_stop_id)} | SIRI ${esc(o.siri_stop_id || '-')}</span></div>
      <div><b>To:</b> ${esc(d.name)} - ${esc(d.code)} <span class="muted">GTFS ${esc(d.gtfs_stop_id)} | SIRI ${esc(d.siri_stop_id || '-')}</span></div>
    </div>
    <div><h3>Line sets</h3>
      <div><b>Origin lines:</b> ${esc((lineSets.origin_lines || []).join(', ') || '-')}</div>
      <div><b>Destination lines:</b> ${esc((lineSets.destination_lines || []).join(', ') || '-')}</div>
      <div><b>Common nearby:</b> ${esc((lineSets.common_lines_nearby || []).join(', ') || '-')}</div>
    </div>
  </section>`;
}
function renderCandidates(title, items, css, emoji){
  let html = `<div class="section-title"><h2>${esc(title)}</h2><span class="pill">${items.length}</span></div>`;
  if(!items.length) return html + `<section class="card muted">None.</section>`;
  for(const c of items){
    const p = c.planned || {}, o = c.origin_stop || {}, d = c.destination_stop || {}, v = c.validation || {};
    html += `<div class="result ${css}">
      <div class="row"><div class="bigline">${emoji} ${esc(c.line)}</div><span class="pill ${css === 'verified' ? 'ok' : 'warn'}">confidence ${esc(c.confidence)}</span><span class="pill">${'Scheduled: '+esc(p.arrival_time || '-')} ${p.minutes !== null && p.minutes !== undefined ? '('+esc(p.minutes)+' min)' : ''}</span></div>
      <div><b>${esc(c.recommendation)}</b></div>
      <div class="muted">${esc(o.name)} - ${esc(o.code)} → ${esc(d.name)} - ${esc(d.code)}</div>
      <div class="muted">${esc(p.route_long_name || p.agency || '')}</div>
      ${(c.warnings || []).map(w => `<div class="warntext">⚠ ${esc(w)}</div>`).join('')}
      <details><summary>Details</summary>
        <ul class="compact">
          <li>Validation: ${esc(v.state)} - ${esc(v.reason)}</li>
          <li>Origin index: ${esc(v.origin_index)} | Destination index: ${esc(v.destination_index)} | Path points: ${esc(v.point_count)}</li>
          <li>GTFS ride: ${esc(p.gtfs_ride_id)} | Journey: ${esc(p.journey_ref)}</li>
          <li>Line ref/operator: ${esc(p.line_ref)}/${esc(p.operator_ref)} | route mkt/dir/alt: ${esc(p.route_mkt)}/${esc(p.route_direction)}/${esc(p.route_alternative)}</li>
          <li>SIRI matches: ${esc((c.siri_matches || []).length)}</li>
        </ul>
        <pre>${esc(JSON.stringify(c, null, 2))}</pre>
      </details>
    </div>`;
  }
  return html;
}
function renderSiri(items){
  let html = `<div class="section-title"><h2>Nearby unverified SIRI/live evidence</h2><span class="pill">${items.length}</span></div>`;
  if(!items.length) return html + `<section class="card muted">None.</section>`;
  html += `<section class="card"><p class="muted">These are live-ish SIRI records seen near origin candidates, but they are not proven useful for this trip.</p>`;
  for(const s of items.slice(0,20)){
    html += `<div class="result siri"><b>🛸 ${esc(s.line)}</b> <span class="pill">vehicle ${esc(s.vehicle_ref || '-')}</span> <span class="pill">route ${esc(s.siri_route_id || '-')}</span><div class="muted">journey ${esc(s.journey_ref || '-')} | scheduled start ${esc(s.scheduled_start_time || '-')}</div></div>`;
  }
  html += `</section>`;
  return html;
}
function renderCorrections(items){
  let html = `<div class="section-title"><h2>Correction suggestions</h2><span class="pill">${items.length}</span></div>`;
  if(!items.length) return html + `<section class="card muted">None yet.</section>`;
  html += `<section class="card">`;
  for(const c of items){
    html += `<div class="result verified"><b>Use ${esc(c.use_origin_code)} → ${esc(c.use_dest_code)}</b> for line ${esc(c.line)} <span class="pill ok">confidence ${esc(c.confidence)}</span><div class="muted">${esc(c.reason)}</div><button class="small" onclick="useCorrection('${esc(c.use_origin_code)}','${esc(c.use_dest_code)}')">Use this pair</button></div>`;
  }
  html += `</section>`;
  return html;
}
function useCorrection(o,d){ qs('origin').value=o; qs('dest').value=d; verify(); }
function renderRejected(items){
  let html = `<div class="section-title"><h2>Rejected path checks</h2><span class="pill">${items.length}</span></div>`;
  if(!items.length) return html + `<section class="card muted">None.</section>`;
  html += `<section class="card"><p class="muted">These had some line/common evidence but failed route path validation.</p>`;
  for(const r of items.slice(0,25)){
    html += `<div class="result reject"><b>Line ${esc(r.line)} ${esc(r.time || '')}</b> <span class="pill bad">${esc(r.state)}</span><div class="badtext">${esc(r.reason)}</div><div class="muted">${esc(r.origin?.code)} → ${esc(r.destination?.code)}</div></div>`;
  }
  html += `</section>`;
  return html;
}
window.addEventListener('load', () => { for(const id of ['origin','dest']) qs(id).addEventListener('input', () => {clearArchivedProgress();clearHistorical();clearHistoricalRouteReference();}); });
</script>
</body>
</html>
"""


class Handler(BaseHTTPRequestHandler):
    server_version = "ShouldIRunRouteVerifier/0.24"

    def log_message(self, fmt: str, *args: Any) -> None:
        sys.stderr.write("%s - - [%s] %s\n" % (self.client_address[0], self.log_date_time_string(), fmt % args))

    def do_GET(self) -> None:
        parsed = urllib.parse.urlparse(self.path)
        try:
            if parsed.path == "/":
                self.send_text(HTML, "text/html; charset=utf-8")
            elif parsed.path == "/api/verify":
                params = {k: v[0] if v else "" for k, v in urllib.parse.parse_qs(parsed.query).items()}
                payload = verify_route(params)
                self.send_json(payload)
            elif parsed.path == "/api/history/mot-509":
                args = urllib.parse.parse_qs(parsed.query, keep_blank_values=True)
                if (set(args) not in ({"date"}, {"date", "direction"}) or len(args["date"]) != 1 or
                    ("direction" in args and (len(args["direction"]) != 1 or args["direction"][0] not in ("1", "2")))):
                    self.send_json({"ok": False, "error": "one historical date and optional direction 1 or 2 required"}, status=400)
                    return
                try:
                    payload = (mot_history.fetch_day(args["date"][0], direction=int(args["direction"][0]))
                               if "direction" in args else mot_history.fetch_day(args["date"][0]))
                except ValueError:
                    self.send_json({"ok": False, "error": "invalid pilot date"}, status=400)
                    return
                self.send_json(payload)
            elif parsed.path == "/api/history/mot-509/prior":
                args = urllib.parse.parse_qs(parsed.query, keep_blank_values=True)
                if (set(args) != {"direction", "hour"} or
                    any(len(v) != 1 for v in args.values()) or
                    args["direction"][0] not in ("1", "2") or
                    args["hour"][0] not in tuple(f"{h:02}" for h in range(24))):
                    self.send_json({"ok": False, "error": "one direction and two-digit local departure hour required"}, status=400)
                    return
                self.send_json(historical_prior.prior(int(args["direction"][0]), int(args["hour"][0])))
            elif parsed.path == "/api/history/mot-509/hourly":
                args = urllib.parse.parse_qs(parsed.query, keep_blank_values=True)
                if set(args) != {"direction"} or len(args["direction"]) != 1 or args["direction"][0] not in ("1", "2"):
                    self.send_json({"ok": False, "error": "one direction 1 or 2 required"}, status=400)
                    return
                self.send_json(historical_hourly.hourly(int(args["direction"][0])))
            elif parsed.path == "/api/health":
                self.send_json({"ok": True, "app": APP_NAME, "time": now_local().isoformat()})
            else:
                self.send_error(404, "Not found")
        except Exception as exc:
            traceback.print_exc()
            self.send_json({"ok": False, "error": str(exc), "traceback": traceback.format_exc()}, status=500)

    def send_text(self, text: str, content_type: str = "text/plain; charset=utf-8", status: int = 200) -> None:
        body = text.encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def send_json(self, payload: Any, status: int = 200) -> None:
        text = json.dumps(payload, ensure_ascii=False, indent=2)
        self.send_text(text, "application/json; charset=utf-8", status=status)


def find_free_port(start: int = 8765, attempts: int = 30) -> int:
    for port in range(start, start + attempts):
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
            try:
                s.bind(("127.0.0.1", port))
                return port
            except OSError:
                continue
    raise RuntimeError("No free local port found")


def main() -> None:
    port = int(os.environ.get("SHOULD_I_RUN_PORT") or find_free_port())
    server = ThreadingHTTPServer(("127.0.0.1", port), Handler)
    url = f"http://127.0.0.1:{port}/"
    print(f"{APP_NAME}")
    print(f"Open: {url}")
    print("Press Ctrl+C to stop.")
    threading.Timer(0.5, lambda: webbrowser.open(url)).start()
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\nStopping...")
    finally:
        server.server_close()


if __name__ == "__main__":
    main()
