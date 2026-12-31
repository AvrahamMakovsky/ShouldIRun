"""Read-only, historical whole-route stats from the Israeli Ministry of Transport.

Pilot: verified public route identity only; no passenger, stop-level or live ETA claims.
"""
from datetime import date, datetime, timezone
from zoneinfo import ZoneInfo
from statistics import median
import json
import urllib.parse
import urllib.request

SOURCE_URL = "https://data.gov.il/he/datasets/ministry_of_transport/bitzua_bus_trip/eafccff0-7552-44ee-8beb-26e5c3d94133"
API = "https://data.gov.il/api/3/action/datastore_search"
RESOURCE_ID = "eafccff0-7552-44ee-8beb-26e5c3d94133"
# Verified official route identity. Direction 2 remains backward-compatible default.
PILOT_ROUTE = {"OperatorId": 16, "ClusterId": 134, "OperatorLineId": "509",
               "OfficeLineId": 11509, "Direction": 2, "LineAlternative": "0"}
FIELDS = tuple(PILOT_ROUTE) + ("TripId", "trip_dt", "trip_time",
                              "bitzua_history_start_dt", "bitzua_history_end_dt")
MAX_ROWS = 100
MAX_BYTES = 256_000
TZ = ZoneInfo("Asia/Jerusalem")
# Route-level crosswalk independently corroborated for this historical service date.
CROSSWALK_DATE = "2026-02-22"
ROUTE_ENDPOINTS = {1: {"line_ref": 20272, "origin_code": "1094", "destination_code": "3144", "origin": "Har Hotzvim / Kiryat Mada B", "destination": "Malha railway drop-off", "licensed_trips": 54},
                   2: {"line_ref": 20273, "origin_code": "5853", "destination_code": "6116", "origin": "Malha railway / Yitzhak Moda'i", "destination": "Har Hotzvim / Kiryat Mada B", "licensed_trips": 59}}

def _route(direction):
    if type(direction) is not int or direction not in ROUTE_ENDPOINTS:
        raise ValueError("direction outside verified pilot")
    return {**PILOT_ROUTE, "Direction": direction}


def _local_stamp(value):
    if type(value) is not str or len(value) != 19:
        raise ValueError("timestamp")
    raw = datetime.strptime(value, "%Y-%m-%d %H:%M:%S")
    if raw.strftime("%Y-%m-%d %H:%M:%S") != value:
        raise ValueError("timestamp")
    # DST overlaps and skipped local times cannot be interpreted unambiguously.
    a, b = raw.replace(tzinfo=TZ, fold=0), raw.replace(tzinfo=TZ, fold=1)
    if a.utcoffset() != b.utcoffset():
        raise ValueError("ambiguous timestamp")
    if a.astimezone(timezone.utc).astimezone(TZ).replace(tzinfo=None) != raw:
        raise ValueError("nonexistent timestamp")
    return a.astimezone(timezone.utc)

def _day(raw):
    if type(raw) is not str:
        raise ValueError("date")
    d = date.fromisoformat(raw)
    if d.isoformat() != raw or d.year != 2026 or d > datetime.now(TZ).date():
        raise ValueError("date outside pilot data year")
    return raw

def _base(day, direction=2):
    route = _route(direction)
    metadata = {**ROUTE_ENDPOINTS[direction], "service_date": day, "verification": "ROUTE_LEVEL_ONLY", "source_links": ["https://data.gov.il/he/datasets/ministry_of_transport/licensing_bus_system/58593e9b-2d71-4c39-8663-b34ab29607ab", "https://open-bus-stride-api.hasadna.org.il/docs"]} if day == CROSSWALK_DATE else None
    return {"source": SOURCE_URL, "route": route, "service_date": day, "route_endpoint_metadata": metadata,
            "evidence_type": "MINISTRY_RECORDED_WHOLE_ROUTE_HISTORY",
            "live_eta": None, "wait_seconds": None, "segment_seconds": None,
            "endpoint_stop_join": "UNVERIFIED", "duration_statistics": None,
            "coverage": "UNAVAILABLE", "source_lag": "Historical publication, not realtime"}

def _missing(value):
    return value is None or (type(value) is str and value.lower() in ("", "null"))

