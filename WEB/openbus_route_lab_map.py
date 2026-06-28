#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Should I Run? Route Lab v23 - faster planned fallback and SIRI-visible mode.
Author: Avraham Makovsky
"""

from __future__ import annotations

import json
import math
import re
import unicodedata
import socket
import sys
import threading
import time
import traceback
import urllib.error
import urllib.parse
import urllib.request
import webbrowser
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any, Dict, Iterable, List, Optional, Sequence, Tuple

try:
    from zoneinfo import ZoneInfo
except Exception:
    ZoneInfo = None  # type: ignore

BASE_URL = "https://open-bus-stride-api.hasadna.org.il"
JERUSALEM_TZ_NAME = "Asia/Jerusalem"
REQUEST_TIMEOUT = 20
DEFAULT_CITY = "ירושלים"
DEFAULT_ORIGIN_CODE = "1171"
DEFAULT_ORIGIN_GTFS = "45724056"
DEFAULT_ORIGIN_SIRI = "1910"
DEFAULT_DEST_CODE = "1932"
DEFAULT_DEST_LABEL = "שדרות גולדה מאיר / הרטום"
DEFAULT_LINES = ""  # No default preferred-line filter; default stations only.
JERUSALEM_CENTER = {"lat": 31.792065, "lon": 35.220651}

DEFAULT_FAVORITE_PLACES = [
    {
        "id": "home",
        "name": "Home",
        "label": "יחזקאל/רבנו גרשום",
        "city": DEFAULT_CITY,
        "stop_code": DEFAULT_ORIGIN_CODE,
        "gtfs_stop_id": DEFAULT_ORIGIN_GTFS,
        "siri_stop_id": DEFAULT_ORIGIN_SIRI,
    },
    {
        "id": "work",
        "name": "Work",
        "label": DEFAULT_DEST_LABEL,
        "city": DEFAULT_CITY,
        "stop_code": DEFAULT_DEST_CODE,
        "gtfs_stop_id": "",
        "siri_stop_id": "",
    },
]

DEFAULT_FAVORITE_ROUTES = [
    {
        "id": "home_work",
        "name": "Home -> Work",
        "origin_place_id": "home",
        "destination_place_id": "work",
        "origin_stop_code": DEFAULT_ORIGIN_CODE,
        "destination_stop_code": DEFAULT_DEST_CODE,
        "origin_gtfs_stop_id": DEFAULT_ORIGIN_GTFS,
        "origin_siri_stop_id": DEFAULT_ORIGIN_SIRI,
        "lines": DEFAULT_LINES,
        "minutes": 90,
        "limit": 80,
        "city": DEFAULT_CITY,
    },
]

SIRI_ROUTE_CACHE: Dict[str, Dict[str, Any]] = {}
GTFS_ROUTE_BY_LINE_OPERATOR_CACHE: Dict[str, Dict[str, Any]] = {}
# Cache key is city + service date. The API contains multiple dates, so querying without a
# date can return a partial/old slice and miss real stops such as 1171.
STOP_CACHE_BY_CITY: Dict[str, List[Dict[str, Any]]] = {}
RIDE_STOPS_CACHE: Dict[str, List[Dict[str, Any]]] = {}
DESTINATION_VALIDATION_CACHE: Dict[str, Dict[str, Any]] = {}
STOP_DISCOVERY_CACHE: Dict[str, Dict[str, Any]] = {}
PLANNED_LINES_CACHE: Dict[str, Dict[str, Any]] = {}

# Project-local stop hints. These are not a replacement for API search; they only make
# the current route easier to find when city pagination or transliteration is imperfect.
KNOWN_STOP_HINTS = [
    {
        "code": "1171",
        "terms": ["1171", "יחזקאל", "רבנו", "רבינו", "גרשום", "yehezkel", "yehezqel", "yechezkiel", "rabenu", "rabeinu",
                  "rabbeinu", "gershom", "gershon"],
    },
    {
        "code": "1932",
        "terms": ["1932", "גולדה", "מאיר", "הרטום", "golda", "meir", "hartum", "har hotzvim", "hotzvim"],
    },
]


@dataclass
class ApiResult:
    title: str
    url: str
    data: Any
    status_code: int = 200
    error: Optional[str] = None


def get_local_tz():
    if ZoneInfo is not None:
        try:
            return ZoneInfo(JERUSALEM_TZ_NAME)
        except Exception:
            pass
    return timezone(timedelta(hours=3))


def now_local() -> datetime:
    return datetime.now(get_local_tz())


def parse_dt(value: Any) -> Optional[datetime]:
    if value in (None, ""):
        return None
    try:
        return datetime.fromisoformat(str(value).replace("Z", "+00:00")).astimezone(get_local_tz())
    except Exception:
        return None


def fmt_time(value: Any) -> str:
    dt = parse_dt(value)
    if dt:
        return dt.strftime("%H:%M")
    return "" if value in (None, "") else str(value)


def minutes_until(value: Any) -> Optional[int]:
    dt = parse_dt(value)
    if not dt:
        return None
    return int((dt - now_local()).total_seconds() / 60)


def stringify(value: Any) -> str:
    if value is None:
        return ""
    if isinstance(value, (dict, list)):
        return json.dumps(value, ensure_ascii=False)[:250]
    return str(value)


def first_list(data: Any) -> List[Dict[str, Any]]:
    if isinstance(data, list):
        return [x for x in data if isinstance(x, dict)]
    if isinstance(data, dict):
        for key in ("results", "data", "items", "rows"):
            if isinstance(data.get(key), list):
                return [x for x in data[key] if isinstance(x, dict)]
    return []


def find_first_key(obj: Any, keys: Sequence[str]) -> Any:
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


def api_get(path: str, params: Dict[str, Any], *, retries: int = 1) -> ApiResult:
    clean = {k: v for k, v in params.items() if v not in (None, "", [], {})}
    url = f"{BASE_URL}{path}?{urllib.parse.urlencode(clean, doseq=True)}"
    headers = {
        "User-Agent": "ShouldIRunRouteLab/0.3 (+local Python app)",
        "Accept": "application/json",
        "Accept-Language": "he,en;q=0.9",
    }
    last_error: Optional[BaseException] = None
    for attempt in range(retries + 1):
        try:
            req = urllib.request.Request(url, headers=headers)
            with urllib.request.urlopen(req, timeout=REQUEST_TIMEOUT) as resp:
                body = resp.read().decode(resp.headers.get_content_charset() or "utf-8", errors="replace")
                try:
                    data = json.loads(body)
                except Exception:
                    data = {"raw_text": body}
                return ApiResult(path, url, data, resp.status, None)
        except urllib.error.HTTPError as exc:
            last_error = exc
            if exc.code in (429, 500, 502, 503, 504) and attempt < retries:
                time.sleep(0.8 * (attempt + 1))
                continue
            break
        except Exception as exc:
            last_error = exc
            if attempt < retries:
                time.sleep(0.6)
                continue
            break
    if isinstance(last_error, urllib.error.HTTPError):
        return ApiResult(path, url, {}, last_error.code, f"HTTP {last_error.code}: {last_error.reason}")
    return ApiResult(path, url, {}, 0, f"Request error: {last_error}")


# Bilingual search helpers.
# The API name filter is not reliable enough for this workflow, so the app fetches city
# stops and filters locally. This layer is intentionally dependency-free: it combines
# Hebrew text matching, rough Hebrew->Latin transliteration, and consonant-skeleton
# matching so searches such as "malkei israel" can match "מלכי ישראל".
ALIASES = {
    "yehezkel": ["יחזקאל"], "yehhezkel": ["יחזקאל"], "yechezkiel": ["יחזקאל"], "yechezkel": ["יחזקאל"],
    "rabenu": ["רבנו", "רבינו"], "rabeinu": ["רבנו", "רבינו"], "rabbeinu": ["רבנו", "רבינו"],
    "gershom": ["גרשום"], "gershon": ["גרשום"],
    "hartum": ["הרטום"], "hotzvim": ["חוצבים"], "har hotzvim": ["הר חוצבים", "חוצבים"],
    "golda": ["גולדה"], "meir": ["מאיר"], "golda meir": ["גולדה", "מאיר"],
    "jerusalem": ["ירושלים"], "yerushalayim": ["ירושלים"],
    "central": ["מרכז"], "station": ["תחנה"], "bus": ["אוטובוס"],
}

HEBREW_RANGE = re.compile(r"[\u0590-\u05ff]")
WORD_RE = re.compile(r"[A-Za-z0-9\u0590-\u05ff]+")

HEBREW_LETTER_VARIANTS = {
    "א": ["", "a"], "ב": ["b", "v"], "ג": ["g"], "ד": ["d"], "ה": ["h", "", "a"],
    "ו": ["v", "o", "u", "w"], "ז": ["z"], "ח": ["h", "ch", "kh"], "ט": ["t"],
    "י": ["y", "i"], "כ": ["k", "kh", "ch", "h"], "ך": ["k", "kh", "ch", "h"],
    "ל": ["l"], "מ": ["m"], "ם": ["m"], "נ": ["n"], "ן": ["n"], "ס": ["s"],
    "ע": ["", "a", "e"], "פ": ["p", "f"], "ף": ["p", "f"], "צ": ["tz", "ts", "z"], "ץ": ["tz", "ts", "z"],
    "ק": ["k", "q"], "ר": ["r"], "ש": ["sh", "s"], "ת": ["t"],
}


def strip_diacritics(text: str) -> str:
    return "".join(ch for ch in unicodedata.normalize("NFKD", str(text or "")) if unicodedata.category(ch) != "Mn")


def has_hebrew(text: str) -> bool:
    return bool(HEBREW_RANGE.search(str(text or "")))


def normalize_search_text(text: str) -> str:
    s = strip_diacritics(str(text or "")).lower()
    # Normalize common Hebrew and English separators/quotes. Keep letters and digits.
    for sep in "/-–—_,.;:()[]{}<>\\|\"'`׳״־+*&^%$#@!?~":
        s = s.replace(sep, " ")
    return " ".join(s.split())


def english_skeleton(text: str) -> str:
    """Rough consonant skeleton used for cross-script matching.

    Examples:
    - malkei -> mlk
    - israel -> srl
    - machane -> mhn / mchn normalized toward mhn
    """
    s = normalize_search_text(text)
    replacements = [
        ("kh", "h"), ("ch", "h"), ("sh", "s"), ("tz", "z"), ("ts", "z"),
        ("ph", "f"), ("q", "k"), ("c", "k"), ("w", "v"),
    ]
    for a, b in replacements:
        s = s.replace(a, b)
    s = re.sub(r"[^a-z0-9\u0590-\u05ff]+", "", s)
    # Remove vowels after replacements. Keep y because it often represents י and helps matching.
    s = re.sub(r"[aeiou]", "", s)
    return s


def translit_variants_word(word: str, max_variants: int = 32) -> List[str]:
    word = strip_diacritics(word)
    if not has_hebrew(word):
        return []
    variants = [""]
    for ch in word:
        opts = HEBREW_LETTER_VARIANTS.get(ch)
        if not opts:
            if ch.isdigit() or ("a" <= ch.lower() <= "z"):
                opts = [ch.lower()]
            else:
                continue
        new_variants: List[str] = []
        for prefix in variants:
            for opt in opts:
                new_variants.append(prefix + opt)
                if len(new_variants) >= max_variants:
                    break
            if len(new_variants) >= max_variants:
                break
        variants = new_variants or variants
    out: List[str] = []
    seen = set()
    for v in variants:
        v = normalize_search_text(v)
        if v and v not in seen:
            seen.add(v)
            out.append(v)
    return out[:max_variants]


def text_search_expansions(text: str) -> List[str]:
    """Return normalized text plus rough Latin/skeleton expansions for any Hebrew words."""
    norm = normalize_search_text(text)
    parts: List[str] = [norm]
    for word in WORD_RE.findall(norm):
        if has_hebrew(word):
            for tv in translit_variants_word(word):
                parts.append(tv)
                sk = english_skeleton(tv)
                if sk:
                    parts.append(sk)
        else:
            sk = english_skeleton(word)
            if sk:
                parts.append(sk)
    # Preserve order, drop duplicates.
    out: List[str] = []
    seen = set()
    for item in parts:
        item = normalize_search_text(item)
        if item and item not in seen:
            seen.add(item)
            out.append(item)
    return out


def token_variant_group(token: str) -> List[str]:
    token = normalize_search_text(token)
    group: List[str] = []
    if not token:
        return []
    group.append(token)
    # Phrase/word aliases.
    for phrase, vals in ALIASES.items():
        if phrase == token or phrase in token:
            group.extend(vals)
    group.extend(ALIASES.get(token, []))
    if has_hebrew(token):
        group.extend(translit_variants_word(token))
    sk = english_skeleton(token)
    if sk:
        group.append(sk)
    # Add expansions for Hebrew aliases too.
    expanded: List[str] = []
    for item in group:
        expanded.extend(text_search_expansions(item))
    group.extend(expanded)
    out: List[str] = []
    seen = set()
    for item in group:
        item = normalize_search_text(item)
        if item and item not in seen:
            seen.add(item)
            out.append(item)
    return out


def query_token_groups(query: str) -> List[List[str]]:
    q = normalize_search_text(query)
    if not q:
        return []
    raw_words = WORD_RE.findall(q)
    groups: List[List[str]] = []
    for word in raw_words:
        group = token_variant_group(word)
        if group:
            groups.append(group)
    # If query contains known multi-word phrases, add their alias values to the relevant groups;
    # do not add them as mandatory extra groups, otherwise "golda meir" becomes too strict.
    return groups


def query_tokens(query: str) -> List[str]:
    # Kept for UI/debug compatibility.
    out: List[str] = []
    for group in query_token_groups(query):
        for item in group[:6]:
            if item not in out:
                out.append(item)
    return out


def row_search_blob(row: Dict[str, Any]) -> str:
    vals = [
        row.get("code"), row.get("stop_code"), row.get("gtfs_stop__code"),
        row.get("name"), row.get("stop_name"), row.get("gtfs_stop__name"),
        row.get("city"), row.get("gtfs_stop__city"), row.get("street"),
    ]
    base = " ".join(stringify(v) for v in vals if v not in (None, ""))
    return " ".join(text_search_expansions(base))


def stop_row_to_public(row: Dict[str, Any]) -> Dict[str, Any]:
    return {
        "code": stringify(find_first_key(row, ("code", "stop_code", "gtfs_stop__code"))),
        "gtfs_stop_id": stringify(find_first_key(row, ("id", "gtfs_stop_id"))),
        "name": stringify(find_first_key(row, ("name", "stop_name", "gtfs_stop__name"))),
        "city": stringify(find_first_key(row, ("city", "gtfs_stop__city"))),
        "lat": find_first_key(row, ("lat", "gtfs_stop__lat")),
        "lon": find_first_key(row, ("lon", "gtfs_stop__lon")),
        "raw": row,
    }


def current_gtfs_date() -> str:
    """Date string for filtering GTFS tables to the current service date."""
    return now_local().date().isoformat()


def iso_utc(dt: datetime) -> str:
    """Return a UTC ISO timestamp.

    The Open Bus API returns GTFS/SIRI times as +00:00 in the rows we inspected.
    Sending local +03:00 timestamps sometimes produced empty GTFS planned responses,
    so planned lookups now try UTC first and keep local time as a fallback only.
    """
    return dt.astimezone(timezone.utc).replace(microsecond=0).isoformat(timespec="seconds")


def gtfs_stop_id_candidates(stop_code: str, preferred_id: str = "", known_info: Optional[Dict[str, Any]] = None) -> \
Tuple[List[str], List[ApiResult]]:
    """Return possible GTFS stop IDs for a public stop code.

    GTFS stop IDs can be date-specific in this API. A hardcoded ID that worked
    yesterday may return no planned rows today, so route loading tries all current
    candidates for the public stop code before giving up.
    """
    candidates: List[str] = []
    results: List[ApiResult] = []

    def add(value: Any) -> None:
        value_s = stringify(value).strip()
        if value_s and value_s not in candidates:
            candidates.append(value_s)

    add(preferred_id)
    if known_info:
        add(known_info.get("gtfs_stop_id"))

    code_s = stringify(stop_code).strip()
    if not code_s:
        return candidates, results

    service_date = current_gtfs_date()
    attempts = [
        {"code": code_s, "date_from": service_date, "date_to": service_date, "limit": 50},
        {"code": code_s, "limit": 50},
    ]
    for params in attempts:
        res = api_get("/gtfs_stops/list", params, retries=1)
        results.append(res)
        if res.error:
            continue
        for row in first_list(res.data):
            add(find_first_key(row, ("id", "gtfs_stop_id")))

    return candidates, results


def fetch_city_stops(city: str, limit: int = 20000) -> Tuple[List[Dict[str, Any]], ApiResult]:
    """Fetch current-date stops for a city using pagination.

    The Stride API defaults to a limited result set and supports limit/offset pagination.
    Without a GTFS date filter, the first page can be a misleading slice across dates,
    which is why search for יחזקאל previously missed stop 1171.
    """
    city = city or DEFAULT_CITY
    service_date = current_gtfs_date()
    cache_key = f"{city}|{service_date}|{limit}"
    if cache_key in STOP_CACHE_BY_CITY:
        fake = ApiResult("cache", f"local cache for {city} {service_date}", STOP_CACHE_BY_CITY[cache_key], 200, None)
        return STOP_CACHE_BY_CITY[cache_key], fake

    page_size = min(5000, max(1000, limit))
    max_rows = max(page_size, limit)
    rows: List[Dict[str, Any]] = []
    urls: List[str] = []
    statuses: List[str] = []
    first_error: Optional[str] = None

    for offset in range(0, max_rows, page_size):
        res = api_get("/gtfs_stops/list", {
            "city": city,
            "date_from": service_date,
            "date_to": service_date,
            "limit": page_size,
            "offset": offset,
        }, retries=1)
        urls.append(res.url)
        statuses.append(str(res.status_code))
        if res.error:
            first_error = first_error or res.error
            break
        page_rows = first_list(res.data)
        rows.extend(page_rows)
        if len(page_rows) < page_size:
            break

    # Fallback: if current-date data is not loaded yet, try the city-only query.
    if not rows:
        fallback = api_get("/gtfs_stops/list", {"city": city, "limit": max_rows}, retries=1)
        urls.append(fallback.url)
        statuses.append(str(fallback.status_code))
        if not fallback.error:
            rows.extend(first_list(fallback.data))
        first_error = first_error or fallback.error

    # De-duplicate. Prefer a stable key that includes code/date/id when available.
    deduped: List[Dict[str, Any]] = []
    seen = set()
    for row in rows:
        code = stringify(find_first_key(row, ("code", "stop_code", "gtfs_stop__code")))
        rid = stringify(find_first_key(row, ("id", "gtfs_stop_id")))
        date = stringify(find_first_key(row, ("date", "gtfs_stop__date")))
        key = (code, rid, date)
        if key in seen:
            continue
        seen.add(key)
        deduped.append(row)

    STOP_CACHE_BY_CITY[cache_key] = deduped
    api_summary = ApiResult(
        "gtfs_stops/list paged",
        " | ".join(urls[:4]) + (" | ..." if len(urls) > 4 else ""),
        {"rows": len(deduped), "service_date": service_date, "page_statuses": statuses},
        200 if deduped else 0,
        None if deduped else first_error,
    )
    return deduped, api_summary


def public_stop_from_discovery(info: Dict[str, Any], source: str) -> Optional[Dict[str, Any]]:
    code = stringify(info.get("code"))
    if not code:
        return None
    return {
        "code": code,
        "gtfs_stop_id": stringify(info.get("gtfs_stop_id")),
        "siri_stop_id": stringify(info.get("siri_stop_id")),
        "name": stringify(info.get("name")),
        "city": stringify(info.get("city")),
        "lat": info.get("lat"),
        "lon": info.get("lon"),
        "source": source,
        "raw": info,
    }


def hint_codes_for_query(q: str, tokens: List[str]) -> List[str]:
    q_norm = normalize_search_text(q)
    token_set = set(tokens)
    found: List[str] = []
    for hint in KNOWN_STOP_HINTS:
        for term in hint["terms"]:
            term_norm = normalize_search_text(term)
            if term_norm and (term_norm in q_norm or term_norm in token_set):
                found.append(hint["code"])
                break
    # Preserve order, drop duplicates.
    out: List[str] = []
    seen = set()
    for code in found:
        if code not in seen:
            seen.add(code)
            out.append(code)
    return out


def search_stops(city: str, q: str, limit: int = 50000) -> Dict[str, Any]:
    rows, res = fetch_city_stops(city, limit)
    groups = query_token_groups(q)
    tokens = query_tokens(q)
    direct_codes: List[str] = []
    if q.strip().isdigit():
        direct_codes.append(q.strip())
        groups = [[q.strip()]]
        tokens = [q.strip()]
    direct_codes.extend(hint_codes_for_query(q, tokens))

    scored: List[Tuple[int, Dict[str, Any]]] = []
    for row in rows:
        blob = row_search_blob(row)
        if not groups:
            score = 1
        else:
            score = 0
            matched_groups = 0
            for group in groups:
                matched = False
                best_len = 0
                for tok in group:
                    tok = normalize_search_text(tok)
                    if tok and tok in blob:
                        matched = True
                        best_len = max(best_len, len(tok))
                if matched:
                    matched_groups += 1
                    score += 20 if any(t.isdigit() for t in group) else 4 + min(best_len, 12)
            # For multi-word searches, require every word group to match. This prevents
            # "malkei israel" from returning every stop that merely contains "israel".
            if matched_groups < len(groups):
                continue
        scored.append((score, row))
    scored.sort(key=lambda x: (-x[0], stringify(find_first_key(x[1], ("name", "stop_name", "code")))))

    public: List[Dict[str, Any]] = []
    seen_codes = set()

    # Put exact/hinted stops first. Hints remain project-local accelerators, not the main search engine.
    for code in direct_codes:
        info = discover_stop(code)
        stop = public_stop_from_discovery(info, "direct/hint")
        if stop and stop["code"] not in seen_codes:
            public.append(stop)
            seen_codes.add(stop["code"])

    for _, row in scored:
        stop = stop_row_to_public(row)
        stop["source"] = "city/date transliteration search"
        if stop["code"] and stop["code"] not in seen_codes:
            public.append(stop)
            seen_codes.add(stop["code"])
        if len(public) >= 150:
            break

    return {
        "ok": res.error is None,
        "query": q,
        "tokens": tokens,
        "token_groups": groups,
        "hint_codes": direct_codes,
        "city": city,
        "api": {"url": res.url, "status": res.status_code, "error": res.error, "data": res.data},
        "loaded_city_rows": len(rows),
        "count": len(public),
        "stops": public,
    }


def discover_stop(code: str) -> Dict[str, Any]:
    code = stringify(code).strip()
    service_date = current_gtfs_date()
    cache_key = f"{service_date}|{code}"
    if cache_key in STOP_DISCOVERY_CACHE:
        return dict(STOP_DISCOVERY_CACHE[cache_key])
    siri = api_get("/siri_stops/list", {"codes": code, "limit": 10})
    gtfs = api_get("/gtfs_stops/list", {"code": code, "date_from": service_date, "date_to": service_date, "limit": 20})
    gtfs_rows = first_list(gtfs.data) if not gtfs.error else []
    # Fallback for cases where the current-date filter is not loaded yet.
    if not gtfs_rows:
        gtfs = api_get("/gtfs_stops/list", {"code": code, "limit": 20})
        gtfs_rows = first_list(gtfs.data) if not gtfs.error else []
    siri_rows = first_list(siri.data) if not siri.error else []
    gtfs_id = stringify(find_first_key(gtfs_rows[0], ("id", "gtfs_stop_id"))) if gtfs_rows else ""
    siri_id = stringify(find_first_key(siri_rows[0], ("id", "siri_stop_id"))) if siri_rows else ""
    name = stringify(find_first_key(gtfs_rows[0], ("name", "stop_name"))) if gtfs_rows else ""
    city = stringify(find_first_key(gtfs_rows[0], ("city",))) if gtfs_rows else ""
    lat = find_first_key(gtfs_rows[0], ("lat",)) if gtfs_rows else None
    lon = find_first_key(gtfs_rows[0], ("lon",)) if gtfs_rows else None
    info = {
        "code": code,
        "name": name,
        "city": city,
        "gtfs_stop_id": gtfs_id,
        "siri_stop_id": siri_id,
        "lat": lat,
        "lon": lon,
        "service_date": service_date,
        "api": [siri.__dict__, gtfs.__dict__],
        "raw": {"siri": siri.data, "gtfs": gtfs.data},
    }
    STOP_DISCOVERY_CACHE[cache_key] = dict(info)
    return info


def parse_line_filter(text: str) -> List[str]:
    return [x.strip() for x in (text or "").replace(";", ",").split(",") if x.strip()]


def fetch_planned(gtfs_stop_ids: Any, minutes: int, limit: int) -> Tuple[List[Dict[str, Any]], ApiResult]:
    """Fetch planned trips for a stop, with a fast user-case endpoint first.

    v22 tried many date-specific GTFS stop IDs through /gtfs_ride_stops/list.
    When that endpoint returns HTTP 200 + empty rows, the app becomes very slow and
    then shows nothing. v23 first uses the lighter /stop_arrivals/list user-case
    endpoint, which is specifically documented for arrivals at one stop. Only if
    that fails/returns empty does it try a small number of /gtfs_ride_stops/list
    candidates as a fallback.
    """
    if isinstance(gtfs_stop_ids, str):
        candidates = [x.strip() for x in gtfs_stop_ids.split(",") if x.strip()]
    else:
        candidates = [stringify(x).strip() for x in (gtfs_stop_ids or []) if stringify(x).strip()]

    unique_candidates: List[str] = []
    seen = set()
    for item in candidates:
        if item and item not in seen:
            seen.add(item)
            unique_candidates.append(item)

    minutes = max(15, int(minutes or 90))
    limit = max(20, int(limit or 60))
    attempts: List[Dict[str, Any]] = []
    last_status = 0
    first_error: Optional[str] = None

    # 1) Fast path: user-case endpoint. Do not try dozens of stale date-specific IDs.
    # It accepts one gtfs_stop_id and returns planned arrivals for that stop.
    for stop_id in unique_candidates[:8]:
        res = api_get("/stop_arrivals/list", {"gtfs_stop_id": stop_id, "limit": limit}, retries=1)
        rows = first_list(res.data) if not res.error else []
        last_status = res.status_code
        if res.error:
            first_error = first_error or res.error
        attempts.append({
            "endpoint": "/stop_arrivals/list",
            "candidate_gtfs_stop_id": stop_id,
            "url": res.url,
            "status_code": res.status_code,
            "error": res.error,
            "row_count": len(rows),
        })
        if rows:
            for row in rows:
                row["_source_endpoint"] = "/stop_arrivals/list"
                row["_candidate_gtfs_stop_id"] = stop_id
            res.data = rows
            try:
                setattr(res, "attempts", attempts)  # type: ignore[attr-defined]
            except Exception:
                pass
            return rows, res

    # 2) Fallback: raw GTFS ride-stops. Limit the candidate explosion.
    # This is useful when it works because it returns richer ride/route fields.
    now = now_local()
    now_utc = now.astimezone(timezone.utc)
    windows: List[Tuple[str, datetime, datetime]] = [
        ("utc_wide", now_utc - timedelta(minutes=45), now_utc + timedelta(minutes=max(minutes, 240))),
        ("local_fallback", now - timedelta(minutes=15), now + timedelta(minutes=minutes)),
    ]

    for stop_id in unique_candidates[:5]:
        for label, start, end in windows:
            if label.startswith("utc"):
                start_s = iso_utc(start)
                end_s = iso_utc(end)
            else:
                start_s = start.replace(microsecond=0).isoformat(timespec="seconds")
                end_s = end.replace(microsecond=0).isoformat(timespec="seconds")
            res = api_get("/gtfs_ride_stops/list", {
                "gtfs_stop_ids": stop_id,
                "arrival_time_from": start_s,
                "arrival_time_to": end_s,
                "limit": limit,
            }, retries=1)
            rows = first_list(res.data) if not res.error else []
            last_status = res.status_code
            if res.error:
                first_error = first_error or res.error
            attempts.append({
                "endpoint": "/gtfs_ride_stops/list",
                "candidate_gtfs_stop_id": stop_id,
                "window": label,
                "url": res.url,
                "status_code": res.status_code,
                "error": res.error,
                "row_count": len(rows),
            })
            if rows:
                for row in rows:
                    row["_source_endpoint"] = "/gtfs_ride_stops/list"
                    row["_candidate_gtfs_stop_id"] = stop_id
                res.data = rows
                try:
                    setattr(res, "attempts", attempts)  # type: ignore[attr-defined]
                except Exception:
                    pass
                return rows, res

    diag = {
        "message": "No planned rows returned by /stop_arrivals/list or the bounded /gtfs_ride_stops/list fallback.",
        "candidate_gtfs_stop_ids": unique_candidates,
        "attempts": attempts,
        "hint": "If SIRI returns rows but planned is empty, keep SIRI-visible fallback rows instead of showing an empty app.",
    }
    summary = ApiResult(
        "/stop_arrivals/list + /gtfs_ride_stops/list attempts",
        " | ".join(a["url"] for a in attempts[:4]) + (" | ..." if len(attempts) > 4 else ""),
        diag,
        last_status or 0,
        first_error,
    )
    return [], summary

def parse_planned(row: Dict[str, Any]) -> Dict[str, Any]:
    """Normalize both /gtfs_ride_stops/list and /stop_arrivals/list rows."""
    arrival = find_first_key(row, (
        "arrival_time", "gtfs_ride_stop__arrival_time", "actual_arrival_time",
        "expected_arrival_time", "aimed_arrival_time", "scheduled_arrival_time",
        "planned_arrival_time", "departure_time", "planned_time"
    ))
    start = find_first_key(row, ("gtfs_ride__start_time", "planned_start_time", "start_time"))
    line = stringify(find_first_key(row, (
        "gtfs_route__route_short_name", "route_short_name", "line_short_name",
        "published_line_name", "line_number", "line_ref"
    )))
    route_long = stringify(find_first_key(row, (
        "gtfs_route__route_long_name", "route_long_name", "route_name", "destination_name", "headsign"
    )))
    agency = stringify(find_first_key(row, ("gtfs_route__agency_name", "agency_name", "operator_name")))
    line_ref = stringify(find_first_key(row, ("gtfs_route__line_ref", "line_ref")))
    operator_ref = stringify(find_first_key(row, ("gtfs_route__operator_ref", "operator_ref")))
    route_mkt = stringify(find_first_key(row, ("gtfs_route__route_mkt", "route_mkt")))
    direction = stringify(find_first_key(row, ("gtfs_route__route_direction", "route_direction")))
    alternative = stringify(find_first_key(row, ("gtfs_route__route_alternative", "route_alternative")))
    ride_id = stringify(find_first_key(row, ("gtfs_ride_id", "gtfs_ride_stop__gtfs_ride_id", "ride_id")))
    journey_ref = stringify(find_first_key(row, ("gtfs_ride__journey_ref", "journey_ref")))
    stop_name = stringify(find_first_key(row, ("gtfs_stop__name", "stop_name", "name")))
    stop_code = stringify(find_first_key(row, ("gtfs_stop__code", "stop_code", "code")))
    lat = find_first_key(row, ("gtfs_stop__lat", "stop_lat", "lat"))
    lon = find_first_key(row, ("gtfs_stop__lon", "stop_lon", "lon"))
    return {
        "kind": "planned",
        "line": line or "?",
        "scheduled_time": fmt_time(arrival),
        "arrival_raw": arrival,
        "minutes": minutes_until(arrival),
        "route_long_name": route_long,
        "agency": agency,
        "line_ref": line_ref,
        "operator_ref": operator_ref,
        "route_mkt": route_mkt,
        "route_direction": direction,
        "route_alternative": alternative,
        "gtfs_ride_id": ride_id,
        "gtfs_ride_start": start,
        "gtfs_ride_start_time": fmt_time(start),
        "journey_ref": journey_ref,
        "stop_name": stop_name,
        "stop_code": stop_code,
        "lat": lat,
        "lon": lon,
        "source_endpoint": stringify(row.get("_source_endpoint")),
        "raw": row,
    }


def siri_only_row(s: Dict[str, Any], idx: int) -> Dict[str, Any]:
    """Create a visible row from SIRI when planned GTFS is unavailable."""
    possible = [stringify(x) for x in (s.get("possible_lines") or []) if stringify(x)]
    line = possible[0] if possible else stringify(s.get("line") or "SIRI")
    t_raw = s.get("scheduled_start_raw")
    row = {
        "kind": "siri_only",
        "line": line or "SIRI",
        "scheduled_time": fmt_time(t_raw),
        "arrival_raw": t_raw,
        "minutes": minutes_until(t_raw),
        "route_long_name": "SIRI-only row - planned GTFS unavailable",
        "agency": "",
        "line_ref": stringify(s.get("line_ref")),
        "operator_ref": stringify(s.get("operator_ref")),
        "route_mkt": "",
        "route_direction": "",
        "route_alternative": "",
        "gtfs_ride_id": "",
        "gtfs_ride_start": t_raw,
        "gtfs_ride_start_time": fmt_time(t_raw),
        "journey_ref": stringify(s.get("journey_ref")),
        "stop_name": "",
        "stop_code": "",
        "lat": None,
        "lon": None,
        "status": "ufo" if not s.get("public_line_found") else "siri",
        "emoji": "🛸" if not s.get("public_line_found") else "🚌",
        "label": "SIRI only" if s.get("public_line_found") else "Unidentified SIRI",
        "trust": 45 if not s.get("public_line_found") else 58,
        "why": "SIRI returned a trip/vehicle, but planned GTFS rows were empty for this stop/time window.",
        "advice": "Check manually",
        "advice_short": "Check",
        "action": "unknown",
        "action_symbol": "?",
        "siri_match": s,
        "siri": siri_summary_for_match(s),
        "route_warning": "Planned GTFS unavailable - this row is based on SIRI only.",
        "destination_validation": {"valid": True, "state": "siri_only", "reason": "No planned GTFS row to validate."},
        "raw": s.get("raw") or s,
    }
    return row

def fetch_siri_ride_stops(siri_stop_id: str, limit: int, use_time_filter: bool = False, minutes_back: int = 240,
                          minutes_forward: int = 90) -> Tuple[List[Dict[str, Any]], ApiResult]:
    params: Dict[str, Any] = {"siri_stop_ids": siri_stop_id, "limit": limit}
    if use_time_filter:
        now = now_local()
        # Only SIRI time filters. Do not add gtfs_date filters because many useful rows have GTFS fields null.
        params["siri_ride__scheduled_start_time_from"] = (now - timedelta(minutes=minutes_back)).isoformat(
            timespec="seconds")
        params["siri_ride__scheduled_start_time_to"] = (now + timedelta(minutes=minutes_forward)).isoformat(
            timespec="seconds")
    res = api_get("/siri_ride_stops/list", params)
    rows = first_list(res.data) if not res.error else []
    return rows, res


def enrich_siri_route(route_id: str) -> Dict[str, Any]:
    route_id = stringify(route_id)
    if not route_id:
        return {}
    if route_id in SIRI_ROUTE_CACHE:
        return SIRI_ROUTE_CACHE[route_id]
    res = api_get("/siri_routes/get", {"id": route_id})
    data: Dict[str, Any] = {}
    if not res.error and isinstance(res.data, dict):
        data = res.data
    # SIRI route objects usually contain only line_ref/operator_ref. The public bus
    # number comes from the matching GTFS route for the same date/ref/operator.
    data = dict(data or {})
    data["_lookup_url"] = res.url
    data["_lookup_error"] = res.error
    SIRI_ROUTE_CACHE[route_id] = data
    return data


def lookup_public_gtfs_route(line_ref: Any, operator_ref: Any) -> Dict[str, Any]:
    """Map SIRI line_ref/operator_ref back to public GTFS route_short_name.

    The Open Bus schema exposes SIRI routes as id + line_ref + operator_ref.
    The human bus number, e.g. 36 or 56, lives in the GTFS route table as
    route_short_name. This function bridges them.
    """
    line_ref_s = stringify(line_ref)
    operator_ref_s = stringify(operator_ref)
    if not line_ref_s or not operator_ref_s:
        return {}
    service_date = current_gtfs_date()
    cache_key = f"{service_date}|{line_ref_s}|{operator_ref_s}"
    if cache_key in GTFS_ROUTE_BY_LINE_OPERATOR_CACHE:
        return GTFS_ROUTE_BY_LINE_OPERATOR_CACHE[cache_key]

    params = {
        "date_from": service_date,
        "date_to": service_date,
        "line_refs": line_ref_s,
        "operator_refs": operator_ref_s,
        "limit": 50,
    }
    res = api_get("/gtfs_routes/list", params, retries=1)
    rows = first_list(res.data) if not res.error else []

    # Fallback if current service date is not loaded yet.
    if not rows:
        res = api_get("/gtfs_routes/list", {"line_refs": line_ref_s, "operator_refs": operator_ref_s, "limit": 50},
                      retries=1)
        rows = first_list(res.data) if not res.error else []

    public_lines: List[str] = []
    route_names: List[str] = []
    for row in rows:
        short = stringify(row.get("route_short_name"))
        long_name = stringify(row.get("route_long_name"))
        if short and short not in public_lines:
            public_lines.append(short)
        if long_name and long_name not in route_names:
            route_names.append(long_name)

    info = {
        "line_ref": line_ref_s,
        "operator_ref": operator_ref_s,
        "public_lines": public_lines,
        "route_names": route_names[:6],
        "rows_count": len(rows),
        "api": res.__dict__,
        "rows_preview": rows[:5],
    }
    GTFS_ROUTE_BY_LINE_OPERATOR_CACHE[cache_key] = info
    return info


def parse_siri(row: Dict[str, Any], enrich: bool = True) -> Dict[str, Any]:
    route_id = stringify(row.get("siri_ride__siri_route_id") or row.get("siri_route_id") or row.get("siri_route__id"))
    route_info = enrich_siri_route(route_id) if enrich else {}

    direct_line = stringify(find_first_key(row, (
        "gtfs_route__route_short_name", "route_short_name", "published_line_name", "line_number"
    )))

    line_ref = stringify(find_first_key(row, ("siri_route__line_ref", "gtfs_route__line_ref")))
    operator_ref = stringify(find_first_key(row, ("siri_route__operator_ref", "gtfs_route__operator_ref")))
    if not line_ref:
        line_ref = stringify(find_first_key(route_info, ("line_ref", "siri_route__line_ref")))
    if not operator_ref:
        operator_ref = stringify(find_first_key(route_info, ("operator_ref", "siri_route__operator_ref")))

    gtfs_lookup = lookup_public_gtfs_route(line_ref, operator_ref) if enrich and line_ref and operator_ref else {}
    possible_lines = []
    if direct_line:
        possible_lines.append(direct_line)
    for item in gtfs_lookup.get("public_lines", []) or []:
        if item and item not in possible_lines:
            possible_lines.append(item)

    if possible_lines:
        display_line = "/".join(possible_lines[:4])
        public_line_found = True
        resolution = "direct GTFS fields" if direct_line else "SIRI line_ref/operator_ref -> GTFS route"
    elif line_ref:
        display_line = f"line_ref:{line_ref}"
        public_line_found = False
        resolution = "SIRI route only - public number unresolved"
    else:
        display_line = f"SIRI:{route_id}" if route_id else "SIRI:?"
        public_line_found = False
        resolution = "raw SIRI id only"

    scheduled_start = row.get("siri_ride__scheduled_start_time") or row.get("scheduled_start_time")
    vehicle = stringify(row.get("siri_ride__vehicle_ref") or row.get("vehicle_ref"))
    journey = stringify(row.get("siri_ride__journey_ref") or row.get("journey_ref"))
    return {
        "kind": "siri",
        "line": display_line,
        "possible_lines": possible_lines,
        "public_line_found": public_line_found,
        "line_resolution_source": resolution,
        "line_ref": line_ref,
        "operator_ref": operator_ref,
        "siri_route_id": route_id,
        "scheduled_start_raw": scheduled_start,
        "scheduled_start_time": fmt_time(scheduled_start),
        "minutes_from_start": minutes_until(scheduled_start),
        "vehicle_ref": vehicle,
        "journey_ref": journey,
        "order": row.get("order"),
        "siri_ride_id": stringify(row.get("siri_ride_id")),
        "route_lookup": route_info,
        "gtfs_route_lookup": gtfs_lookup,
        "raw": row,
    }


def fetch_ride_stops_for_path(gtfs_ride_id: str, limit: int = 300) -> Tuple[List[Dict[str, Any]], ApiResult]:
    """Fetch all stops for one GTFS ride and use them as an approximate route polyline.

    Open Bus does not expose GTFS shapes in the public Stride API, but /gtfs_ride_stops/list
    can return the stop sequence for a single ride. This is enough for a first visual route line.
    """
    ride_id = stringify(gtfs_ride_id)
    if not ride_id:
        return [], ApiResult("cache", "no ride id", [], 0, "missing gtfs_ride_id")
    if ride_id in RIDE_STOPS_CACHE:
        return RIDE_STOPS_CACHE[ride_id], ApiResult("cache", f"ride {ride_id}", RIDE_STOPS_CACHE[ride_id], 200, None)
    res = api_get("/gtfs_ride_stops/list", {"gtfs_ride_ids": ride_id, "limit": limit}, retries=1)
    rows = first_list(res.data) if not res.error else []
    rows.sort(key=lambda r: int(r.get("stop_sequence") or r.get("gtfs_ride_stop__stop_sequence") or 0))
    RIDE_STOPS_CACHE[ride_id] = rows
    return rows, res


def stop_point_from_ride_row(row: Dict[str, Any]) -> Optional[Dict[str, Any]]:
    lat = row.get("gtfs_stop__lat") or row.get("lat")
    lon = row.get("gtfs_stop__lon") or row.get("lon")
    if lat in (None, "") or lon in (None, ""):
        return None
    try:
        return {
            "lat": float(lat),
            "lon": float(lon),
            "name": stringify(row.get("gtfs_stop__name") or row.get("name")),
            "code": stringify(row.get("gtfs_stop__code") or row.get("code")),
            "gtfs_stop_id": stringify(find_first_key(row, ("gtfs_stop_id", "gtfs_stop__id", "id"))),
            "sequence": int(row.get("stop_sequence") or row.get("gtfs_ride_stop__stop_sequence") or 0),
            "arrival": row.get("arrival_time") or row.get("gtfs_ride_stop__arrival_time"),
        }
    except Exception:
        return None


def build_route_path_for_planned(planned_row: Dict[str, Any]) -> Tuple[Dict[str, Any], ApiResult]:
    ride_id = planned_row.get("gtfs_ride_id")
    raw_rows, res = fetch_ride_stops_for_path(ride_id)
    points = [p for p in (stop_point_from_ride_row(r) for r in raw_rows) if p]
    # identify the origin stop's point in the timetable, when possible
    origin_code = stringify(planned_row.get("stop_code"))
    origin_index = None
    for i, pt in enumerate(points):
        if stringify(pt.get("code")) == origin_code:
            origin_index = i
            break
    return {
        "gtfs_ride_id": ride_id,
        "line": planned_row.get("line"),
        "journey_ref": planned_row.get("journey_ref"),
        "route_long_name": planned_row.get("route_long_name"),
        "agency": planned_row.get("agency"),
        "origin_index": origin_index,
        "points": points,
        "point_count": len(points),
    }, res


def route_variant_key(planned_row: Dict[str, Any], dest_code: str) -> str:
    """Small cache key for destination validation.

    We validate by route variant rather than every departure. This keeps API load low
    while still catching the common mistake: filtering by a line that passes the source
    stop but does not continue toward the selected destination.
    """
    return "|".join([
        stringify(dest_code),
        stringify(planned_row.get("line")),
        stringify(planned_row.get("route_mkt")),
        stringify(planned_row.get("route_direction")),
        stringify(planned_row.get("route_alternative")),
        stringify(planned_row.get("agency")),
    ])


def validate_destination_for_planned(planned_row: Dict[str, Any], dest_code: str) -> Dict[str, Any]:
    """Return whether the selected destination is reachable after the origin stop.

    Validation uses /gtfs_ride_stops/list for one representative ride and caches by
    public line + route variant. If the ride path cannot be loaded, the row is kept
    but marked as unvalidated rather than hidden.
    """
    dest_code = stringify(dest_code).strip()
    if not dest_code:
        return {"valid": True, "state": "no_destination", "reason": "No destination stop selected."}
    key = route_variant_key(planned_row, dest_code)
    if key in DESTINATION_VALIDATION_CACHE:
        return dict(DESTINATION_VALIDATION_CACHE[key])

    path, res = build_route_path_for_planned(planned_row)
    points = path.get("points") or []
    origin_code = stringify(planned_row.get("stop_code"))
    origin_index = path.get("origin_index")
    if origin_index is None:
        for i, pt in enumerate(points):
            if stringify(pt.get("code")) == origin_code:
                origin_index = i
                break
    dest_indices = [i for i, pt in enumerate(points) if stringify(pt.get("code")) == dest_code]

    if not points:
        out = {
            "valid": True,
            "state": "unknown",
            "reason": "Could not load the GTFS ride-stop path, so this row was kept.",
            "url": res.url,
            "error": res.error,
        }
    elif origin_index is None:
        out = {
            "valid": True,
            "state": "unknown_origin",
            "reason": "The origin stop was not found in the loaded ride path, so this row was kept.",
            "url": res.url,
            "point_count": len(points),
        }
    elif not dest_indices:
        out = {
            "valid": False,
            "state": "destination_missing",
            "reason": f"Destination stop {dest_code} was not found on this line/direction after loading the ride path.",
            "url": res.url,
            "origin_index": origin_index,
            "point_count": len(points),
        }
    else:
        next_dest = min((i for i in dest_indices if i > origin_index), default=None)
        if next_dest is None:
            out = {
                "valid": False,
                "state": "destination_before_origin",
                "reason": f"Destination stop {dest_code} exists on this ride, but not after the selected origin stop.",
                "url": res.url,
                "origin_index": origin_index,
                "dest_indices": dest_indices,
                "point_count": len(points),
            }
        else:
            out = {
                "valid": True,
                "state": "valid",
                "reason": f"Destination stop {dest_code} appears after the selected origin stop on this ride path.",
                "url": res.url,
                "origin_index": origin_index,
                "dest_index": next_dest,
                "point_count": len(points),
            }
    DESTINATION_VALIDATION_CACHE[key] = dict(out)
    return out


def interpolate_between(a: Dict[str, Any], b: Dict[str, Any], t: float) -> Tuple[float, float]:
    t = max(0.0, min(1.0, t))
    return float(a["lat"]) + (float(b["lat"]) - float(a["lat"])) * t, float(a["lon"]) + (
                float(b["lon"]) - float(a["lon"])) * t


def inferred_position_on_route(path: Dict[str, Any], planned_row: Dict[str, Any]) -> Optional[Tuple[float, float, str]]:
    """Approximate schedule-only bus location along the ride stop sequence.

    This is deliberately labeled as inferred/ghost. It uses timetable stops, not true GPS.
    """
    points = path.get("points") or []
    if len(points) < 2:
        return None
    now = now_local()
    origin_index = path.get("origin_index")
    arrival_at_origin = parse_dt(planned_row.get("arrival_raw"))
    trip_start = parse_dt(planned_row.get("gtfs_ride_start"))
    if origin_index is None:
        # Fallback: place somewhere near the first third before the destination stop.
        idx = max(0, min(len(points) - 2, len(points) // 3))
        return float(points[idx]["lat"]), float(points[idx]["lon"]), "inferred from route stops"
    if not arrival_at_origin or not trip_start or arrival_at_origin <= trip_start:
        # Fallback: place two stops before origin, if possible.
        idx = max(0, min(origin_index, len(points) - 1) - 2)
        return float(points[idx]["lat"]), float(points[idx]["lon"]), "inferred near origin stop"
    ratio = (now - trip_start).total_seconds() / (arrival_at_origin - trip_start).total_seconds()
    # If it should not yet have reached origin, place between start and origin.
    if ratio <= 1.0:
        segment_count = max(1, origin_index)
        virtual_pos = max(0.0, min(float(segment_count), ratio * segment_count))
        idx = int(min(segment_count - 1, math.floor(virtual_pos)))
        frac = virtual_pos - idx
        lat, lon = interpolate_between(points[idx], points[idx + 1], frac)
        return lat, lon, "schedule-only position before origin"
    # If scheduled time has passed, place it at/after origin but keep ghost labeling.
    next_idx = min(len(points) - 1, origin_index + 1)
    lat, lon = interpolate_between(points[origin_index], points[next_idx], min(1.0, ratio - 1.0))
    return lat, lon, "schedule-only position after origin"


def route_color(line: str) -> str:
    palette = ["#0b67d1", "#15803d", "#b77900", "#b91c1c", "#6d28d9", "#0891b2", "#be185d"]
    try:
        idx = abs(hash(str(line))) % len(palette)
        return palette[idx]
    except Exception:
        return palette[0]


def simple_distance_m(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    # Haversine approximation.
    r = 6371000.0
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dp = math.radians(lat2 - lat1)
    dl = math.radians(lon2 - lon1)
    a = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return 2 * r * math.atan2(math.sqrt(a), math.sqrt(1 - a))


def siri_match_for_planned(planned: Dict[str, Any], siri_records: List[Dict[str, Any]]) -> Optional[Dict[str, Any]]:
    line = stringify(planned.get("line"))
    start_dt = parse_dt(planned.get("gtfs_ride_start"))
    planned_line_ref = stringify(planned.get("line_ref"))
    planned_operator_ref = stringify(planned.get("operator_ref"))
    best: Optional[Tuple[int, Dict[str, Any]]] = None
    for s in siri_records:
        score = 0
        possible_lines = [stringify(x) for x in (s.get("possible_lines") or []) if stringify(x)]
        if line and line in possible_lines:
            score += 65
        elif s.get("public_line_found") and stringify(s.get("line")) == line:
            score += 50
        if planned_line_ref and planned_line_ref == stringify(s.get("line_ref")):
            score += 35
        if planned_operator_ref and planned_operator_ref == stringify(s.get("operator_ref")):
            score += 15
        # Journey refs are often not identical; if some numeric core appears in both, add weak evidence.
        pj = stringify(planned.get("journey_ref"))
        sj = stringify(s.get("journey_ref"))
        pj_nums = re.findall(r"\d{5,}", pj)
        sj_nums = re.findall(r"\d{5,}", sj)
        if pj and sj and (pj in sj or sj in pj):
            score += 80
        elif pj_nums and sj_nums and set(pj_nums) & set(sj_nums):
            score += 40
        sdt = parse_dt(s.get("scheduled_start_raw"))
        if start_dt and sdt:
            diff = abs(int((sdt - start_dt).total_seconds() / 60))
            if diff <= 5:
                score += 30
            elif diff <= 20:
                score += 12
            elif diff <= 60:
                score += 3
        if s.get("vehicle_ref"):
            score += 8
        if score > 0 and (best is None or score > best[0]):
            best = (score, s)
    return best[1] if best and best[0] >= 25 else None


def status_for(planned: Dict[str, Any], siri_match: Optional[Dict[str, Any]], allowed_lines: List[str]) -> Dict[
    str, Any]:
    minutes = planned.get("minutes")
    line = planned.get("line", "?")
    if allowed_lines and line not in allowed_lines:
        return {"hide": True}
    if siri_match and siri_match.get("public_line_found"):
        status = "likely"
        emoji = "🙂"
        label = "Likely real"
        why = "Planned arrival exists and a matching SIRI trip/vehicle was found."
        trust = 78
    elif siri_match:
        status = "ufo"
        emoji = "🛸"
        label = "Live but unidentified"
        why = "A SIRI live trip exists, but it could not be confidently mapped to the public line."
        trust = 55
    else:
        status = "ghost"
        emoji = "👻"
        label = "Schedule only"
        why = "Planned arrival exists, but no matching live proof was found yet."
        trust = 35
    if isinstance(minutes, int):
        if status == "ghost" and minutes <= 6:
            action = "stop"
            action_symbol = "🛑 STOP"
            advice = "Don’t run"
            advice_short = "Don’t run"
        elif minutes <= 2:
            action = "run"
            action_symbol = "🏃 RUN"
            advice = "Run now"
            advice_short = "Run"
        elif minutes <= 10:
            action = "walk"
            action_symbol = "🚶 WALK"
            advice = "Walk normally"
            advice_short = "Walk"
        elif minutes <= 25:
            action = "wait"
            action_symbol = "⏳ WAIT"
            advice = "Wait / prepare"
            advice_short = "Wait"
        else:
            action = "wait"
            action_symbol = "⏳ WAIT"
            advice = "Too early"
            advice_short = "Wait"
    else:
        action = "unknown"
        action_symbol = "?"
        advice = "Unknown"
        advice_short = "Unknown"
    return {
        "hide": False,
        "status": status,
        "emoji": emoji,
        "label": label,
        "trust": trust,
        "why": why,
        "advice": advice,
        "advice_short": advice_short,
        "action": action,
        "action_symbol": action_symbol,
    }


def jitter_point(base_lat: float, base_lon: float, index: int, radius_m: float = 250.0) -> Tuple[float, float]:
    angle = (index * 137.5) * math.pi / 180.0
    dlat = (math.cos(angle) * radius_m) / 111_320.0
    dlon = (math.sin(angle) * radius_m) / (111_320.0 * math.cos(math.radians(base_lat)))
    return base_lat + dlat, base_lon + dlon


def fetch_vehicle_locations(vehicle_refs: List[str], limit: int = 200) -> Tuple[
    List[Dict[str, Any]], List[ApiResult], Dict[str, Any]]:
    """Fetch live vehicle locations for the matched SIRI vehicles.

    The previous version queried a broad recent slice and then filtered locally.
    That can miss the exact vehicle because the API is limited by default. The
    Open Bus schema exposes siri_ride__vehicle_ref on /siri_vehicle_locations/list,
    so v13 queries each visible vehicle directly and stores diagnostics per ref.
    """
    now = now_local()
    refs: List[str] = []
    for v in vehicle_refs:
        ref = stringify(v).strip()
        if ref and ref not in refs:
            refs.append(ref)
    # Keep this bounded because every ref is a direct API request.
    refs = refs[:12]
    results: List[ApiResult] = []
    found: List[Dict[str, Any]] = []
    diagnostics: Dict[str, Any] = {}

    for ref in refs:
        attempts = [
            {
                "siri_ride__vehicle_ref": ref,
                "recorded_at_time_from": (now - timedelta(minutes=75)).isoformat(timespec="seconds"),
                "recorded_at_time_to": (now + timedelta(minutes=5)).isoformat(timespec="seconds"),
                "limit": 5,
                "order_by": "recorded_at_time desc",
            },
            {
                "siri_ride__vehicle_ref": ref,
                "limit": 5,
                "order_by": "id desc",
            },
        ]
        ref_rows: List[Dict[str, Any]] = []
        ref_attempts: List[Dict[str, Any]] = []
        for params in attempts:
            res = api_get("/siri_vehicle_locations/list", params)
            results.append(res)
            rows = first_list(res.data) if not res.error else []
            # Defensive local filter in case the API ignores an unsupported filter.
            rows = [r for r in rows if stringify(find_first_key(r, (
            "vehicle_ref", "siri_ride__vehicle_ref", "siri_vehicle_location__vehicle_ref"))) == ref]
            ref_attempts.append({
                "url": res.url,
                "status_code": res.status_code,
                "error": res.error,
                "rows_after_filter": len(rows),
            })
            if rows:
                # Prefer most recent record when a timestamp exists.
                rows.sort(key=lambda r: parse_dt(find_first_key(r, (
                "recorded_at_time", "siri_vehicle_location__recorded_at_time",
                "nearest_siri_vehicle_location__recorded_at_time"))) or datetime.min.replace(tzinfo=timezone.utc),
                          reverse=True)
                ref_rows = rows
                break
        if ref_rows:
            found.extend(ref_rows[:1])
            diagnostics[ref] = {"found": True, "attempts": ref_attempts, "row_preview": ref_rows[:1]}
        else:
            diagnostics[ref] = {"found": False, "attempts": ref_attempts,
                                "reason": "No rows returned by /siri_vehicle_locations/list for this vehicle ref."}
    return found, results, diagnostics


def vehicle_location_public(row: Dict[str, Any]) -> Optional[Dict[str, Any]]:
    """Normalize a SIRI vehicle location row to a small frontend-friendly object."""
    if not row:
        return None
    lat = find_first_key(row, (
    "lat", "lon_lat__lat", "location__lat", "nearest_siri_vehicle_location__lat", "siri_vehicle_location__lat"))
    lon = find_first_key(row, (
    "lon", "lon_lat__lon", "location__lon", "nearest_siri_vehicle_location__lon", "siri_vehicle_location__lon"))
    if lat in (None, "") or lon in (None, ""):
        return None
    try:
        lat_f = float(lat)
        lon_f = float(lon)
    except (TypeError, ValueError):
        return None
    ref = stringify(
        find_first_key(row, ("vehicle_ref", "siri_ride__vehicle_ref", "siri_vehicle_location__vehicle_ref")))
    recorded = stringify(find_first_key(row, (
    "recorded_at_time", "siri_vehicle_location__recorded_at_time", "nearest_siri_vehicle_location__recorded_at_time")))
    return {
        "lat": lat_f,
        "lon": lon_f,
        "vehicle_ref": ref,
        "recorded_at_time": recorded,
        "recorded_time": fmt_time(recorded) if recorded else "",
        "raw": row,
    }


def siri_summary_for_match(sm: Optional[Dict[str, Any]]) -> Dict[str, Any]:
    if not sm:
        return {
            "has_siri": False,
            "line": "",
            "vehicle_ref": "",
            "route_id": "",
            "journey_ref": "",
            "text": "No matching SIRI trip found yet.",
            "detail": "Schedule-only at this moment.",
        }
    possible = ", ".join([stringify(x) for x in (sm.get("possible_lines") or []) if stringify(x)])
    line = stringify(sm.get("line") or possible or "")
    vehicle = stringify(sm.get("vehicle_ref"))
    route_id = stringify(sm.get("siri_route_id"))
    journey = stringify(sm.get("journey_ref"))
    source = stringify(sm.get("line_resolution_source"))
    text_bits = []
    if line:
        text_bits.append(f"SIRI line {line}")
    if vehicle:
        text_bits.append(f"vehicle {vehicle}")
    if route_id:
        text_bits.append(f"route {route_id}")
    text = " | ".join(text_bits) if text_bits else "SIRI trip found, identity unclear."
    detail = f"{source}. Journey {journey}".strip() if source or journey else "SIRI trip exists."
    return {
        "has_siri": True,
        "line": line,
        "possible_lines": sm.get("possible_lines") or [],
        "public_line_found": bool(sm.get("public_line_found")),
        "vehicle_ref": vehicle,
        "route_id": route_id,
        "journey_ref": journey,
        "scheduled_start_time": sm.get("scheduled_start_time"),
        "line_ref": sm.get("line_ref"),
        "operator_ref": sm.get("operator_ref"),
        "source": source,
        "text": text,
        "detail": detail,
    }



def stop_from_info(info: Dict[str, Any], source: str = "discovered") -> Dict[str, Any]:
    """Normalize a discover_stop() dictionary to the public stop shape used by the UI."""
    return {
        "code": stringify(info.get("code")),
        "stop_code": stringify(info.get("code")),
        "gtfs_stop_id": stringify(info.get("gtfs_stop_id")),
        "siri_stop_id": stringify(info.get("siri_stop_id")),
        "name": stringify(info.get("name")) or stringify(info.get("code")),
        "label": stringify(info.get("name")) or stringify(info.get("code")),
        "city": stringify(info.get("city")) or DEFAULT_CITY,
        "lat": info.get("lat"),
        "lon": info.get("lon"),
        "source": source,
    }


def nearest_stops_to_point(city: str, lat: Any, lon: Any, radius_m: int = 650, limit: int = 8) -> List[Dict[str, Any]]:
    """Return nearest known GTFS stops around a point from the cached city stop list.

    This is the first Google/Waze-like layer: the user can search an address/place,
    and the app proposes nearby bus stops instead of forcing an exact stop code.
    """
    try:
        lat_f = float(lat)
        lon_f = float(lon)
    except Exception:
        return []
    rows, _ = fetch_city_stops(city or DEFAULT_CITY, 50000)
    candidates: List[Tuple[float, Dict[str, Any]]] = []
    seen = set()
    for row in rows:
        stop = stop_row_to_public(row)
        code = stringify(stop.get("code"))
        if not code or code in seen or stop.get("lat") in (None, "") or stop.get("lon") in (None, ""):
            continue
        try:
            slat = float(stop["lat"])
            slon = float(stop["lon"])
        except Exception:
            continue
        dist = simple_distance_m(lat_f, lon_f, slat, slon)
        if dist <= max(120, radius_m):
            stop["distance_m"] = int(dist)
            stop["source"] = "nearest stop"
            candidates.append((dist, stop))
            seen.add(code)
    candidates.sort(key=lambda x: x[0])
    return [s for _, s in candidates[:max(1, limit)]]


def planned_lines_for_stop(stop: Dict[str, Any], minutes: int, limit: int) -> Dict[str, Any]:
    """Fetch planned departures for a stop and summarize the public line set.

    Cached by service date + stop code because route correction can test several nearby
    stop candidates. This keeps the correction feature useful without hammering the API.
    """
    code = stringify(stop.get("code") or stop.get("stop_code")).strip()
    if not code:
        return {"stop": stop, "lines": set(), "planned": [], "error": "missing stop code"}
    cache_key = f"{current_gtfs_date()}|{code}|{int(minutes or 90)}|{int(limit or 60)}"
    if cache_key in PLANNED_LINES_CACHE:
        cached = dict(PLANNED_LINES_CACHE[cache_key])
        cached["lines"] = set(cached.get("lines") or [])
        return cached

    info = discover_stop(code)
    stop_norm = stop_from_info(info, "planned-lines")
    # Preserve coordinates/source from a nearby/address candidate if discover_stop has no location.
    for key in ("lat", "lon", "distance_m", "source"):
        if stop_norm.get(key) in (None, "") and stop.get(key) not in (None, ""):
            stop_norm[key] = stop.get(key)

    gtfs_candidates, _ = gtfs_stop_id_candidates(code, stringify(stop.get("gtfs_stop_id")), info)
    raw, res = fetch_planned(gtfs_candidates or [stringify(stop.get("gtfs_stop_id"))], max(30, minutes), max(40, limit))
    planned_all = [parse_planned(r) for r in raw]
    planned_future = [p for p in planned_all if p.get("minutes") is None or int(p.get("minutes") or 0) >= -1]
    lines = {stringify(p.get("line")) for p in planned_future if stringify(p.get("line"))}
    out = {"stop": stop_norm, "lines": lines, "planned": planned_future, "api": res.__dict__, "raw_count": len(raw)}
    PLANNED_LINES_CACHE[cache_key] = {**out, "lines": sorted(lines)}
    return out


def route_correction_suggestions(
    origin_info: Dict[str, Any],
    dest_info: Dict[str, Any],
    origin_code: str,
    dest_code: str,
    city: str,
    minutes: int,
    limit: int,
    max_results: int = 6,
) -> Dict[str, Any]:
    """Suggest nearby station corrections when the selected pair looks wrong.

    Typical use-case:
    - user selected a stop on the wrong side of the street
    - origin and destination have the same public line number, but not in this direction
    - exact destination stop has no common direct lines, while a nearby stop does
    """
    origin_stop = stop_from_info(origin_info, "selected origin")
    dest_stop = stop_from_info(dest_info, "selected destination") if dest_info else {"code": stringify(dest_code), "name": stringify(dest_code)}

    origin_candidates: List[Dict[str, Any]] = []
    dest_candidates: List[Dict[str, Any]] = []

    if origin_stop.get("code"):
        origin_stop["distance_m"] = 0
        origin_candidates.append(origin_stop)
    if dest_stop.get("code"):
        dest_stop["distance_m"] = 0
        dest_candidates.append(dest_stop)

    if origin_stop.get("lat") and origin_stop.get("lon"):
        origin_candidates += nearest_stops_to_point(city, origin_stop["lat"], origin_stop["lon"], radius_m=520, limit=6)
    if dest_stop.get("lat") and dest_stop.get("lon"):
        dest_candidates += nearest_stops_to_point(city, dest_stop["lat"], dest_stop["lon"], radius_m=700, limit=8)

    def dedupe(items: List[Dict[str, Any]], cap: int) -> List[Dict[str, Any]]:
        out: List[Dict[str, Any]] = []
        seen = set()
        for s in items:
            code = stringify(s.get("code") or s.get("stop_code"))
            if not code or code in seen:
                continue
            seen.add(code)
            out.append(s)
            if len(out) >= cap:
                break
        return out

    origin_candidates = dedupe(origin_candidates, 4)
    dest_candidates = dedupe(dest_candidates, 7)

    suggestions: List[Dict[str, Any]] = []
    api_checks = 0
    for o in origin_candidates:
        op = planned_lines_for_stop(o, minutes, limit)
        api_checks += 1
        o_lines = set(op.get("lines") or [])
        if not o_lines:
            continue
        for d in dest_candidates:
            if stringify(o.get("code")) == stringify(d.get("code")):
                continue
            dp = planned_lines_for_stop(d, max(minutes + 90, 150), max(limit, 100))
            api_checks += 1
            d_lines = set(dp.get("lines") or [])
            common = o_lines & d_lines
            if not common:
                continue

            valid_lines: List[str] = []
            questionable_lines: List[str] = []
            validation_notes: List[Dict[str, Any]] = []
            for line in sorted(common, key=lambda x: (len(x), x))[:8]:
                sample = next((p for p in op.get("planned", []) if stringify(p.get("line")) == line), None)
                if not sample:
                    continue
                validation = validate_destination_for_planned(sample, stringify(d.get("code")))
                note = {"line": line, "state": validation.get("state"), "reason": validation.get("reason")}
                validation_notes.append(note)
                if validation.get("valid") and validation.get("state") == "valid":
                    valid_lines.append(line)
                else:
                    questionable_lines.append(line)

            if not valid_lines and not questionable_lines:
                continue

            o_dist = int(float(o.get("distance_m") or 0))
            d_dist = int(float(d.get("distance_m") or 0))
            score = len(valid_lines) * 120 + len(questionable_lines) * 45 + len(common) * 8
            score -= int(o_dist / 20) + int(d_dist / 20)
            if stringify(o.get("code")) == stringify(origin_code):
                score += 18
            if stringify(d.get("code")) == stringify(dest_code):
                score += 18
            suggestions.append({
                "score": score,
                "origin": o,
                "destination": d,
                "common_lines": sorted(common, key=lambda x: (len(x), x)),
                "valid_lines": valid_lines,
                "questionable_lines": questionable_lines,
                "validation_notes": validation_notes[:5],
                "origin_walk_m": o_dist,
                "destination_walk_m": d_dist,
                "summary": (
                    f"{len(valid_lines)} validated line(s)" if valid_lines
                    else f"{len(questionable_lines)} questionable direct line(s)"
                ),
            })

    suggestions.sort(key=lambda x: -int(x.get("score") or 0))
    return {
        "generated": bool(suggestions),
        "origin_candidates": len(origin_candidates),
        "destination_candidates": len(dest_candidates),
        "api_checks": api_checks,
        "suggestions": suggestions[:max_results],
    }


def build_route_data(params: Dict[str, Any]) -> Dict[str, Any]:
    origin_code = params.get("origin_code") or DEFAULT_ORIGIN_CODE
    gtfs_stop_id = params.get("gtfs_stop_id") or DEFAULT_ORIGIN_GTFS
    siri_stop_id = params.get("siri_stop_id") or DEFAULT_ORIGIN_SIRI
    dest_code = params.get("dest_code") or DEFAULT_DEST_CODE
    minutes = int(params.get("minutes") or 90)
    limit = int(params.get("limit") or 60)
    allowed_lines = parse_line_filter(params.get("lines") or "")
    use_siri_time_filter = str(params.get("siri_time_filter") or "0") == "1"

    # Resolve origin before planned fetch. The public stop code is stable, but the
    # internal GTFS stop ID can be date-specific. Use the UI value as one candidate,
    # then add current-date candidates discovered from the public stop code.
    origin_info = discover_stop(origin_code)
    gtfs_candidates, gtfs_candidate_results = gtfs_stop_id_candidates(origin_code, gtfs_stop_id, origin_info)
    if gtfs_candidates:
        gtfs_stop_id = gtfs_candidates[0]

    planned_raw, planned_res = fetch_planned(gtfs_candidates or [gtfs_stop_id], minutes, limit)
    planned_all = [parse_planned(r) for r in planned_raw]
    # Do not show buses that already passed the selected source stop. The API can
    # occasionally return old rows because of time-zone/window quirks, so filter again locally.
    planned_future = [p for p in planned_all if p.get("minutes") is None or int(p.get("minutes") or 0) >= -1]

    # v20 route core: before trusting any line filter, find the public line numbers
    # that appear at BOTH selected stations in the same near-future window. This is
    # the minimal useful validation the UI needs: do not show a route just because
    # it passes the source stop. Preferred lines become a preference over the direct
    # common-line set, not a way to force irrelevant buses into the result.
    dest_info_for_common = discover_stop(dest_code) if dest_code else {}
    dest_gtfs_candidates: List[str] = []
    dest_candidate_results: List[ApiResult] = []
    dest_planned_raw: List[Dict[str, Any]] = []
    dest_planned_res: Optional[ApiResult] = None
    dest_planned_all: List[Dict[str, Any]] = []
    dest_planned_future: List[Dict[str, Any]] = []
    origin_lines = {stringify(p.get("line")) for p in planned_future if stringify(p.get("line"))}
    dest_lines: set[str] = set()
    common_lines: set[str] = set()
    common_line_status = "not_checked"
    common_line_message = "Destination station not selected; showing source departures."
    preferred_ignored = False

    if dest_code:
        dest_gtfs_candidates, dest_candidate_results = gtfs_stop_id_candidates(dest_code, "", dest_info_for_common)
        if dest_gtfs_candidates:
            # Destination can be reached after source, so use a wider window for the
            # destination side. This is still one extra planned fetch, not one call per row.
            dest_planned_raw, dest_planned_res = fetch_planned(dest_gtfs_candidates, max(minutes + 90, 150),
                                                               max(limit, 120))
            dest_planned_all = [parse_planned(r) for r in dest_planned_raw]
            dest_planned_future = [p for p in dest_planned_all if
                                   p.get("minutes") is None or int(p.get("minutes") or 0) >= -5]
            dest_lines = {stringify(p.get("line")) for p in dest_planned_future if stringify(p.get("line"))}
            common_lines = origin_lines & dest_lines
            if common_lines:
                common_line_status = "ok"
                common_line_message = "Showing lines that appear at both selected stations. Direction is still checked per line variant."
            else:
                common_line_status = "no_common_lines"
                common_line_message = "No common public line numbers were found between the selected stations in the current time window."
        else:
            common_line_status = "destination_unresolved"
            common_line_message = "Destination GTFS stop ID could not be resolved, so common-line validation is unavailable."

    preferred_set = set(allowed_lines)
    if common_line_status == "ok":
        if preferred_set:
            preferred_common = common_lines & preferred_set
            if preferred_common:
                display_lines = preferred_common
                common_line_message += " Preferred lines were applied inside that direct set."
            else:
                display_lines = common_lines
                preferred_ignored = True
                common_line_message += " Preferred lines did not match the direct set, so they were ignored for this search."
        else:
            display_lines = common_lines
        planned_line_filtered = [p for p in planned_future if stringify(p.get("line")) in display_lines]
    elif common_line_status == "no_common_lines":
        display_lines = set()
        planned_line_filtered = []
    else:
        # Fallback when destination could not be validated. Keep old behavior, but
        # mark it as unvalidated so the user can understand what happened.
        display_lines = preferred_set or origin_lines
        planned_line_filtered = [p for p in planned_future if
                                 not display_lines or stringify(p.get("line")) in display_lines]

    common_line_validation = {
        "status": common_line_status,
        "message": common_line_message,
        "origin_lines": sorted(origin_lines, key=lambda x: (len(x), x)),
        "destination_lines": sorted(dest_lines, key=lambda x: (len(x), x)),
        "common_lines": sorted(common_lines, key=lambda x: (len(x), x)),
        "preferred_lines": allowed_lines,
        "preferred_ignored": preferred_ignored,
        "display_lines": sorted(display_lines, key=lambda x: (len(x), x)) if display_lines else [],
        "origin_raw_count": len(planned_raw),
        "destination_raw_count": len(dest_planned_raw),
        "destination_gtfs_candidates": dest_gtfs_candidates,
    }

    destination_validation = {
        "enabled": bool(dest_code),
        "checked_variants": 0,
        # v19: destination validation is advisory, not destructive. Earlier builds
        # could turn raw planned rows into zero visible rows when validation missed
        # a variant. Keep the trip visible and warn the user instead.
        "removed": 0,
        "invalid_kept": 0,
        "unknown_kept": 0,
        "examples_invalid": [],
        "examples_removed": [],
    }
    planned: List[Dict[str, Any]] = []
    validation_seen_keys = set()
    for p in planned_line_filtered:
        validation = validate_destination_for_planned(p, dest_code) if dest_code else {"valid": True,
                                                                                       "state": "no_destination"}
        p["destination_validation"] = validation
        key = route_variant_key(p, dest_code) if dest_code else ""
        if key and key not in validation_seen_keys:
            validation_seen_keys.add(key)
            destination_validation["checked_variants"] += 1
        if not validation.get("valid", True):
            destination_validation["invalid_kept"] += 1
            p["destination_warning"] = True
            p["destination_warning_text"] = validation.get(
                "reason") or "Destination was not validated for this route variant."
            if len(destination_validation["examples_invalid"]) < 8:
                destination_validation["examples_invalid"].append({
                    "line": p.get("line"),
                    "time": p.get("scheduled_time"),
                    "state": validation.get("state"),
                    "reason": validation.get("reason"),
                })
            # Keep the row visible. The user can decide; this app is still a lab.
        elif validation.get("state", "valid").startswith("unknown"):
            destination_validation["unknown_kept"] += 1
        planned.append(p)

    # Suggest station corrections only when the selected route looks weak. This keeps the
    # normal happy path fast, but gives Google/Waze-like help when the user selected a
    # wrong-side stop or a nearby station would be better.
    route_corrections: Dict[str, Any] = {"generated": False, "suggestions": []}
    should_suggest_corrections = (
        bool(planned_raw)
        and (
            common_line_status in ("no_common_lines", "destination_unresolved")
            or not planned
            or destination_validation.get("invalid_kept", 0) > 0
        )
    )
    if should_suggest_corrections:
        try:
            route_corrections = route_correction_suggestions(
                origin_info=origin_info,
                dest_info=dest_info_for_common,
                origin_code=origin_code,
                dest_code=dest_code,
                city=DEFAULT_CITY,
                minutes=minutes,
                limit=limit,
            )
        except Exception as exc:
            route_corrections = {"generated": False, "error": str(exc), "suggestions": []}

    # Keep SIRI broad enough to find real evidence, but not huge enough to slow every UI refresh.
    siri_limit = min(max(limit, 40), 70)
    siri_raw, siri_res = fetch_siri_ride_stops(siri_stop_id, siri_limit, use_siri_time_filter)
    siri = [parse_siri(r, enrich=True) for r in siri_raw[:siri_limit]]

    # If the planned GTFS foundation is empty but SIRI has rows, do not show an empty app.
    # This is a degraded mode: SIRI start time is not the same as arrival time at the stop,
    # but it is still useful evidence that live objects exist around the selected station.
    siri_only_mode = False
    if not planned and siri:
        siri_only_mode = True
        preferred = set(allowed_lines)
        siri_visible = []
        for s in siri:
            possible = {stringify(x) for x in (s.get("possible_lines") or []) if stringify(x)}
            line_text = stringify(s.get("line"))
            if line_text and line_text.isdigit():
                possible.add(line_text)
            if preferred and possible and not (preferred & possible):
                continue
            if preferred and not possible:
                # Keep unidentified rows only when there is no public-line mapping.
                pass
            siri_visible.append(s)
            if len(siri_visible) >= max(20, min(limit, 60)):
                break
        planned = [siri_only_row(s, i) for i, s in enumerate(siri_visible)]
        planned_line_filtered = planned
        common_line_status = "siri_only"
        common_line_message = "Planned GTFS returned no rows, so the app is showing a degraded SIRI-only view."
        common_line_validation["status"] = common_line_status
        common_line_validation["message"] = common_line_message
        common_line_validation["display_lines"] = sorted({stringify(r.get("line")) for r in planned if stringify(r.get("line"))})

    rows: List[Dict[str, Any]] = []
    matched_ids = set()
    for p in planned:
        sm = siri_match_for_planned(p, siri)
        if sm:
            matched_ids.add(sm.get("siri_ride_id"))
        st = status_for(p, sm, [])
        if st.get("hide"):
            continue
        row = dict(p)
        row.update(st)
        if common_line_status not in ("ok", "no_common_lines") and dest_code:
            row["route_warning"] = "Common-line validation unavailable for this destination."
        if row.get("destination_warning"):
            # Do not hide it, but visually mark it. This avoids false-empty screens
            # while still warning about a route/direction mismatch.
            row["route_warning"] = "Destination not confirmed downstream for this variant."
            row["label"] = (row.get("label") or "Planned") + " + route warning"
            row["why"] = (row.get(
                "why") or "") + " Destination validation did not confirm this bus reaches the selected To stop."
        dv_state = (row.get("destination_validation") or {}).get("state")
        if dv_state == "valid":
            row["direction_advice"] = "Direction looks correct: To stop appears after From in this GTFS ride path."
        elif dv_state == "destination_before_origin":
            row["direction_advice"] = "Wrong direction likely: To stop appears before From. Try the opposite-side station or swap direction."
        elif dv_state == "destination_missing":
            row["direction_advice"] = "Line exists near both stations, but this exact route variant did not include the selected To stop."
        else:
            row["direction_advice"] = "Direction could not be fully validated from the ride-stop path."
        row["siri_match"] = sm
        row["siri"] = siri_summary_for_match(sm)
        rows.append(row)

    # Default user-facing sort: chronological, not by line number.
    def _row_time_key(r: Dict[str, Any]) -> Tuple[float, str]:
        dt = parse_dt(r.get("arrival_raw"))
        return (dt.timestamp() if dt else float("inf"), stringify(r.get("line")))

    rows.sort(key=_row_time_key)

    # Discover stop coordinates. These calls are cached by stop/date, so swap and reselect are faster.
    dest_info = dest_info_for_common if dest_code else {}
    origin = {"code": origin_code, "lat": origin_info.get("lat") or JERUSALEM_CENTER["lat"],
              "lon": origin_info.get("lon") or JERUSALEM_CENTER["lon"], "name": origin_info.get("name") or origin_code}
    dest = {"code": dest_code, "lat": dest_info.get("lat"), "lon": dest_info.get("lon"),
            "name": dest_info.get("name") or dest_code} if dest_info else None

    # Build route polylines from GTFS ride-stop sequences. Speed optimization:
    # use the first visible ride per public line, not every upcoming bus.
    route_paths: List[Dict[str, Any]] = []
    route_path_results: List[ApiResult] = []
    seen_lines = set()
    for r in rows:
        line = stringify(r.get("line"))
        if line in seen_lines:
            continue
        seen_lines.add(line)
        path, path_res = build_route_path_for_planned(r)
        path["color"] = route_color(line)
        path["status"] = r.get("status")
        route_paths.append(path)
        route_path_results.append(path_res)
        if len(route_paths) >= 6:
            break

    # Fetch live vehicle locations only for vehicles that are actually matched to visible planned rows.
    vehicle_refs = []
    for r in rows:
        ref = (r.get("siri") or {}).get("vehicle_ref")
        if ref and ref not in vehicle_refs:
            vehicle_refs.append(ref)
    vehicles, vehicle_results, vehicle_diagnostics = fetch_vehicle_locations(vehicle_refs[:20],
                                                                             limit=120) if vehicle_refs else (
    [], [], {})
    vehicle_by_ref: Dict[str, Dict[str, Any]] = {}
    for v in vehicles:
        pub = vehicle_location_public(v)
        if pub and pub.get("vehicle_ref"):
            vehicle_by_ref[pub["vehicle_ref"]] = pub

    for r in rows:
        ref = (r.get("siri") or {}).get("vehicle_ref")
        live = vehicle_by_ref.get(ref) if ref else None
        r["live_vehicle_location"] = live
        r["live_location_diagnostics"] = vehicle_diagnostics.get(ref, {
            "reason": "No matched SIRI vehicle ref for this planned row."}) if ref else {
            "reason": "No matched SIRI vehicle ref for this planned row."}
        if live:
            r["live_location_text"] = f"Live location found for vehicle {ref}"
            if r.get("status") in ("ghost", "ufo"):
                r["status"] = "likely"
                r["emoji"] = "🙂"
                r["label"] = "Live vehicle located"
                r["trust"] = max(int(r.get("trust") or 0), 82)
                r["why"] = "Planned arrival exists, SIRI match exists, and live vehicle coordinates were found."
        else:
            r[
                "live_location_text"] = "No live coordinates found yet. Click this row to see the attempted vehicle-location queries."

    markers: List[Dict[str, Any]] = []
    markers.append({"kind": "origin", "lat": origin["lat"], "lon": origin["lon"], "emoji": "📍",
                    "label": f"Origin {origin_code}: {origin.get('name', '')}", "code": origin_code,
                    "stop_code": origin_code, "name": origin.get("name", "Origin"), "gtfs_stop_id": gtfs_stop_id,
                    "siri_stop_id": siri_stop_id, "city": DEFAULT_CITY})
    if dest and dest.get("lat") and dest.get("lon"):
        markers.append({"kind": "destination", "lat": dest["lat"], "lon": dest["lon"], "emoji": "🎯",
                        "label": f"Destination {dest_code}: {dest.get('name', '')}", "code": dest_code,
                        "stop_code": dest_code, "name": dest.get("name", "Destination"), "city": DEFAULT_CITY})

    path_by_line = {stringify(p.get("line")): p for p in route_paths}
    # Draw a bus/ghost marker for every visible row, not just the first screenful.
    # If several rows resolve to exactly the same live vehicle coordinates, offset the
    # display marker by a few meters so icons are not hidden behind each other.
    live_coord_seen: Dict[str, int] = {}
    for idx, r in enumerate(rows):
        live = r.get("live_vehicle_location")
        if live:
            try:
                real_lat = float(live.get("lat"))
                real_lon = float(live.get("lon"))
            except Exception:
                real_lat = real_lon = None  # type: ignore[assignment]
            if real_lat is not None and real_lon is not None:
                coord_key = f"{real_lat:.5f},{real_lon:.5f}"
                dup_index = live_coord_seen.get(coord_key, 0)
                live_coord_seen[coord_key] = dup_index + 1
                display_lat, display_lon = (real_lat, real_lon) if dup_index == 0 else jitter_point(real_lat, real_lon,
                                                                                                    dup_index,
                                                                                                    radius_m=8 + dup_index * 4)
                markers.append({
                    "kind": "live_vehicle",
                    "lat": display_lat,
                    "lon": display_lon,
                    "real_lat": real_lat,
                    "real_lon": real_lon,
                    "display_offset": dup_index > 0,
                    "emoji": "🚌",
                    "label": f"Line {r.get('line')} live vehicle {live.get('vehicle_ref')}",
                    "row_index": idx,
                    "row": r,
                })
                continue
        # No live coordinates: infer a route-aligned ghost/UFO marker from planned stop sequence.
        pos = inferred_position_on_route(path_by_line.get(stringify(r.get("line")), {}), r)
        if pos:
            lat, lon, note = pos
        else:
            lat, lon = jitter_point(float(origin["lat"]), float(origin["lon"]), idx, radius_m=45 + 16 * idx)
            note = "origin fallback - not route-aligned"
        markers.append({"kind": r.get("status"), "lat": lat, "lon": lon, "emoji": r.get("emoji", "🚌"),
                        "label": f"{r.get('line')} {r.get('scheduled_time')} - {r.get('label')} ({note})",
                        "row_index": idx, "row": r})

    return {
        "generated_at": now_local().isoformat(timespec="seconds"),
        "origin": origin,
        "destination": dest,
        "rows": rows,
        "ufo_rows": [],
        "siri_records": siri,
        "planned_count": len(planned_raw),
        "visible_planned_count": len(rows),
        "siri_count": len(siri_raw),
        "vehicle_count": len(vehicles),
        "markers": markers,
        "route_paths": route_paths,
        "api": {
            "planned": planned_res.__dict__,
            "gtfs_stop_id_candidates": [r.__dict__ for r in gtfs_candidate_results],
            "selected_gtfs_stop_id_candidates": gtfs_candidates,
            "siri": siri_res.__dict__,
            "destination_planned": dest_planned_res.__dict__ if dest_planned_res else None,
            "destination_gtfs_stop_id_candidates": [r.__dict__ for r in dest_candidate_results],
            "common_line_validation": common_line_validation,
            "route_paths": [r.__dict__ for r in route_path_results],
            "vehicles": [r.__dict__ for r in vehicle_results],
            "vehicle_diagnostics": vehicle_diagnostics,
            "destination_validation": destination_validation,
            "route_corrections": route_corrections,
            "filtered_counts": {
                "planned_raw": len(planned_raw),
                "future_after_time_filter": len(planned_future),
                "after_common_lines_and_preferences": len(planned_line_filtered),
                "after_destination_validation": len(planned),
                "siri_only_mode": bool(locals().get("siri_only_mode", False)),
            },
        },
        "raw_preview": {
            "planned_first": planned_raw[:3],
            "siri_first": siri_raw[:3],
            "vehicles_first": vehicles[:3],
        },
    }


def geocode_address_nearest_stops(city: str, q: str, limit: int = 6) -> Dict[str, Any]:
    """Optional address/place search using OpenStreetMap Nominatim.

    The app remains station-first. Address search is a convenience layer: geocode
    a place/address, then propose nearest known stops from the cached city stop list.
    If Nominatim is unavailable, the normal station search still works.
    """
    q = stringify(q).strip()
    city = stringify(city or DEFAULT_CITY).strip() or DEFAULT_CITY
    if not q or len(q) < 3:
        return {"query": q, "places": [], "error": "Type at least 3 characters."}
    search_q = q
    if city and city not in q:
        search_q = f"{q}, {city}, Israel"
    params = {
        "format": "jsonv2",
        "q": search_q,
        "limit": str(max(1, min(int(limit or 6), 8))),
        "countrycodes": "il",
        "accept-language": "he,en",
        "addressdetails": "1",
    }
    url = "https://nominatim.openstreetmap.org/search?" + urllib.parse.urlencode(params)
    req = urllib.request.Request(url, headers={
        "User-Agent": "ShouldIRunRouteLab/0.20 (local prototype; contact: Avraham Makovsky)",
        "Accept": "application/json",
    })
    places: List[Dict[str, Any]] = []
    error = None
    try:
        with urllib.request.urlopen(req, timeout=12) as resp:
            data = json.loads(resp.read().decode("utf-8", "replace"))
        city_stops, _ = fetch_city_stops(city, limit=50000)
        public_stops = [stop_row_to_public(x) for x in city_stops]
        public_stops = [x for x in public_stops if x.get("lat") and x.get("lon")]
        for item in data[:limit]:
            try:
                lat = float(item.get("lat"))
                lon = float(item.get("lon"))
            except Exception:
                continue
            nearest = sorted(
                public_stops,
                key=lambda s: simple_distance_m(lat, lon, float(s.get("lat")), float(s.get("lon"))),
            )[:6]
            for st in nearest:
                st["distance_m"] = int(simple_distance_m(lat, lon, float(st.get("lat")), float(st.get("lon"))))
            places.append({
                "label": item.get("display_name") or q,
                "lat": lat,
                "lon": lon,
                "nearest_stops": nearest,
                "raw": item,
            })
    except Exception as exc:
        error = str(exc)
    return {"query": q, "url": url, "places": places, "error": error}


def stops_around(city: str, south: Any, west: Any, north: Any, east: Any, limit: int = 450) -> Dict[str, Any]:
    """Return clickable stop dots inside the current map viewport.

    This keeps station selection available at any time, not only after running a search.
    The heavy city stop list is cached by fetch_city_stops(), then filtered locally.
    """
    try:
        s = float(south)
        w = float(west)
        n = float(north)
        e = float(east)
    except Exception:
        return {"ok": False, "error": "invalid bounds", "stops": [], "count": 0}
    if s > n:
        s, n = n, s
    if w > e:
        w, e = e, w
    rows, res = fetch_city_stops(city or DEFAULT_CITY, 50000)
    public: List[Dict[str, Any]] = []
    seen = set()
    # Expand slightly so markers do not pop in/out too aggressively on small pans.
    pad_lat = max(0.002, (n - s) * 0.08)
    pad_lon = max(0.002, (e - w) * 0.08)
    s2, n2, w2, e2 = s - pad_lat, n + pad_lat, w - pad_lon, e + pad_lon
    for row in rows:
        stop = stop_row_to_public(row)
        lat, lon = stop.get("lat"), stop.get("lon")
        code = stringify(stop.get("code"))
        if lat in (None, "") or lon in (None, "") or not code or code in seen:
            continue
        try:
            flat = float(lat)
            flon = float(lon)
        except Exception:
            continue
        if s2 <= flat <= n2 and w2 <= flon <= e2:
            stop["source"] = "visible map station"
            public.append(stop)
            seen.add(code)
        if len(public) >= max(50, min(int(limit or 450), 900)):
            break
    return {
        "ok": res.error is None,
        "city": city or DEFAULT_CITY,
        "bounds": {"south": s, "west": w, "north": n, "east": e},
        "loaded_city_rows": len(rows),
        "count": len(public),
        "api": {"url": res.url, "status": res.status_code, "error": res.error},
        "stops": public,
    }


def app_config() -> Dict[str, Any]:
    """Built-in app presets.

    User-created routes are stored in the browser via localStorage so this script remains
    a single portable file without a database.
    """
    return {
        "default_city": DEFAULT_CITY,
        "favorite_places": DEFAULT_FAVORITE_PLACES,
        "default_lines": DEFAULT_LINES,
        "default_minutes": 90,
        "default_limit": 60,
        "notes": [
            "Default From/To fields are built in like a maps app; technical IDs stay under Advanced.",
            "Click either From or To field, type a station name/code in Hebrew or English, then choose a result.",
            "SIRI route IDs are mapped through line_ref/operator_ref to GTFS route_short_name when the API exposes enough data.",
        ],
    }


def choose_port(default_port: int) -> int:
    port = default_port
    while port < default_port + 50:
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
            try:
                s.bind(("127.0.0.1", port))
                return port
            except OSError:
                port += 1
    return default_port


def serve_app(index_html: str, default_port: int) -> None:
    port = choose_port(default_port)

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, format: str, *args: Any) -> None:
            return

        def send_json(self, obj: Any, status: int = 200) -> None:
            body = json.dumps(obj, ensure_ascii=False, default=str).encode("utf-8")
            self.send_response(status)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(body)

        def do_GET(self) -> None:
            try:
                parsed = urllib.parse.urlparse(self.path)
                qs = {k: v[0] if len(v) == 1 else v for k, v in urllib.parse.parse_qs(parsed.query).items()}
                if parsed.path == "/":
                    body = index_html.encode("utf-8")
                    self.send_response(200)
                    self.send_header("Content-Type", "text/html; charset=utf-8")
                    self.send_header("Content-Length", str(len(body)))
                    self.end_headers()
                    self.wfile.write(body)
                elif parsed.path == "/api/config":
                    self.send_json(app_config())
                elif parsed.path == "/api/route":
                    self.send_json(build_route_data(qs))
                elif parsed.path == "/api/search":
                    self.send_json(
                        search_stops(qs.get("city", DEFAULT_CITY), qs.get("q", ""), int(qs.get("limit", 20000))))
                elif parsed.path == "/api/stops_around":
                    self.send_json(
                        stops_around(qs.get("city", DEFAULT_CITY), qs.get("south"), qs.get("west"), qs.get("north"),
                                     qs.get("east"), int(qs.get("limit", 450))))
                elif parsed.path == "/api/address_search":
                    self.send_json(geocode_address_nearest_stops(qs.get("city", DEFAULT_CITY), qs.get("q", ""),
                                                                 int(qs.get("limit", 6))))
                elif parsed.path == "/api/discover":
                    self.send_json(discover_stop(qs.get("code", DEFAULT_ORIGIN_CODE)))
                else:
                    self.send_json({"error": "not found"}, 404)
            except Exception:
                self.send_json({"error": traceback.format_exc()}, 500)

    server = ThreadingHTTPServer(("127.0.0.1", port), Handler)
    url = f"http://127.0.0.1:{port}"
    print(f"Open in Chrome: {url}", flush=True)
    # Do not auto-open through Python webbrowser. On some Windows setups it opens
    # inside an old Internet Explorer host, which breaks modern JS/CSS.
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\nStopped.")


INDEX_HTML = r"""
<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Should I Run? Route Lab v23</title>
<link rel="stylesheet" href="https://unpkg.com/leaflet@1.9.4/dist/leaflet.css">
<script src="https://unpkg.com/leaflet@1.9.4/dist/leaflet.js"></script>
<style>
:root{
  --bg:#f5f7fb; --panel:#ffffff; --panel2:#f8fafc; --text:#0f172a; --muted:#64748b;
  --border:#d8e0ea; --blue:#0b67d1; --green:#15803d; --red:#b91c1c;
  --yellow:#b77900; --purple:#6d28d9; --ghost:#64748b; --shadow:0 12px 30px #0f172a22;
}
*{box-sizing:border-box}
body{margin:0;background:var(--bg);color:var(--text);font-family:Segoe UI,Arial,sans-serif}
button,input,select{font:inherit}
button{border:0;border-radius:10px;padding:8px 11px;background:var(--blue);color:white;font-weight:700;cursor:pointer}
button:hover{filter:brightness(.95)}
button.secondary{background:#334155} button.light{background:#e2e8f0;color:#0f172a} button.green{background:var(--green)} button.red{background:var(--red)}
button.tiny{font-size:12px;padding:5px 8px;border-radius:8px;margin:3px 3px 0 0;width:auto;display:inline-block}
input,select{border:1px solid var(--border);border-radius:10px;padding:8px 10px;background:white;color:var(--text);width:100%;outline:none}
input:focus{border-color:var(--blue);box-shadow:0 0 0 3px #0b67d122}
label{display:block;font-size:11px;color:var(--muted);margin:6px 0 3px}.muted{color:var(--muted);font-size:12px}.mono{font-family:Consolas,Menlo,monospace}
#app{height:100vh;display:grid;grid-template-rows:minmax(430px,58vh) minmax(240px,1fr) 28px}
#mapPane{position:relative;min-height:430px}.map{height:100%;width:100%;background:#dbeafe}.loading{position:absolute;z-index:2000;inset:0;background:#f8fafcbb;display:none;align-items:center;justify-content:center;flex-direction:column;font-weight:800;color:#0f172a;gap:10px}.spinner{width:42px;height:42px;border:5px solid #cbd5e1;border-top-color:var(--blue);border-radius:50%;animation:spin 1s linear infinite}@keyframes spin{to{transform:rotate(360deg)}}
#planner{position:absolute;z-index:1600;left:12px;top:12px;width:min(460px,calc(100vw - 24px));background:var(--panel);border:1px solid var(--border);border-radius:16px;box-shadow:var(--shadow);overflow:hidden}
#planner.compact{width:min(390px,calc(100vw - 24px))}.plannerHead{display:flex;align-items:center;justify-content:space-between;padding:8px 10px;border-bottom:1px solid var(--border);background:#fbfdff}.plannerTitle{font-weight:900;font-size:14px}.plannerBody{padding:10px}.compact .plannerBody{display:none}.plannerMini{display:none;padding:8px 10px;font-size:12px;line-height:1.35}.compact .plannerMini{display:block}.routeFields{display:grid;grid-template-columns:1fr 34px;gap:8px}.places{display:grid;gap:7px}.place{border:1px solid var(--border);border-radius:12px;padding:8px 10px;background:#fff;cursor:pointer}.place:hover{background:#eff6ff}.place.active{outline:3px solid #0b67d122;border-color:var(--blue)}.placeLabel{font-size:14px;font-weight:800;white-space:nowrap;overflow:hidden;text-overflow:ellipsis}.placeSub{font-size:11px;color:var(--muted);margin-top:2px}.swapBtn{height:100%;background:#eef2ff;color:#0b67d1;font-size:17px}.controls{display:grid;grid-template-columns:1fr 72px 38px 38px;gap:7px;align-items:end;margin-top:8px}.refreshRow{display:grid;grid-template-columns:78px 90px 1fr;gap:7px;align-items:center;margin-top:6px;font-size:12px}.refreshRow select{padding:5px 7px;border-radius:8px}.searchBox{margin-top:10px;border:1px solid var(--border);border-radius:14px;background:var(--panel2);padding:8px}.searchTop{display:grid;grid-template-columns:1fr 70px 34px;gap:6px}.searchResults{max-height:230px;overflow:auto;margin-top:7px}.stopResult{border:1px solid var(--border);border-radius:10px;background:white;margin:6px 0;padding:7px;cursor:pointer}.stopResult:hover{background:#eff6ff}.notice{font-size:12px;color:#14532d;background:#ecfdf5;border:1px solid #bbf7d0;border-radius:10px;padding:6px;margin-top:8px}.addressResult{border:1px solid #bae6fd;background:#f0f9ff;border-radius:12px;margin:7px 0;padding:8px}.nearestStops{display:flex;flex-wrap:wrap;gap:5px;margin-top:6px}.nearestStopBtn{background:#e0f2fe;color:#075985;border:1px solid #7dd3fc;border-radius:999px;padding:4px 8px;font-size:12px;font-weight:800}.suggestionCard{border:1px solid #fed7aa;background:#fff7ed;border-radius:14px;padding:10px;margin:8px 0}.suggestionCard.good{border-color:#bbf7d0;background:#f0fdf4}.suggestionTitle{font-weight:900}.suggestionStops{font-size:12px;color:#475569;margin-top:3px}.suggestionLines{margin-top:6px;display:flex;gap:5px;flex-wrap:wrap}.suggestionLine{background:white;border:1px solid #cbd5e1;border-radius:999px;padding:2px 7px;font-size:12px;font-weight:900}
.lineChips{display:flex;flex-wrap:wrap;gap:5px;margin-top:7px}.lineChip{background:#eff6ff;border:1px solid #bfdbfe;color:#1e3a8a;border-radius:999px;padding:2px 7px;font-size:12px;font-weight:800}.lineChip.warn{background:#fff7ed;border-color:#fed7aa;color:#7c2d12;margin:0}.statusLine{font-size:12px;color:#475569;margin-top:7px;line-height:1.35}.hidden{display:none!important}
#content{display:grid;grid-template-columns:1fr;gap:10px;padding:10px 12px 6px;min-height:0}.panel{background:var(--panel);border:1px solid var(--border);border-radius:16px;box-shadow:0 4px 16px #0f172a12;min-height:0;overflow:hidden}.panelHeader{padding:10px 12px;border-bottom:1px solid var(--border);display:flex;align-items:center;justify-content:space-between;background:#fbfdff}.panelTitle{font-size:15px;font-weight:900}.rowList{padding:8px 10px;overflow:auto;height:calc(100% - 47px)}.busItem{margin-bottom:8px}.busRow{display:grid;grid-template-columns:58px 74px minmax(0,1fr) 130px;gap:9px;align-items:center;border:1px solid var(--border);border-radius:14px;padding:9px 10px;background:white;cursor:pointer}.busRow:hover{background:#f8fafc}.busItem.selected .busRow{outline:3px solid #0b67d122;border-color:var(--blue);background:#eff6ff}.line{font-size:24px;font-weight:900}.time{font-size:18px;font-weight:900}.badge{display:inline-flex;align-items:center;gap:4px;border-radius:999px;padding:3px 8px;font-size:12px;font-weight:800;background:#e2e8f0}.status-likely .badge,.status-reliable .badge{background:#dcfce7;color:#14532d}.status-ghost .badge{background:#e2e8f0;color:#334155}.status-ufo .badge{background:#ede9fe;color:#4c1d95}.status-unreliable .badge{background:#fee2e2;color:#7f1d1d}.action{font-weight:900}.detail{border:1px solid var(--border);border-top:0;border-radius:0 0 14px 14px;background:#f8fafc;padding:10px;margin:0 7px}.detailGrid{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:8px}.detailBox{background:white;border:1px solid var(--border);border-radius:12px;padding:8px}.debug{white-space:pre-wrap;background:#0b1220;color:#e2e8f0;border-radius:12px;padding:10px;max-height:210px;overflow:auto;font-size:12px}.empty{padding:18px;color:var(--muted)}
#diagnostics{padding:10px 12px;overflow:auto;max-height:44vh}.logPanel{position:fixed;right:12px;bottom:36px;width:min(760px,calc(100vw - 24px));max-height:55vh;z-index:3000;box-shadow:var(--shadow)}#bottomBar{height:28px;border-top:1px solid var(--border);background:#ffffff;display:flex;align-items:center;justify-content:space-between;padding:0 10px;font-size:12px;color:#475569;gap:10px}.bottomStats{white-space:nowrap;overflow:hidden;text-overflow:ellipsis}.logBtn{background:#e2e8f0;color:#0f172a;font-size:12px;padding:3px 8px;border-radius:8px}.countGrid{display:grid;grid-template-columns:repeat(4,1fr);gap:8px}.count{background:#f8fafc;border:1px solid var(--border);border-radius:12px;padding:10px}.count b{font-size:20px}.warn{background:#fff7ed;border:1px solid #fed7aa;color:#7c2d12;border-radius:10px;padding:8px;margin:8px 0}.ok{background:#ecfdf5;border:1px solid #bbf7d0;color:#14532d;border-radius:10px;padding:8px;margin:8px 0}
.iconMarker{font-size:21px;text-shadow:0 2px 5px white;text-align:center}.busIcon{position:relative;display:flex;align-items:center;justify-content:center;width:36px;height:36px;border-radius:50%;font-size:22px;background:white;border:3px solid var(--blue);box-shadow:0 3px 10px #0f172a33}.busIcon.live{border-color:var(--green)}.busIcon.ghost{border-color:var(--ghost);opacity:.82}.busIcon.ufo{border-color:var(--purple)}.busIcon.unreliable{border-color:var(--red)}.busMini{position:absolute;right:-8px;bottom:-7px;background:white;border:1px solid #cbd5e1;border-radius:999px;font-size:12px;line-height:15px;padding:0 2px}.focusPulse .busIcon,.focusPulse .iconMarker,.focusPulse .stationIcon{transform:scale(1.25);filter:drop-shadow(0 0 10px #0b67d1)}.stationIcon{display:flex;align-items:center;justify-content:center;width:18px;height:18px;border-radius:999px;background:white;border:1.5px solid #94a3b8;box-shadow:0 1px 4px #0f172a22;font-size:11px}.stationIcon.search{width:21px;height:21px;border:2px solid var(--blue);font-size:12px}.stationIcon.route{border-color:#475569;font-size:11px}.stationIcon.highlight{width:24px;height:24px;background:#fef08a;border:2.5px solid #b45309;font-size:13px}.leaflet-popup-content{min-width:210px}
@media(max-width:900px){#app{grid-template-rows:58vh 42vh}#content{grid-template-columns:1fr}.logPanel{width:calc(100vw - 24px);left:12px;right:12px}.busRow{grid-template-columns:50px 66px 1fr}.busRow>div:last-child{grid-column:1/-1}.controls{grid-template-columns:1fr 70px 42px}}
</style>
</head>
<body>
<div id="app">
  <section id="mapPane">
    <div id="map" class="map"></div>
    <div id="loading" class="loading"><div class="spinner"></div><div id="loadingText">Loading...</div></div>
    <div id="planner">
      <div class="plannerHead">
        <div class="plannerTitle">Should I Run?</div>
        <button id="plannerToggle" class="light tiny" onclick="togglePlanner()">−</button>
      </div>
      <div id="plannerMini" class="plannerMini"></div>
      <div class="plannerBody">
        <div class="routeFields">
          <div class="places">
            <div id="fromBox" class="place" onclick="openSearch('origin')"><div class="muted">From</div><div id="fromLabel" class="placeLabel">Loading...</div><div id="fromSub" class="placeSub"></div></div>
            <div id="toBox" class="place" onclick="openSearch('dest')"><div class="muted">To</div><div id="toLabel" class="placeLabel">Loading...</div><div id="toSub" class="placeSub"></div></div>
          </div>
          <button class="swapBtn" title="Swap From and To" onclick="swapRoute(event)">⇅</button>
        </div>
        <div class="controls">
          <div><label>Preferred lines <span class="muted">optional</span></label><input id="lines" value="" placeholder="optional: 36,56,71"></div>
          <div><label>Minutes</label><input id="minutes" value="90" inputmode="numeric"></div>
          <button title="Fetch route" onclick="loadRoute()">➜</button>
          <button title="Refresh current route" onclick="refreshRoute()">↻</button>
        </div>
        <div class="refreshRow"><label>Auto refresh</label><select id="auto_refresh" onchange="setupAutoRefresh()"><option value="0">off</option><option value="30">30 sec</option><option value="60">60 sec</option><option value="120">2 min</option></select><span class="muted">Manual changes never auto-fetch; press ➜ or ↻.</span></div>
        <div class="hidden"><input id="city"><input id="origin_code"><input id="dest_code"><input id="gtfs_stop_id"><input id="siri_stop_id"><input id="limit" value="60"><input id="siri_time_filter" type="checkbox"></div>
        <div id="searchBox" class="searchBox hidden">
          <div class="muted">Choosing <b id="searchRoleText">From</b></div>
          <div class="searchTop"><input id="q" placeholder="Search station in Hebrew, English, or code" onkeydown="if(event.key==='Enter')searchStops()"><button onclick="searchStops()">Search</button><button class="light" onclick="closeSearch()">×</button></div>
          <div id="searchResults" class="searchResults"></div>
        </div>
        <div id="notice" class="notice hidden"></div>
        <div id="status" class="statusLine">Loading defaults...</div>
      </div>
    </div>
  </section>
  <section id="content">
    <div class="panel">
      <div class="panelHeader"><div class="panelTitle">Planned trips with live evidence</div><button class="light tiny" onclick="clearRouteData()">Clear</button></div>
      <div id="rows" class="rowList"><div class="empty">Press ➜ to load planned trips.</div></div>
    </div>
  </section>
  <div id="bottomBar"><div id="bottomStats" class="bottomStats">No route loaded yet.</div><button class="logBtn" onclick="toggleLogPanel()">Logs / debug</button></div>
  <div id="logPanel" class="panel logPanel hidden">
    <div class="panelHeader"><div class="panelTitle">Logs and diagnostics</div><button class="light tiny" onclick="toggleLogPanel()">×</button></div>
    <div id="diagnostics"><div class="muted">No data loaded yet.</div></div>
  </div>
</div>
<script>
'use strict';
const DEFAULT_CENTER=[31.792065,35.220651];
let map=L.map('map',{zoomControl:true}).setView(DEFAULT_CENTER,13);
L.tileLayer('https://{s}.tile.openstreetmap.org/{z}/{x}/{y}.png',{maxZoom:19,attribution:'&copy; OpenStreetMap contributors'}).addTo(map);
let routeLayer=L.layerGroup().addTo(map), busLayer=L.layerGroup().addTo(map), stopLayer=L.layerGroup().addTo(map), cityStopLayer=L.layerGroup().addTo(map), highlightLayer=L.layerGroup().addTo(map), selectedLayer=L.layerGroup().addTo(map);
let appConfig={}, currentOrigin=null, currentDest=null, activeRole='origin', routeData=null, rows=[], rowMarkers={}, rowMarkerMeta={}, selectedRow=null, plannerCollapsed=false, visibleStopTimer=null, visibleStopReq=0, debugOpen=false, routeLogs=[], loadInProgress=false, autoRefreshTimer=null;
function esc(s){return String(s??'').replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]))}
function qs(o){return new URLSearchParams(o).toString()} function el(id){return document.getElementById(id)} function val(id){return el(id)?.value||''} function setVal(id,v){let e=el(id); if(e)e.value=v??''}
function status(msg){msg=msg||'';el('status').textContent=msg;if(msg){routeLogs.unshift(`${new Date().toLocaleTimeString()}  ${msg}`);routeLogs=routeLogs.slice(0,80);renderLogLines();}} function showLoading(msg){el('loadingText').textContent=msg||'Loading...';el('loading').style.display='flex'} function hideLoading(){el('loading').style.display='none'}
function renderLogLines(){let log=el('logLines');if(log)log.innerHTML=routeLogs.slice(0,20).map(x=>`<div class="muted mono">${esc(x)}</div>`).join('')}
function toggleLogPanel(){el('logPanel').classList.toggle('hidden');}
function notice(msg){let n=el('notice'); if(!msg){n.classList.add('hidden');n.textContent='';return} n.textContent=msg;n.classList.remove('hidden');setTimeout(()=>{if(n.textContent===msg)n.classList.add('hidden')},4500)}
function normalizeStop(raw, fallback){raw=raw||{};return {name:raw.name||fallback||'Station',label:raw.label||raw.name||raw.stop_name||raw.stop_code||raw.code||'',city:raw.city||val('city')||'ירושלים',stop_code:String(raw.stop_code||raw.code||''),gtfs_stop_id:String(raw.gtfs_stop_id||''),siri_stop_id:String(raw.siri_stop_id||''),lat:raw.lat??null,lon:raw.lon??null,raw:raw.raw||raw}}
function displayStop(p){p=p||{};let label=p.label||p.name||'Station';let code=p.stop_code||'';return code?`${label} - ${code}`:label}
function updatePlanner(){
  let o=currentOrigin||normalizeStop({stop_code:val('origin_code'),label:'From'}), d=currentDest||normalizeStop({stop_code:val('dest_code'),label:'To'});
  el('fromLabel').textContent=displayStop(o); el('toLabel').textContent=displayStop(d);
  el('fromSub').textContent=`GTFS ${val('gtfs_stop_id')||o.gtfs_stop_id||'?'} | SIRI ${val('siri_stop_id')||o.siri_stop_id||'?'} | ${o.city||val('city')}`;
  el('toSub').textContent=`Destination code ${d.stop_code||'?'} | ${d.city||val('city')}`;
  el('fromBox').classList.toggle('active',activeRole==='origin'); el('toBox').classList.toggle('active',activeRole==='dest');
  el('plannerMini').innerHTML=`${esc(displayStop(o))} <span class="muted">→</span> ${esc(displayStop(d))}<br><span class="muted">${esc(val('lines')||'auto direct lines')} • ${esc(val('minutes')||'90')} min</span>`;
}
function setStop(role, stop, opts={}){
  const p=normalizeStop(stop, role==='origin'?'Origin':'Destination'); if(!p.stop_code){notice('Selected station has no stop code.');return}
  if(opts.clearLines !== false){ setVal('lines',''); }
  if(role==='origin'){
    currentOrigin=p; setVal('origin_code',p.stop_code); if(p.gtfs_stop_id)setVal('gtfs_stop_id',p.gtfs_stop_id); if(p.siri_stop_id)setVal('siri_stop_id',p.siri_stop_id);
  }else{
    currentDest=p; setVal('dest_code',p.stop_code);
  }
  updatePlanner(); if(opts.highlight!==false)highlightStop(p,false); if(opts.closeSearch)closeSearch(); renderSelectedStops(); loadVisibleStops();
  notice(`${role==='origin'?'Source':'Destination'} selected: ${displayStop(p)}. Press ➜ to fetch.`); status(`${role==='origin'?'Source':'Destination'} updated. Press ➜ to fetch.`);
}
function togglePlanner(){plannerCollapsed=!plannerCollapsed;el('planner').classList.toggle('compact',plannerCollapsed);el('plannerToggle').textContent=plannerCollapsed?'▣':'−';setTimeout(()=>map.invalidateSize(),80)}
function openSearch(role){activeRole=(role==='dest')?'dest':'origin';if(plannerCollapsed)togglePlanner();el('searchBox').classList.remove('hidden');el('searchRoleText').textContent=activeRole==='origin'?'From':'To';el('q').placeholder=activeRole==='origin'?'Search source: יחזקאל / yehezkel / 1171':'Search destination: הרטום / hartum / 1932';updatePlanner();setTimeout(()=>{el('q').focus();el('q').select()},60);status('Search inside Route Planner. You can also click station dots on the map.');}
function closeSearch(){el('searchBox').classList.add('hidden');el('searchResults').innerHTML='';stopLayer.clearLayers();highlightLayer.clearLayers();status('Search closed. Temporary search markers cleared.');}
function stopPayload(s){return encodeURIComponent(JSON.stringify(s||{}))} function stopFromPayload(payload){try{return JSON.parse(decodeURIComponent(payload))}catch(e){return {}}}
function popupForStop(s, title){let payload=stopPayload(s);return `<b>${esc(title||'Station')}</b><br>${esc(s.name||s.label||'')}<br><span class="muted">code ${esc(s.code||s.stop_code||'')} | GTFS ${esc(s.gtfs_stop_id||'')} | SIRI ${esc(s.siri_stop_id||'')}</span><br><button class="tiny green" onclick="selectStopFromPayload('origin','${payload}')">Use as source</button><button class="tiny secondary" onclick="selectStopFromPayload('dest','${payload}')">Use as destination</button><button class="tiny" onclick="highlightStopFromPayload('${payload}')">Highlight</button>`}
window.selectStopFromPayload=(role,payload)=>{let s=stopFromPayload(payload);setStop(role,s,{closeSearch:true,highlight:true});if(map&&map.closePopup)map.closePopup()};
window.highlightStopFromPayload=(payload)=>{highlightStop(stopFromPayload(payload),true)};
window.selectSuggestionPair=(payload)=>{let s=stopFromPayload(payload); if(!s.origin||!s.destination){notice('Suggestion is missing station data.');return} setStop('origin',s.origin,{closeSearch:false,highlight:false,clearLines:false}); setStop('dest',s.destination,{closeSearch:false,highlight:true,clearLines:false}); if(s.valid_lines&&s.valid_lines.length){setVal('lines',s.valid_lines.join(','));} else if(s.common_lines&&s.common_lines.length){setVal('lines',s.common_lines.join(','));} updatePlanner(); renderSelectedStops(); notice('Suggested route loaded. Press ➜ to fetch.');};
function stationSymbol(cls){if(cls==='search')return '🔎'; if(cls==='route')return '🚏'; if(cls==='highlight')return '⭐'; return '🚏'}
function dotIcon(cls){let c=cls||'';return L.divIcon({className:'',html:`<div class="stationIcon ${c}">${stationSymbol(c)}</div>`,iconSize:[24,24],iconAnchor:[12,12]})}
function busIcon(row, kind){let cls='busIcon '; if(kind==='live_vehicle'||row?.live_vehicle_location)cls+='live'; else cls+=(row?.status||kind||'ghost'); let symbol='🚌'; if(!(kind==='live_vehicle'||row?.live_vehicle_location)){ if(row?.status==='ghost')symbol='👻'; else if(row?.status==='ufo')symbol='🛸'; else if(row?.status==='unreliable')symbol='😡'; } let mini=row?.emoji && row.emoji!==symbol ? `<span class="busMini">${esc(row.emoji)}</span>` : ''; return L.divIcon({className:'',html:`<div class="${cls}">${symbol}${mini}</div>`,iconSize:[42,42],iconAnchor:[21,21]})}
function highlightStop(s, open=true){if(!s||!s.lat||!s.lon)return;highlightLayer.clearLayers();let m=L.marker([Number(s.lat),Number(s.lon)],{icon:dotIcon('highlight')}).bindPopup(popupForStop(s,'Selected station'));m.addTo(highlightLayer);map.setView([Number(s.lat),Number(s.lon)],Math.max(map.getZoom(),16),{animate:true});if(open)m.openPopup();}
function renderSelectedStops(){selectedLayer.clearLayers();[currentOrigin,currentDest].forEach((s,idx)=>{if(!s||!s.lat||!s.lon)return;let label=idx===0?'Source':'Destination';let marker=L.marker([s.lat,s.lon],{icon:L.divIcon({className:'',html:`<div class="iconMarker">${idx===0?'📍':'🎯'}</div>`,iconSize:[30,30],iconAnchor:[15,28]})}).bindPopup(popupForStop(s,label));marker.addTo(selectedLayer)});}
async function discover(code){return await fetch('/api/discover?code='+encodeURIComponent(code)).then(r=>r.json())}
async function resolveOriginIds(){if(val('gtfs_stop_id')&&val('siri_stop_id'))return;let code=val('origin_code'); if(!code)return; status('Resolving source IDs...'); let d=await discover(code); if(d.gtfs_stop_id)setVal('gtfs_stop_id',d.gtfs_stop_id); if(d.siri_stop_id)setVal('siri_stop_id',d.siri_stop_id); currentOrigin=normalizeStop({...currentOrigin,...d,stop_code:d.code||code,label:d.name||currentOrigin?.label},'Origin'); updatePlanner();}
async function loadConfig(){appConfig=await fetch('/api/config').then(r=>r.json());setVal('city',appConfig.default_city||'ירושלים');setVal('lines',appConfig.default_lines ?? '');setVal('minutes',appConfig.default_minutes||90);setVal('limit',appConfig.default_limit||60);let places=(appConfig.favorite_places||[]).map(x=>normalizeStop(x));let home=places.find(x=>x.name==='Home')||places[0];let work=places.find(x=>x.name==='Work')||places[1];if(home)setStop('origin',home,{highlight:false,clearLines:false});if(work)setStop('dest',work,{highlight:false,clearLines:false});updatePlanner();renderSelectedStops();status('Default stations loaded. Press ➜ to fetch.');setTimeout(loadVisibleStops,700)}
async function searchStops(){
  let q=val('q').trim();
  if(!q){status('Type a station name, address, or code first.');return}
  status('Searching stations and nearby address stops...');
  let city=val('city')||'ירושלים';
  let [data,addr]=await Promise.all([
    fetch('/api/search?'+qs({city:city,q:q,limit:50000})).then(r=>r.json()).catch(e=>({stops:[],count:0,error:String(e)})),
    fetch('/api/address_search?'+qs({city:city,q:q,limit:4})).then(r=>r.json()).catch(e=>({places:[],error:String(e)}))
  ]);
  let box=el('searchResults');
  let main=activeRole==='origin'?'source':'destination', other=activeRole==='origin'?'dest':'origin', otherLabel=activeRole==='origin'?'destination':'source';
  let stationHtml=`<div class="muted">${data.count||0} station results • loaded ${data.loaded_city_rows||0} city stops</div>`+(data.stops||[]).map(s=>{
    let p=stopPayload(s);
    return `<div class="stopResult" onclick="highlightStopFromPayload('${p}')"><b>${esc(s.name)}</b><br><span class="muted">${esc(s.city||'')} • code ${esc(s.code)} • GTFS ${esc(s.gtfs_stop_id||'')} • SIRI ${esc(s.siri_stop_id||'')}</span><br><button class="tiny green" onclick="event.stopPropagation();selectStopFromPayload('${activeRole}','${p}')">Use as ${main}</button><button class="tiny secondary" onclick="event.stopPropagation();selectStopFromPayload('${other}','${p}')">Use as ${otherLabel}</button><button class="tiny" onclick="event.stopPropagation();highlightStopFromPayload('${p}')">Highlight</button></div>`
  }).join('');

  let addressHtml='';
  if(addr && (addr.places||[]).length){
    addressHtml += `<div class="muted" style="margin-top:9px">Address/place matches - choose a nearby stop</div>`;
    addressHtml += (addr.places||[]).map(place=>{
      let stops=(place.nearest_stops||[]).slice(0,6);
      let stopButtons=stops.map(s=>{
        let p=stopPayload(s);
        let dist=s.distance_m?` • ${s.distance_m}m`:'';
        return `<button class="nearestStopBtn" onclick="selectStopFromPayload('${activeRole}','${p}')">${esc(s.name||s.code)} - ${esc(s.code||'')}${esc(dist)}</button>`;
      }).join('');
      return `<div class="addressResult"><b>📌 ${esc(place.label||q)}</b><br><span class="muted">Nearest stops for this place/address:</span><div class="nearestStops">${stopButtons||'<span class="muted">No nearby stops found.</span>'}</div></div>`;
    }).join('');
  } else if(addr && addr.error){
    addressHtml += `<div class="muted" style="margin-top:8px">Address lookup unavailable: ${esc(addr.error)}</div>`;
  }

  box.innerHTML=stationHtml+addressHtml;
  renderSearchMarkers([...(data.stops||[]), ...((addr.places||[]).flatMap(p=>p.nearest_stops||[]))]);
  status(`Found ${data.count||0} station results${(addr.places||[]).length?` and ${addr.places.length} address/place result(s)`:''}.`);
}
function renderSearchMarkers(stops){stopLayer.clearLayers();let pts=[];(stops||[]).forEach(s=>{if(!s.lat||!s.lon)return;let m=L.marker([s.lat,s.lon],{icon:dotIcon('search')}).bindPopup(popupForStop(s,'Search result'));m.on('click',()=>highlightStop(s,false));m.addTo(stopLayer);pts.push([s.lat,s.lon])});if(pts.length)map.fitBounds(pts,{padding:[40,40],maxZoom:16});}
async function swapRoute(ev){if(ev)ev.stopPropagation();let o=currentOrigin,d=currentDest;currentOrigin=d;currentDest=o;let oc=val('origin_code'),dc=val('dest_code'),gt=val('gtfs_stop_id'),si=val('siri_stop_id');setVal('origin_code',dc);setVal('dest_code',oc);setVal('gtfs_stop_id',currentOrigin?.gtfs_stop_id||'');setVal('siri_stop_id',currentOrigin?.siri_stop_id||'');setVal('lines','');updatePlanner();renderSelectedStops();notice('Route swapped. Press ➜ to fetch.');status('Route swapped. Press ➜ to fetch.');}
async function loadRoute(opts={}){if(loadInProgress){status('A route load is already in progress.');return}loadInProgress=true;showLoading(opts.refresh?'Refreshing route...':'Loading route...');status(opts.refresh?'Refreshing planned trips and live evidence...':'Loading planned trips and live evidence...');try{await resolveOriginIds();let url='/api/route?'+qs({origin_code:val('origin_code'),dest_code:val('dest_code'),gtfs_stop_id:val('gtfs_stop_id'),siri_stop_id:val('siri_stop_id'),lines:val('lines'),minutes:val('minutes'),limit:val('limit')||60,siri_time_filter:'0'});let data=await fetch(url).then(r=>r.json());routeData=data;rows=data.rows||[];selectedRow=null;renderAll(data);let cl=data.api?.common_line_validation||{};let msg=`Loaded ${rows.length} trips. ${cl.message||''}`;if(!val('lines'))msg+=' Preferred lines are empty - using automatic direct-line detection.';status(msg)}catch(e){status('Route load failed: '+e);el('rows').innerHTML=`<div class="empty">Route load failed: ${esc(e)}</div>`}finally{loadInProgress=false;hideLoading()}}
function refreshRoute(){if(!val('origin_code')){notice('No source station selected.');return}loadRoute({refresh:true})}
function setupAutoRefresh(){if(autoRefreshTimer){clearInterval(autoRefreshTimer);autoRefreshTimer=null}let sec=parseInt(val('auto_refresh')||'0',10)||0;if(sec>0){autoRefreshTimer=setInterval(()=>{if(routeData&&!loadInProgress)refreshRoute()},sec*1000);status(`Auto refresh enabled every ${sec} seconds.`)}else{status('Auto refresh disabled.')}}
function clearRouteData(){routeData=null;rows=[];selectedRow=null;rowMarkers={};routeLayer.clearLayers();busLayer.clearLayers();el('rows').innerHTML='<div class="empty">Press ➜ to load planned trips.</div>';el('diagnostics').innerHTML='<div class="muted">No data loaded.</div><div id="logLines"></div>';el('bottomStats').textContent='No route loaded yet.';status('Cleared route data.');}
function renderAll(data){renderSelectedStops();renderMapData(data);renderRows(data);renderDiagnostics(data)}
function routeColor(line){let colors={'36':'#0b67d1','56':'#15803d','71':'#b77900','68':'#b91c1c'};return colors[String(line)]||'#6d28d9'}
function renderMapData(data){routeLayer.clearLayers();busLayer.clearLayers();rowMarkers={};rowMarkerMeta={};let bounds=[];
  // Minimal map behavior: one visible marker per physical live vehicle, plus one
  // ghost/inferred marker per row when no live vehicle exists. Older builds created
  // several markers for the same GPS vehicle, which looked like a cloud of buses.
  const liveMarkersByRef={};
  rows.forEach((r,i)=>{
    let live=r.live_vehicle_location;
    if(live&&live.lat&&live.lon){
      const ref=String(live.vehicle_ref||`${live.lat},${live.lon},${r.line||''}`);
      if(liveMarkersByRef[ref]){
        rowMarkers[i]=liveMarkersByRef[ref];
        rowMarkerMeta[i]=liveMarkersByRef[ref]._meta||{};
        return;
      }
      const lat=Number(live.lat), lon=Number(live.lon);
      addBusMarker(i,lat,lon,r,'live_vehicle',`Line ${r.line} live vehicle ${live.vehicle_ref||''}`,false);
      liveMarkersByRef[ref]=rowMarkers[i];
      if(rowMarkers[i]) rowMarkers[i]._meta={lat,lon,kind:'live_vehicle',label:`Line ${r.line} live vehicle ${live.vehicle_ref||''}`};
      bounds.push([lat,lon]);
      return;
    }
    const path=(data.route_paths||[]).find(p=>String(p.line||'')===String(r.line||''));
    let lat=null,lon=null;
    if(path&&path.points&&path.points.length){
      let pts=path.points.filter(x=>x.lat&&x.lon);
      let mid=pts[Math.min(pts.length-1,Math.floor(pts.length/2))];
      if(mid){lat=Number(mid.lat);lon=Number(mid.lon);}
    }
    if((lat===null||lon===null)&&data.origin&&data.origin.lat&&data.origin.lon){
      let j=jitter(Number(data.origin.lat),Number(data.origin.lon),i,42+i*6);lat=j[0];lon=j[1];
    }
    if(lat!==null&&lon!==null){addBusMarker(i,lat,lon,r,r.status||'ghost',`Line ${r.line} ${r.scheduled_time} - inferred`,false);bounds.push([lat,lon]);}
  });
  if(data.origin&&data.origin.lat&&data.origin.lon)bounds.push([data.origin.lat,data.origin.lon]); if(data.destination&&data.destination.lat&&data.destination.lon)bounds.push([data.destination.lat,data.destination.lon]);
  if(bounds.length)map.fitBounds(bounds,{padding:[48,48],maxZoom:15}); setTimeout(loadVisibleStops,650);
}
function jitter(lat,lon,i,radius){let a=(i*137.5)*Math.PI/180, dlat=Math.cos(a)*radius/111320, dlon=Math.sin(a)*radius/(111320*Math.cos(lat*Math.PI/180));return [lat+dlat,lon+dlon]}
function addBusMarker(i,lat,lon,row,kind,label,offset){let marker=L.marker([lat,lon],{icon:busIcon(row,kind)}).bindPopup(busPopup(i,row,kind,label,offset));marker.on('click',()=>{selectedRow=i;highlightRow(i,false)});marker.addTo(busLayer);rowMarkers[i]=marker;rowMarkerMeta[i]={lat,lon,kind,label};}
function busPopup(i,row,kind,label,offset){return `<b>${esc(label||('Line '+(row.line||'?')))}</b><br><span class="muted">${esc(kind||row.status||'bus')}</span>${offset?'<br><span class="muted">Marker offset to avoid overlap.</span>':''}<br><button class="tiny green" onclick="showRowDetails(${i},true)">Show row details</button><button class="tiny" onclick="focusMarker(${i})">Focus marker</button>`}
function drawRouteForRow(i){
  routeLayer.clearLayers();
  if(!routeData||!rows[i])return;
  let r=rows[i], line=String(r.line||'');
  let paths=(routeData.route_paths||[]).filter(p=>String(p.line||'')===line);
  if(!paths.length)return;
  let p=paths[0];
  let pts=(p.points||[]).filter(x=>x.lat&&x.lon).map(x=>[Number(x.lat),Number(x.lon)]);
  if(pts.length>1){L.polyline(pts,{color:p.color||routeColor(line),weight:5,opacity:.82,dashArray:r.route_warning?'8 8':null}).bindPopup(`<b>Line ${esc(line)}</b><br>${esc(p.route_long_name||'GTFS stop path')}`).addTo(routeLayer);}
  (p.points||[]).forEach(x=>{if(!x.lat||!x.lon||!x.code)return;L.marker([x.lat,x.lon],{icon:dotIcon('route')}).bindPopup(popupForStop(x,'Route stop')).addTo(routeLayer);});
}
function renderRows(data){let box=el('rows');if(!rows.length){let fc=data.api?.filtered_counts||{}, dv=data.api?.destination_validation||{}, corr=data.api?.route_corrections||{};box.innerHTML=`<div class="empty"><b>No visible planned trips.</b><br>Try widening minutes, clearing preferred lines, or choosing another destination.<br><span class="muted">Raw planned ${fc.planned_raw??0}; after time ${fc.future_after_time_filter??0}; after direct-line filter ${fc.after_common_lines_and_preferences??0}; destination warnings ${dv.invalid_kept??0}</span></div>${routeSuggestionsHtml(corr)}`;return}
  let corr=data.api?.route_corrections||{};box.innerHTML=rows.map((r,i)=>rowHtml(r,i)).join('')+routeSuggestionsHtml(corr,true);}

function routeSuggestionsHtml(corr,compact=false){
  let items=(corr&&corr.suggestions)||[];
  if(!items.length)return '';
  let title=compact?'Possible station corrections':'Suggested corrected routes';
  return `<div style="margin:8px 0 4px"><b>${esc(title)}</b><div class="muted">These are nearby station pairs that share direct public lines. Use this when the selected stop is probably wrong-side or too exact.</div></div>`+items.map((s,idx)=>{
    let payload=stopPayload(s);
    let valid=(s.valid_lines||[]).join(', ')||'none';
    let questionable=(s.questionable_lines||[]).join(', ')||'none';
    let cls=(s.valid_lines||[]).length?'suggestionCard good':'suggestionCard';
    return `<div class="${cls}"><div class="suggestionTitle">${idx+1}. ${esc(s.summary||'Suggested route')}</div><div class="suggestionStops">${esc((s.origin?.name||s.origin?.code||'From')+' - '+(s.origin?.code||''))} → ${esc((s.destination?.name||s.destination?.code||'To')+' - '+(s.destination?.code||''))}</div><div class="muted">Walk: From ${esc(s.origin_walk_m||0)}m • To ${esc(s.destination_walk_m||0)}m</div><div class="suggestionLines"><span class="suggestionLine">valid: ${esc(valid)}</span><span class="suggestionLine">questionable: ${esc(questionable)}</span></div><button class="tiny green" onclick="selectSuggestionPair('${payload}')">Use this route</button></div>`;
  }).join('');
}

function rowHtml(r,i){let statusClass='status-'+esc(r.status||'ghost');let live=r.live_vehicle_location;let evidence=live?`GPS ${esc(live.vehicle_ref||'')}`:(r.siri?.has_siri?esc(r.siri.text||'SIRI match'):'No SIRI match');let warn=r.route_warning?`<div class="warn small">⚠ ${esc(r.route_warning)}</div>`:'';return `<div class="busItem ${statusClass}" id="busItem${i}"><div class="busRow" onclick="toggleRow(${i})"><div class="line">${esc(r.line)}</div><div><div class="time">${esc(r.scheduled_time||'--:--')}</div><div class="muted">${r.minutes??'?'} min</div></div><div><span class="badge">${esc(r.emoji||'🚌')} ${esc(r.label||'')}</span><div class="muted">${evidence}</div>${warn}</div><div><div class="action">${esc(actionText(r))}</div><div class="muted">${esc(r.advice||'')}</div></div></div><div id="detail${i}" class="detail hidden"></div></div>`}
function actionText(r){let a=String(r.action||'').toLowerCase();if(a==='run')return '🏃 RUN';if(a==='walk')return '🚶 WALK';if(a==='wait')return '⏳ WAIT';if(a==='stop')return '🛑 STOP';return r.action_symbol||'?'}
function toggleRow(i){if(selectedRow===i && !el('detail'+i).classList.contains('hidden')){el('detail'+i).classList.add('hidden');el('detail'+i).innerHTML='';selectedRow=null;return}showRowDetails(i,true)}
window.showRowDetails=(i,focus)=>{selectedRow=i;document.querySelectorAll('.busItem').forEach(x=>x.classList.remove('selected'));let item=el('busItem'+i);if(item)item.classList.add('selected');document.querySelectorAll('.detail').forEach(x=>{x.classList.add('hidden');x.innerHTML=''});let r=rows[i]||{};let d=el('detail'+i);if(!d)return;d.innerHTML=detailHtml(r,i);d.classList.remove('hidden');drawRouteForRow(i);if(focus)focusMarker(i,true);if(item)item.scrollIntoView({behavior:'smooth',block:'nearest'});}
function detailHtml(r,i){let s=r.siri||{}, live=r.live_vehicle_location, diag=r.live_location_diagnostics||{}, dv=r.destination_validation||{};let attempts=(diag.attempts||[]).slice(0,8).map(a=>`<li><span class="mono">${esc(a.status_code||'')}</span> ${esc(a.reason||a.url||'')}</li>`).join('');return `<div><b>Line ${esc(r.line)} • ${esc(r.scheduled_time)}</b> <button class="tiny" onclick="focusMarker(${i})">Focus marker</button><div class="muted">${esc(r.route_long_name||'')}</div><div class="detailGrid"><div class="detailBox"><b>${esc(r.emoji||'')} ${esc(r.label||'')}</b><br><span class="muted">${esc(r.why||'')}</span></div><div class="detailBox"><b>${esc(actionText(r))}</b><br><span class="muted">${esc(r.advice||'')} • trust ${esc(r.trust||'?')}</span></div><div class="detailBox"><b>SIRI evidence</b><br><span class="muted">${esc(s.text||'No SIRI match')}</span><br><span class="muted">${esc(s.detail||'')}</span></div><div class="detailBox" ${live?`onclick="focusMarker(${i})" style="cursor:pointer"`:''}><b>Live location</b><br><span class="muted">${live?`lat ${esc(live.lat)}, lon ${esc(live.lon)}, vehicle ${esc(live.vehicle_ref||'')} • click to zoom`:esc(diag.reason||'No live coordinates found')}</span></div><div class="detailBox"><b>Destination / direction</b><br><span class="muted">${esc(r.direction_advice||dv.reason||'Not checked')}</span></div></div><details><summary>Vehicle-location attempts</summary><ul>${attempts||'<li>No direct vehicle lookup was attempted for this row.</li>'}</ul></details><details><summary>Raw row</summary><pre class="debug">${esc(JSON.stringify(r,null,2))}</pre></details></div>`}
window.focusMarker=(i,soft)=>{let m=rowMarkers[i];if(!m){status('No marker found for this row.');return}let ll=m.getLatLng();map.setView(ll,Math.max(map.getZoom(),17),{animate:true});m.openPopup();let icon=m.getElement();if(icon){icon.classList.add('focusPulse');setTimeout(()=>icon.classList.remove('focusPulse'),1500)}if(!soft)highlightRow(i,false)}
function highlightRow(i,scroll=true){document.querySelectorAll('.busItem').forEach(x=>x.classList.remove('selected'));let item=el('busItem'+i);if(item){item.classList.add('selected');if(scroll)item.scrollIntoView({behavior:'smooth',block:'nearest'})}}
function renderDiagnostics(data){let fc=data.api?.filtered_counts||{}, dv=data.api?.destination_validation||{}, cl=data.api?.common_line_validation||{};let warnings=[];if(cl.preferred_ignored)warnings.push('Preferred lines did not match the direct route. Showing common lines instead.');if(cl.status==='no_common_lines')warnings.push('No common public line numbers were found between From and To in the selected time window.');if(dv.invalid_kept)warnings.push(`${dv.invalid_kept} common-line trips still have direction/destination warnings.`);if(!rows.length&&fc.planned_raw)warnings.push('Planned rows existed, but the common-line route filter produced no direct trips.');let corr=data.api?.route_corrections||{};if((corr.suggestions||[]).length)warnings.push(`${corr.suggestions.length} nearby route correction suggestion(s) found.`);let common=(cl.common_lines||[]).join(', ')||'none';let display=(cl.display_lines||[]).join(', ')||'none';el('bottomStats').textContent=`${rows.length} trips • raw ${data.planned_count??0} • SIRI ${data.siri_count??0} • live ${data.vehicle_count??0} • common lines: ${common}`;el('diagnostics').innerHTML=`<div class="countGrid"><div class="count"><div class="muted">Raw planned</div><b>${data.planned_count??0}</b></div><div class="count"><div class="muted">Visible trips</div><b>${data.visible_planned_count??rows.length}</b></div><div class="count"><div class="muted">SIRI records</div><b>${data.siri_count??0}</b></div><div class="count"><div class="muted">Live vehicles</div><b>${data.vehicle_count??0}</b></div></div><div class="lineChips"><span class="lineChip">Common: ${esc(common)}</span><span class="lineChip">Displayed: ${esc(display)}</span>${cl.preferred_ignored?'<span class="lineChip warn">Preferred ignored</span>':''}</div>${warnings.map(w=>`<div class="warn">${esc(w)}</div>`).join('')}<div class="ok">${esc(cl.message||'Route validation not checked.')} Direction/path check: checked ${dv.checked_variants??0} variants, warnings ${dv.invalid_kept??0}, unknown ${dv.unknown_kept??0}.</div>${routeSuggestionsHtml(corr,true)}<details ${debugOpen?'open':''}><summary>Raw diagnostics</summary><pre class="debug">${esc(JSON.stringify({api:data.api, sample_rows:rows.slice(0,3)},null,2))}</pre></details><details open><summary>Session log</summary><div id="logLines"></div></details>`;renderLogLines();}
function toggleDebug(){debugOpen=!debugOpen; if(routeData)renderDiagnostics(routeData)}
async function loadVisibleStops(){clearTimeout(visibleStopTimer);visibleStopTimer=setTimeout(async()=>{try{let b=map.getBounds();let req=++visibleStopReq;let data=await fetch('/api/stops_around?'+qs({city:val('city')||'ירושלים',south:b.getSouth(),west:b.getWest(),north:b.getNorth(),east:b.getEast(),limit:550})).then(r=>r.json());if(req!==visibleStopReq)return;renderVisibleStops(data.stops||[])}catch(e){console.warn(e)}},350)}
function renderVisibleStops(stops){cityStopLayer.clearLayers();let active=new Set([currentOrigin?.stop_code,currentDest?.stop_code].filter(Boolean).map(String));(stops||[]).forEach(s=>{if(!s.lat||!s.lon)return;let code=String(s.code||s.stop_code||'');if(active.has(code))return;L.marker([s.lat,s.lon],{icon:dotIcon('')}).bindPopup(popupForStop(s,'Station')).addTo(cityStopLayer);});}
map.on('moveend zoomend',loadVisibleStops);
loadConfig();
</script>
</body>
</html>
"""

if __name__ == "__main__":
    serve_app(INDEX_HTML, 8765)
