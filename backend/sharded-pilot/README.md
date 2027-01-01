# Source-only GTFS cache builder (Node)
This reproduces the current Israel Ministry of Transport static GTFS layout from a supplied, pinned official ZIP. It does not fetch, publish or contain the GTFS/OSM datasets. Node 22, unzip and a build environment with sufficient memory/disk required. Run:
```sh
node build-gtfs.mjs /path/to/gtfs.zip YOUR_VERIFIED_SHA256 /new/output
```
The builder refuses a changed hash, existing output directory, missing/duplicate expected resources and calendar overrides. Build results are not live ETA. Keep separate OSM tiles and their provenance, and only form runtime-data.json after that evidence is verified. A failed partial output must not be promoted. Do not redistribute data without checking source terms. Existing fixture builder illustrates required runtime layout.
Local pinned Dec31 snapshot: 262432 trips, 474 invalid nonmonotonic/excluded trips, 9899434 valid stop-time rows; 516 decompressed GTFS files equal previously verified snapshot; 40 endpoint and 9 HTTP checks passed with the separate verified existing OSM tiles. No public data or deployment.

Official MoT developer guidance (updated 2026-11-04): https://www.gov.il/he/pages/gtfs_general_transit_feed_specifications . Use the current israel-public-transportation.zip for public apps; the prospective Gtfs_10_days.zip is development-only. This repository intentionally contains no bulk feed or derivative data. The source terms disclaim accuracy/liability and may change. The CI below uses invented inputs only:
```sh
node test-gtfs-builder.mjs
```
