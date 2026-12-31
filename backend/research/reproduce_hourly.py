"""Reproduce fixed February weekday reference across eligible scheduled-hour buckets."""
import json, datetime, hashlib, statistics, collections, pathlib, importlib.util
import sys
if len(sys.argv)!=2: raise SystemExit("usage: reproduce_hourly.py EVIDENCE_ROOT (contains holdout-week and weekday-sample)")
ROOT=pathlib.Path(sys.argv[1]).resolve()
H=ROOT/'holdout-week'; W=ROOT/'weekday-sample'
sp=importlib.util.spec_from_file_location('mot_history',H/'mot_history.py');m=importlib.util.module_from_spec(sp);sp.loader.exec_module(m)
DEV=[f'2026-02-{i:02}' for i in range(22,27)]; HOLD=[f'2026-02-{i:02}' for i in range(15,20)]
TZ=m.TZ
load=lambda p:json.loads(p.read_text())
digest=lambda p:hashlib.sha256(p.read_bytes()).hexdigest()
def observations(path,day):
    p=load(path); tested=m.summarize(p,day,1)
    rows=p['result']['records']; assert tested['reported_total']==len(rows)==p['result']['total']
    by_id=collections.Counter(str(x['TripId']) for x in rows); by_time=collections.defaultdict(list)
    for x in rows:
        try:
            if not all(type(x.get(k)) is type(v) and x[k]==v for k,v in m._route(1).items()) or x['trip_dt']!=day or not str(x['TripId']).isdigit() or not 1<=int(x['TripId'])<=10**15 or by_id[str(x['TripId'])]!=1:continue
            if m._missing(x['bitzua_history_start_dt']) or m._missing(x['bitzua_history_end_dt']):continue
            start=m._local_stamp(x['bitzua_history_start_dt']); end=m._local_stamp(x['bitzua_history_end_dt']); plan=m._local_stamp(day+' '+x['trip_time']+':00')
            duration=int((end-start).total_seconds());delay=int((start-plan).total_seconds())
            if 0<duration<=43200 and abs(delay)<=43200:by_time[x['trip_time']].append(duration)
        except (ValueError,TypeError,KeyError):continue
    return {t:v[0] for t,v in by_time.items() if len(v)==1}
def checked_routes(routes,licenses,day):
    gt=[x for x in routes if x['date']==day and x['line_ref']==20272 and x['operator_ref']==16 and x['route_mkt']=='11509' and x['route_direction']=='1' and x['route_alternative']=='0']
    lic=[x for x in licenses if x['rishui_date']==day and x['origin_station_cd']==1094 and x['destination_station_cd']==3144]
    assert len(gt)==len(lic)==1
    return gt[0],lic[0]
lr=load(H/'license-holdout.json')['result']; routes=load(H/'gtfs-holdout.json'); rides=load(H/'gtfs-rides.json')
assert len(routes)==lr['total']==len(lr['records'])==10 and len(rides)==274
dev_lr=load(W/'license-weekdays.json')['result']; dev_routes=load(W/'gtfs-weekdays.json')
assert len(dev_routes)==dev_lr['total']==len(dev_lr['records'])==8
dev={}; hold={}; planned={}; evidence={}
for day in DEV:
    path=H/'development'/('mot-'+day+'.json')
    if day!='2026-02-22': checked_routes(dev_routes,dev_lr['records'],day)
    else: assert digest(path)=='dc8591b98aa0151a9fd5f2a92ac5cc1cac2eeeda413feecc4b81a52a5fcd3c71'
    dev[day]=observations(path,day);evidence[path.name]=digest(path)
for day in HOLD:
    gt,lic=checked_routes(routes,lr['records'],day)
    matching=[r for r in rides if r['gtfs_route_id']==gt['id'] and r['gtfs_route__date']==day]
    assert len(matching)==lic['trips_count']
    schedule=collections.defaultdict(list)
    for r in matching:
        start=datetime.datetime.fromisoformat(r['start_time']); end=datetime.datetime.fromisoformat(r['end_time'])
        local=start.astimezone(TZ);assert local.date().isoformat()==day
        delta=int((end-start).total_seconds())
        if 0<delta<=43200:schedule[local.strftime('%H:%M')].append(delta)
    planned[day]={t:v[0] for t,v in schedule.items() if len(v)==1}
    path=H/('mot-'+day+'.json'); hold[day]=observations(path,day);evidence[path.name]=digest(path)
buckets=[]
for hour in range(24):
    within=lambda t:int(t[:2])==hour
    d=[(day,t,v) for day in DEV for t,v in dev[day].items() if within(t)]
    h=[(day,t,v,planned[day][t]) for day in HOLD for t,v in hold[day].items() if within(t) and t in planned[day]]
    all_h=sum(within(t) for day in HOLD for t in hold[day]); sched=sum(within(t) for day in HOLD for t in planned[day])
    days_d=len({x[0] for x in d});days_h=len({x[0] for x in h})
    if len(d)<10 or len(h)<10 or days_d<4 or days_h<4:
        continue
    vals=[x[2] for x in d]; prior=statistics.median(vals);lo=min(vals);hi=max(vals)
    a=[x[2] for x in h];b=[x[3] for x in h]
    med=lambda xs:statistics.median(xs)
    buckets.append(dict(hour=hour,training_n=len(d),training_days=days_d,holdout_n=len(h),holdout_days=days_h,holdout_valid_recorded=all_h,holdout_scheduled=sched,median_seconds=prior,range_seconds=[lo,hi],scheduled_range_seconds=[min(b),max(b)],scheduled_median_seconds=med(b),holdout_range_hits=sum(lo<=v<=hi for v in a),mae_median_seconds=med([abs(v-prior) for v in a]),mae_timetable_seconds=med([abs(v-t) for v,t in zip(a,b)])))
summary=dict(schema_version=1,kind='HISTORICAL_DESCRIPTIVE_WHOLE_ROUTE_HOURLY',route=509,direction=1,origin_stop_code='1094',destination_stop_code='3144',timezone='Asia/Jerusalem',training_dates=DEV,holdout_dates=HOLD,minimum_samples_each=10,minimum_days_each=4,coverage='PARTIAL',endpoint_stop_join='UNVERIFIED',live_eta=None,wait_seconds=None,segment_seconds=None,calibrated_forecast=False,buckets=buckets,evidence_sha256=evidence,source_urls=[m.SOURCE_URL,'https://data.gov.il/he/datasets/ministry_of_transport/licensing_bus_system/58593e9b-2d71-4c39-8663-b34ab29607ab','https://open-bus-stride-api.hasadna.org.il/docs'],limitations='Ten February weekdays. Whole-route records, not observed passenger durations or stop-level arrival times. Holdout uses exact route/date/scheduled departure time, not trip-ID joins; unmatched records excluded. Fixed prior and descriptive range, not calibrated or live. Hours were selected on sufficient sample/day coverage; performance is exploratory, not confirmatory.')
q=next(x for x in buckets if x['hour']==15)
assert (q['training_n'],q['holdout_n'],q['median_seconds'],q['range_seconds'],q['holdout_range_hits'],q['mae_median_seconds'],q['mae_timetable_seconds'])==(15,15,3002,[2364,4297],12,463,1460)
print(json.dumps(summary,indent=2))
