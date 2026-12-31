# ShouldIRun

An experimental transit reliability project for Israel. It compares official public timetables with independently checked historical evidence instead of presenting uncertain observations as a precise live ETA.

## Web preview
The static GitHub Pages frontend lives in `docs/`. It opens on the trip planner, with debounced stop-code or Hebrew city/name autocomplete, explicit selection when names are ambiguous, map-pin locations and bounded scheduled directions, dated scheduled direct routes and a bounded one-transfer scan. The Reliability tab contains (1) a fixed route 509 historical reference covering 18 eligible hours from 06:00–23:59 across ten February 2026 weekdays and (2) a general historical route explorer. The explorer queries public GTFS and Ministry data directly in the browser, using the user-selected line and service date, then an exact operator/route/direction/variant selection. The same-weekday comparison supports three or five explicit historical dates, rejects ambiguous or changed routes and cross-date cluster mismatches, pools only terminal route-day results, shows excluded dates, and requires at least ten observations across two dates per displayed historical hour. Mean sampled daily minima/maxima are shown separately for the selected month when at least ten recorded trips across two sample dates are available; this is not full-month coverage. It keeps scheduled and recorded values separate, reports partial data, and does not fetch personal location or make live ETA claims. Route planning is timetable-only, with exact same-trip endpoint validation and a limited transfer sample, not a full live routing service. The separate Python route-verification engine remains local.

## Full web route verifier (local)
Run `cd backend && python3 -B web_candidate.py` with Python 3. The server binds to loopback only. Enter two public stop codes. It queries public transport data on demand; do not expose the diagnostic backend directly to the public internet. Live or planned evidence is not passenger travel time, and a route-level historical sample is not a stop-level measured journey. Hosted backend integration remains separate.

## Native Android
`ShouldIRunAndroid/` holds the earlier Kotlin/Compose prototype source from the tested CI pilot, with empty default stop codes. New historical data presentation is not yet integrated there. Build locally using the Android SDK and compatible Gradle tooling; no signed release APK is bundled.

The older `WEB/` and `Android/` directories in the repository are legacy snapshots. The current release paths are `backend/`, `docs/` and `ShouldIRunAndroid/`.

## Tests
From `backend/`: `python3 -B -m unittest discover -v`; `node prior_ui_test.js`; `node history_ui_test.js`; `node archive_ui_test.js`. From `docs/`: `node ../tests/preview-test.js`; `node ../tests/route-explorer-test.js`; `node ../tests/route-explorer-multiday-ui-test.js`; `node ../tests/route-planner-test.js`; `node ../tests/route-planner-ui-test.js`; `node ../tests/stop-search-ui-test.js`. These checks are offline and include synthetic browser DOM checks; no actual browser layout or newest Android build is asserted.

## Public datasets
- Ministry of Transport: [recorded bus trips](https://data.gov.il/he/datasets/ministry_of_transport/bitzua_bus_trip/eafccff0-7552-44ee-8beb-26e5c3d94133), [route licensing](https://data.gov.il/he/datasets/ministry_of_transport/licensing_bus_system/58593e9b-2d71-4c39-8663-b34ab29607ab), [DataGov terms](https://data.gov.il/he/terms-of-use).
- [Open Bus / Public Knowledge Workshop STRIDE](https://open-bus-stride-api.hasadna.org.il/docs). Public route-level examples are included to reproduce the tests; no rider identities or private trip records are included.

This is independent research, not a government or operator service. Historical aggregate results apply only to the stated sample. Data retains its source terms; the project owner's software-license choice is not yet specified.
