"""Pinned descriptive hourly data; no live prediction or network access."""
import json,hashlib
from pathlib import Path
DATA=Path(__file__).with_name('historical-hourly-509.json')
SHA256='d026ff34538eb52fd1b0d0b8376185a8935cc2aff33e127af04e315b7089d970'

def hourly(direction):
    if type(direction) is not int or direction not in (1,2):
        raise ValueError('invalid direction')
    base={'kind':'HISTORICAL_DESCRIPTIVE_WHOLE_ROUTE_HOURLY','direction':direction,'coverage':'UNAVAILABLE','buckets':[],'live_eta':None,'wait_seconds':None,'segment_seconds':None,'calibrated_forecast':False}
    if direction!=1:return base
    try:
        with DATA.open('rb') as f:raw=f.read(32769)
        if len(raw)>32768 or hashlib.sha256(raw).hexdigest()!=SHA256:return base
        return json.loads(raw)
    except (OSError,ValueError,UnicodeError):return base
