package com.avraam.shouldirun

/*
 * Author: Avraham Makovsky
 * Contact: Avraham Makovsky
 *
 * Copy the relevant logic into your MainViewModel refresh function.
 * This file is a patch/snippet, not necessarily a standalone replacement.
 */

private val api = OpenBusApi()
private val mapApi = OpenBusMapApi()

/*
 * The important hotfix:
 *
 * DO NOT only call:
 *     api.fetchPlannedTrips(from.gtfsStopId)
 *
 * because one hardcoded GTFS stop ID can be stale for today's GTFS date.
 *
 * Prefer public stop-code -> current GTFS stop-id candidates -> planned rows.
 */
suspend fun loadPlannedUsingPublicStopCode(
    fromStopCode: String,
    preferredGtfsStopId: String?,
    minutesAhead: Long = 160
): List<PlannedTrip> {
    return api.fetchPlannedTripsForStopCode(
        stopCode = fromStopCode,
        preferredGtfsStopId = preferredGtfsStopId,
        minutesAhead = minutesAhead
    )
}

/*
 * Zero-visible-routes safety rule:
 *
 * If common-line or destination validation returns no matches, do not immediately
 * hide all planned rows. Show raw planned rows with a warning.
 *
 * This follows the Python v21 behavior: validation is advisory, not destructive.
 */
fun keepRowsVisibleEvenWhenValidationFails(
    plannedFuture: List<PlannedTrip>,
    commonLines: Set<String>,
    destinationWasResolved: Boolean
): Pair<List<PlannedTrip>, String> {
    if (commonLines.isNotEmpty()) {
        return plannedFuture.filter { it.line in commonLines } to
            "Showing lines that appear at both selected stations."
    }

    if (plannedFuture.isNotEmpty() && destinationWasResolved) {
        return plannedFuture to
            "No direct/common-line match was confirmed. Showing origin departures as unvalidated instead of hiding everything."
    }

    return plannedFuture to
        "Destination could not be validated. Showing available origin departures."
}

/*
 * After you have origin/destination StopInfo, visible planned trips and SIRI evidence:
 */
suspend fun buildMapStateExample(
    origin: StopInfo?,
    destination: StopInfo?,
    visibleTrips: List<PlannedTrip>,
    siriEvidence: List<SiriEvidence>
): RouteMapUiState {
    return mapApi.buildRouteMapState(
        origin = origin,
        destination = destination,
        plannedTrips = visibleTrips,
        siriEvidence = siriEvidence
    )
}

/*
 * In Compose UI, place this where you want the map:
 *
 * ShouldIRunMapView(
 *     mapState = uiState.routeMap,
 *     modifier = Modifier
 *         .fillMaxWidth()
 *         .height(320.dp)
 * )
 */
