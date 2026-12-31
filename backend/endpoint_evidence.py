"""Classify scrubbed same-day summary evidence, never passenger duration."""
import re
from datetime import date

REQUIRED = {
    "route", "local_date", "scheduled_start", "scheduled_end", "first_observed",
    "later_observed", "last_observed", "first_origin_distance_m",
    "later_origin_distance_m", "last_terminal_distance_m", "origin_parked",
    "source_progress_confirmed", "same_recorded_location", "last_confirmed_progress",
    "journey_distance_from_start_m", "reported_velocity", "reported_velocity_inconsistent",
    "actual_arrival_known", "raw_rows", "unique_source_rows", "unique_timestamp_location_groups",
}
CLOCK = re.compile(r"(?:[01][0-9]|2[0-3]):[0-5][0-9]:[0-5][0-9]")
DATE = re.compile(r"[0-9]{4}-[0-9]{2}-[0-9]{2}")


def _clock(value):
    return type(value) is str and CLOCK.fullmatch(value) is not None


def _nonnegative(value):
    return type(value) is int and value >= 0


def _optional_nonnegative(value):
    return value is None or _nonnegative(value)


def _valid(record):
    if type(record) is not dict or set(record) != REQUIRED:
        return False
    r = record
    if type(r["route"]) is not str or not r["route"].isascii() or not r["route"].isdigit():
        return False
    if type(r["local_date"]) is not str or not DATE.fullmatch(r["local_date"]):
        return False
    try:
        date.fromisoformat(r["local_date"])
    except ValueError:
        return False
    if not all(_clock(r[k]) for k in ("scheduled_start", "scheduled_end", "first_observed",
                                     "later_observed", "last_observed")):
        return False
    if not r["scheduled_start"] < r["scheduled_end"] or not r["first_observed"] < r["later_observed"] <= r["last_observed"]:
        return False
    if r["last_confirmed_progress"] is not None and not (
        _clock(r["last_confirmed_progress"]) and r["later_observed"] <= r["last_confirmed_progress"] <= r["last_observed"]
    ):
        return False
    if not all(_nonnegative(r[k]) for k in ("first_origin_distance_m", "later_origin_distance_m", "last_terminal_distance_m")):
        return False
    if not all(_optional_nonnegative(r[k]) for k in ("journey_distance_from_start_m", "reported_velocity")):
        return False
    if not all(type(r[k]) is bool for k in ("source_progress_confirmed","same_recorded_location","actual_arrival_known")):
        return False
    if not all(r[k] is None or type(r[k]) is bool for k in ("origin_parked","reported_velocity_inconsistent")):
        return False
    if type(r["raw_rows"]) is not int or r["raw_rows"] < 2:
        return False
    counts = [r["unique_source_rows"],r["unique_timestamp_location_groups"]]
    if all(x is None for x in counts) or not all(
        x is None or (type(x) is int and 2 <= x <= r["raw_rows"]) for x in counts
    ):
        return False
    if all(x is not None for x in counts) and counts[1] > counts[0]:
        return False
    return True


def classify_endpoint_summary(record):
    """Dict of evidence classification and permanently denied passenger metrics.

    Explicit confirmation is an upstream summary fact, not inferred here
    from a distance threshold, reported velocity, nominal schedule, or row count.
    """
    result = {
        "classification": "UNAVAILABLE",
        "endpoint_coverage": "UNVERIFIED",
        "actual_passenger_duration_seconds": None,
        "eligible_for_full_ride": False,
        "eligible_for_wait": False,
        "eligible_for_segment": False,
        "live_eta": None,
    }
    if not _valid(record):
        return result
    r = record
    # Any claimed arrival would need a separate evidence type. This narrow
    # contract has no boarding/alighting or endpoint-coverage proof.
    if r["actual_arrival_known"]:
        return result
    if (r["source_progress_confirmed"] and not r["same_recorded_location"]
            and r["last_confirmed_progress"] is not None
            and r["later_origin_distance_m"] > r["first_origin_distance_m"]
            and r["journey_distance_from_start_m"] != 0):
        result["classification"] = "PROGRESS_ONLY"
    elif (not r["source_progress_confirmed"] and r["same_recorded_location"]
          and r["last_confirmed_progress"] is None
          and r["later_origin_distance_m"] == r["first_origin_distance_m"]
          and r["journey_distance_from_start_m"] == 0
          and r["unique_timestamp_location_groups"] is not None):
        result["classification"] = "NO_PROGRESS_EVIDENCE"
    return result