def summarize(payload, service_date, direction=2):
    day = _day(service_date)
    route = _route(direction)
    out = _base(day, direction)
    if not isinstance(payload, dict) or payload.get("success") is not True:
        return out
    result = payload.get("result")
    if not isinstance(result, dict) or result.get("resource_id") != RESOURCE_ID:
        return out
    total, rows = result.get("total"), result.get("records")
    if type(total) is not int or total < 0 or type(rows) is not list or len(rows)>MAX_ROWS or total<len(rows):
        return out
    counts = {"returned": len(rows), "recorded": 0, "not_operated": 0,
              "incomplete": 0, "invalid": 0, "duplicate_or_conflict": 0}
    seen = {}
    for row in rows:
        if (type(row) is not dict or any(k not in row for k in FIELDS) or
            any(type(row[k]) is not type(v) or row[k] != v for k,v in route.items()) or
            row["trip_dt"] != day or type(row["TripId"]) not in (int,str) or
            not str(row["TripId"]).isdigit() or not 1 <= int(row["TripId"]) <= 10**15):
            counts["invalid"] += 1
            continue
        k = str(row["TripId"])
        seen.setdefault(k, []).append(row)
    durations, departure_delays = [], []
    by_hour = {}
    for group in seen.values():
        if len(group) != 1:
            counts["duplicate_or_conflict"] += len(group)
            continue
        row = group[0]
        a,b = row["bitzua_history_start_dt"],row["bitzua_history_end_dt"]
        try:
            planned = _local_stamp(day+" "+row["trip_time"]+":00")
        except (ValueError,TypeError):
            counts["invalid"] += 1
            continue
        if _missing(a) and _missing(b):
            counts["not_operated"] += 1
            continue
        if _missing(a) or _missing(b):
            counts["incomplete"] += 1
            continue
        try:
            start,end = _local_stamp(a),_local_stamp(b)
            delay = int((start-planned).total_seconds())
            duration = int((end-start).total_seconds())
            if not 0 < duration <= 12*3600 or abs(delay) > 12*3600:
                raise ValueError("implausible timing")
        except (ValueError,TypeError):
            counts["invalid"] += 1
            continue
        counts["recorded"] += 1
        durations.append(duration); departure_delays.append(delay)
        by_hour.setdefault(row["trip_time"][:2], []).append(duration)
    if out["route_endpoint_metadata"] is not None:
        out["route_endpoint_metadata"]["licensed_trip_count_matches_reported"] = (out["route_endpoint_metadata"]["licensed_trips"] == total)
    out.update(counts=counts, reported_total=total,
               coverage="BOUNDED_COMPLETE" if len(rows)==total and not any(counts[k] for k in ("invalid","incomplete","duplicate_or_conflict")) else "PARTIAL")
    if durations and counts["recorded"] >= 3:
        out["duration_statistics"] = {"sample_count": len(durations), "median_seconds": median(durations),
                                      "min_seconds": min(durations), "max_seconds": max(durations),
                                      "departure_delay_median_seconds": median(departure_delays)}
    out["hourly_statistics"] = [{"scheduled_hour":hour, "sample_count":len(values),
                                 "median_seconds":median(values), "min_seconds":min(values),
                                 "max_seconds":max(values)} for hour,values in sorted(by_hour.items()) if len(values)>=3]
    # Never convert missed/unknown trips to zero minutes or imply stop-level durations.
    return out

def fetch_day(service_date, opener=urllib.request.urlopen, *, direction=2):
    day = _day(service_date)
    route = _route(direction)
    params={"resource_id":RESOURCE_ID,"limit":MAX_ROWS,
            "filters":json.dumps({**route,"trip_dt":day},separators=(",",":")),
            "fields":",".join(FIELDS),"sort":"trip_time asc"}
    try:
        request=urllib.request.Request(API+"?"+urllib.parse.urlencode(params),
                                       headers={"Accept":"application/json"})
        with opener(request,timeout=15) as response:
            # Reject redirected host or non-200; no arbitrary request URL.
            final=urllib.parse.urlsplit(response.geturl())
            if response.status != 200 or final.scheme != "https" or final.netloc != "data.gov.il":
                return _base(day, direction)
            raw=response.read(MAX_BYTES+1)
            if len(raw)>MAX_BYTES:
                return _base(day, direction)
        return summarize(json.loads(raw),day,direction)
    except (OSError,ValueError,TypeError,KeyError,UnicodeError):
        return _base(day, direction)
