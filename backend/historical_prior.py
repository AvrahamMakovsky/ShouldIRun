"""Fixed, evidence-bound historical planning sample, never a live prediction."""
from pathlib import Path
import hashlib
import json

PRIOR = Path(__file__).with_name('historical-prior-509.json')
PRIOR_SHA256 = 'a0c379ae827f78637b3553edf5265f1962d07376f9ae5b3a977c651bd68777d1'


def prior(direction, hour):
    if type(direction) is not int or direction not in (1, 2) or type(hour) is not int or not 0 <= hour <= 23:
        raise ValueError('invalid direction/hour')
    base = {'kind': 'HISTORICAL_DESCRIPTIVE_WHOLE_ROUTE_PRIOR', 'direction': direction,
            'scheduled_departure_hour_local': hour, 'coverage': 'UNAVAILABLE',
            'median_seconds': None, 'observed_range_seconds': None,
            'live_eta': None, 'wait_seconds': None, 'segment_seconds': None,
            'calibrated_forecast': False}
    if (direction, hour) != (1, 15):
        return {**base, 'reason': 'No independently verified historical sample for this direction/hour'}
    try:
        with PRIOR.open('rb') as stream:
            raw = stream.read(8193)
        if len(raw) > 8192 or hashlib.sha256(raw).hexdigest() != PRIOR_SHA256:
            raise ValueError('evidence pin mismatch')
        return json.loads(raw)
    except (OSError, ValueError, UnicodeError):
        return {**base, 'reason': 'Pinned historical evidence unavailable or invalid'}
