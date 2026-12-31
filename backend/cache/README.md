# Static transit and place cache
A local read-only prototype. It does not provide a hosted server, live ETA, observed passenger durations, walking-route distances, full transfer routing, or a public location-tracking service.

## Build reproducibly
Use Python 3.12+ with SQLite RTree and FTS5 trigram support. Obtain the official Ministry GTFS feed from https://gtfs.mot.gov.il/gtfsfiles/israel-public-transportation.zip and a dated public OSM extract from https://download.geofabrik.de/asia/israel-and-palestine/index.html. Check the source revisions and file hashes. Never overwrite a serving snapshot: build a new immutable database, inspect the metadata and verify the read-only API, then select the new database path. Do not commit the large generated files.
```sh
python -m venv .venv
. .venv/bin/activate
pip install -r requirements.txt
python gtfs_cache.py /path/feed.zip gtfs-NEW.sqlite SOURCE_REVISION
python osm_places.py /path/region.osm.pbf osm-NEW.sqlite OSM_REVISION
python -B -m unittest -v test_gtfs_cache.py test_osm_places.py
python cache_api.py gtfs-NEW.sqlite osm-NEW.sqlite --port 8082
```
The API listens on loopback only and suppresses request logging:
- GET /health — snapshot revisions and quarantine count
- GET /stops?q=Science+Campus — bilingual indexed stop lookup
- GET /places?q=Safra+Square+Jerusalem — named places/addresses; optional city parameter, matching stops within 500 m
- GET /nearby?lat=31.7802&lon=35.2236&radius=500 — straight-line nearby stops, not walking routes
- GET /direct?from=42012&to=10357&date=2026-12-31&time=15%3A00%3A00 — exact GTFS snapshot stop IDs, scheduled direct bus route(s), service days and pickup/drop-off rules
- GET /shape?id=159664 — exact GTFS snapshot geometry by shape ID

The Dec 30, 2026 feed was independently fetched (151,578,252 bytes, SHA-256 ad0869ff25dcfbc21ae641983267b60cf42de2515eeebb943394b7185b6cffe0, source timestamp 2026-12-30T17:39:59Z). Actual import: 37 agencies, 7,817 routes, 33,466 calendar rows, 35,537 stops, 305,683 trips, 11,644,840 times, 7,301,460 shape points, 503 source trips quarantined for nonmonotonic chronology after sorting their sequence. This source spans 2026-12-31 to 2027-01-30; these are calendar bounds, not proof of continuous service. The 1,347,596,288-byte SQLite cache passed quick_check. Six line 509 results (15:10–16:50 departures, 26m26s ride) matched published schedule; no histories or real-time feeds imported.
The dated 2026-12-30 public Geofabrik Israel/Palestine extract produced a separate 116,105,216-byte OSM SQLite cache with 380,082 indexed node/way place/address features. PG/OSM relations and full municipal polygon matching are not included. Way coordinates are approximate representative points. Locality suffixes constrain to a small mapped settlement area, not its verified boundary. Exact address/stop ambiguity requires explicit selection. Stop proximity is straight-line only and may include non-bus transit modes.
Real local HTTP acceptance: health, exact six 509 journeys, Safra Square near-stop matching, Mahane Yehuda near-stop matching, and 547-point geometry passed. In an actual local API trace, Safra Square selected a mapped City Hall-area point and found stops 6167/6166 at ~78/83m; Mahane Yehuda found 6173/6172 at ~14/17m. Snapshot coordinates and stop codes are not recomputed as live vehicle or walking positions.

## Source and licensing
GTFS: Ministry of Transport, official source linked above. OSM data: © OpenStreetMap contributors, [ODbL](https://www.openstreetmap.org/copyright). The OSM derivative gazetteer must remain separate and be attributed/licensed appropriately if distributed. The code doesn't store contributor usernames, contact details, live positions or private address queries. Public Nominatim is not used (its usage policy prohibits autocomplete); no per-keystroke external geocoding traffic. Deployment and a scheduled feed refresh require a separate verified host and resource budget.
