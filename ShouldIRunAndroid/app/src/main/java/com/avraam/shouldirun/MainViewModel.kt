package com.avraam.shouldirun

/*
 * Author: Avraham Makovsky
 * Contact: Avraham Makovsky
 */
import androidx.lifecycle.ViewModel
import androidx.lifecycle.viewModelScope
import kotlinx.coroutines.launch

class MainViewModel : ViewModel() {
    private val api = OpenBusApi()

    var state = androidx.compose.runtime.mutableStateOf(UiState())
        private set

    fun setFromCode(value: String) {
        state.value = state.value.copy(fromCodeInput = value)
    }

    fun setToCode(value: String) {
        state.value = state.value.copy(toCodeInput = value)
    }

    fun setPreferredLines(value: String) {
        state.value = state.value.copy(preferredLinesInput = value)
    }

    fun refresh() {
        if (state.value.loading) return

        viewModelScope.launch {
            val current = state.value
            state.value = current.copy(
                loading = true,
                error = null,
                message = "Loading Open Bus data...",
                logs = listOf("Refresh started")
            )

            runCatching {
                val fromCode = current.fromCodeInput.trim()
                val toCode = current.toCodeInput.trim()

                val fromDiscovered = api.discoverGtfsStopByCode(fromCode, current.from.label)
                val toDiscovered = api.discoverGtfsStopByCode(toCode, current.to.label)

                val from = (fromDiscovered ?: current.from).copy(
                    code = fromCode,
                    label = fromDiscovered?.label ?: current.from.label,
                    siriStopId = if (fromCode == AppDefaults.DEFAULT_FROM_CODE) AppDefaults.DEFAULT_FROM_SIRI_ID else current.from.siriStopId
                )

                val to = (toDiscovered ?: current.to).copy(
                    code = toCode,
                    label = toDiscovered?.label ?: current.to.label
                )

                val fromGtfs = from.gtfsStopId ?: error("Could not resolve From GTFS stop ID for code $fromCode")
                val toGtfs = to.gtfsStopId

                val originPlanned = api.fetchPlannedTrips(fromGtfs)
                val destinationPlanned = if (!toGtfs.isNullOrBlank()) api.fetchPlannedTrips(toGtfs) else emptyList()

                val destinationLines = destinationPlanned.map { it.line }.toSet()
                val commonLines = if (destinationLines.isNotEmpty()) {
                    originPlanned.map { it.line }.toSet().intersect(destinationLines)
                } else {
                    emptySet()
                }

                val preferred = current.preferredLinesInput
                    .split(",", " ", ";")
                    .map { it.trim() }
                    .filter { it.isNotBlank() }
                    .toSet()

                val effectiveLines = when {
                    commonLines.isNotEmpty() && preferred.isNotEmpty() -> preferred.intersect(commonLines)
                    commonLines.isNotEmpty() -> commonLines
                    preferred.isNotEmpty() -> preferred
                    else -> emptySet()
                }

                val siriEvidence = from.siriStopId?.let { api.fetchSiriEvidence(it) }.orEmpty()
                val siriByLine = siriEvidence.filter { !it.line.isNullOrBlank() }.groupBy { it.line!! }

                val visibleTrips = originPlanned
                    .filter { effectiveLines.isEmpty() || it.line in effectiveLines }
                    .map { trip ->
                        val evidence = siriByLine[trip.line]?.firstOrNull()
                        val warning = when {
                            commonLines.isNotEmpty() && trip.line !in commonLines -> "Line not detected at destination station"
                            commonLines.isEmpty() && destinationPlanned.isNotEmpty() -> "No direct common-line validation"
                            evidence == null -> "No line-mapped SIRI evidence yet"
                            else -> null
                        }
                        trip.copy(
                            siriEvidence = evidence,
                            warning = warning
                        )
                    }
                    .sortedBy { it.arrivalIso }

                val stats = RouteLoadStats(
                    originRaw = originPlanned.size,
                    destinationRaw = destinationPlanned.size,
                    visible = visibleTrips.size,
                    siriRaw = siriEvidence.size,
                    commonLines = commonLines
                )

                state.value = state.value.copy(
                    from = from,
                    to = to,
                    fromCodeInput = from.code,
                    toCodeInput = to.code,
                    loading = false,
                    error = null,
                    message = "Loaded ${visibleTrips.size} trips",
                    trips = visibleTrips,
                    stats = stats,
                    logs = listOf(
                        "From: ${from.display()} / GTFS ${from.gtfsStopId} / SIRI ${from.siriStopId ?: "-"}",
                        "To: ${to.display()} / GTFS ${to.gtfsStopId ?: "-"}",
                        "Origin planned: ${originPlanned.size}",
                        "Destination planned: ${destinationPlanned.size}",
                        "Common lines: ${commonLines.sorted().joinToString(", ").ifBlank { "-" }}",
                        "Preferred lines: ${preferred.joinToString(", ").ifBlank { "-" }}",
                        "Visible trips: ${visibleTrips.size}",
                        "SIRI rows: ${siriEvidence.size}"
                    )
                )
            }.onFailure { ex ->
                state.value = state.value.copy(
                    loading = false,
                    error = ex.message ?: ex.toString(),
                    message = "Failed",
                    logs = state.value.logs + "ERROR: ${ex.message ?: ex.toString()}"
                )
            }
        }
    }
}
