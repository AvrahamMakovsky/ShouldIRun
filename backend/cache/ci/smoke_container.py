"""Public data only: verify read-only beta image entry point; no deployment."""
import json,time,urllib.request,urllib.parse
base='http://127.0.0.1:18082'
def check(path, body=None):
    headers={'Origin':'https://avrahammakovsky.github.io'}
    payload=None
    if body is not None:
        payload=json.dumps(body).encode();headers['Content-Type']='application/json'
    with urllib.request.urlopen(urllib.request.Request(base+path,data=payload,headers=headers),timeout=10) as response:
        assert response.status == 200
        assert response.headers['Cache-Control']=='no-store'
        assert response.headers['Access-Control-Allow-Origin']==headers['Origin']
        data=json.load(response)
    assert data['gtfs_revision']=='2026-12-30T17:39:59Z'
    assert data['osm_revision']=='2026-12-30'
    assert data['data_kind']=='STATIC_SNAPSHOT_NOT_LIVE_ETA'
    print(path.split('?')[0], 'PASS', flush=True)
    return data
for attempt in range(30):
    try: health=check('/health');break
    except OSError:
        if attempt==29: raise
        time.sleep(2)
assert health['status']=='ready' and health['invalid_trips']==503
stops=check('/stops',{'q':'ence camp b'})['stops'];assert any(str(row['code'])=='1094' for row in stops)
places=check('/places',{'q':'Safra Square','city':'Jerusalem'})['places'];assert places
near=check('/nearby',{'lat':31.784,'lon':35.223,'radius':500})['stops'];assert near
routes=check('/direct?from=42012&to=10357&date=2026-12-31&time=15%3A00%3A00')['routes'];assert len(routes)==6
shape=check('/shape?id=159664');assert len(shape['coordinates'])==547
print('6/6 public fixture smoke checks passed; not a live ETA or deployed service')
