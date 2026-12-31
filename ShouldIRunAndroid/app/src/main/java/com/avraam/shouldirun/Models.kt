package com.avraam.shouldirun

data class StopInfo(
    val code: String,
    val label: String,
    val gtfsStopId: String? = null,
    val siriStopId: String? = null,
    val lat: Double? = null,
    val lon: Double? = null
) {
    fun display(): String = if (label.isBlank()) code else "$label - $code"
}

data class PlannedTrip(
    val line: String,
    val arrivalIso: String,
    val arrivalText: String,
    val routeLongName: String,
    val agency: String,
    val gtfsRideId: String?,
    val journeyRef: String?,
    val source: String,
    val routeKey: String,
    val siriEvidence: SiriEvidence? = null,
    val warning: String? = null
)

data class SiriEvidence(
    val line: String?,
    val vehicleRef: String?,
    val routeId: String?,
    val journeyRef: String?,
    val scheduledStartIso: String?,
    val note: String
)

data class RouteLoadStats(
    val originRaw: Int = 0,
    val destinationRaw: Int = 0,
    val visible: Int = 0,
    val siriRaw: Int = 0,
    val commonLines: Set<String> = emptySet()
)

data class UiState(
    val from: StopInfo = StopInfo(
        code = AppDefaults.DEFAULT_FROM_CODE,
        label = AppDefaults.DEFAULT_FROM_LABEL,
        gtfsStopId = AppDefaults.DEFAULT_FROM_GTFS_ID,
        siriStopId = AppDefaults.DEFAULT_FROM_SIRI_ID
    ),
    val to: StopInfo = StopInfo(
        code = AppDefaults.DEFAULT_TO_CODE,
        label = AppDefaults.DEFAULT_TO_LABEL
    ),
    val fromCodeInput: String = AppDefaults.DEFAULT_FROM_CODE,
    val toCodeInput: String = AppDefaults.DEFAULT_TO_CODE,
    val preferredLinesInput: String = "",
    val loading: Boolean = false,
    val message: String = "Ready",
    val error: String? = null,
    val trips: List<PlannedTrip> = emptyList(),
    val stats: RouteLoadStats = RouteLoadStats(),
    val logs: List<String> = emptyList()
)
