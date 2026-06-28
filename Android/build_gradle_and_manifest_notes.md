# Should I Run? Android next integration notes

## 1. Add MapLibre dependency

In `app/build.gradle.kts`:

```kotlin
dependencies {
    implementation("org.maplibre.gl:android-sdk:13.3.0")
}
```

Make sure `mavenCentral()` exists in `settings.gradle.kts` or the relevant repositories block.

## 2. AndroidManifest.xml

You already need internet for Open Bus. For the map and later GPS:

```xml
<uses-permission android:name="android.permission.INTERNET" />

<!-- Later, for GPS/current location -->
<uses-permission android:name="android.permission.ACCESS_FINE_LOCATION" />
<uses-permission android:name="android.permission.ACCESS_COARSE_LOCATION" />
```

Do not request runtime location permission until GPS is actually implemented.

## 3. Zero-routes fix

The Android ViewModel must use:

```kotlin
api.fetchPlannedTripsForStopCode(
    stopCode = fromStopCode,
    preferredGtfsStopId = fromGtfsStopId,
    minutesAhead = 160
)
```

not only:

```kotlin
api.fetchPlannedTrips(fromGtfsStopId)
```

Reason: a hardcoded GTFS stop ID can be stale or not valid for the current service date.

## 4. Non-destructive validation

Do not hide all rows just because destination/common-line validation failed.

Safer UX:

- If direct/common line exists: show direct/common rows.
- If no common line was confirmed but origin planned rows exist: show them as "unvalidated".
- If SIRI exists but public line is unclear: show it as "live but unidentified".
- If planned exists but no SIRI match: show it as "schedule only / ghost".

This preserves your product idea:

"The useful app is not the one that repeats official data.
The useful app is the one that tells you when official data is probably lying."

## 5. Map MVP scope

This kit gives you:

- origin marker
- destination marker
- GTFS route polylines from `/gtfs_ride_stops/list?gtfs_ride_ids=...`
- SIRI vehicle markers from `/siri_vehicle_locations/list`
- Compose wrapper around MapLibre Native MapView

Next after this:

1. connect RouteMapUiState to your real MainViewModel state
2. add route search UI using `api.searchStops(city, query)`
3. add station dots in current map viewport
4. add GPS/current location
5. add nearest-stop suggestions
