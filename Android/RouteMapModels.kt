package com.avraam.shouldirun

/*
 * Author: Avraham Makovsky
 * Contact: Avraham Makovsky
 *
 * Lightweight map/UI models for Should I Run?.
 * These are intentionally separate from the API DTOs so the map can stay stable
 * even when Open Bus JSON changes.
 */

data class MapPoint(
    val lat: Double,
    val lon: Double,
    val label: String = "",
    val code: String = ""
)

data class MapRoutePath(
    val line: String,
    val gtfsRideId: String,
    val journeyRef: String?,
    val routeLongName: String?,
    val status: String?,
    val points: List<MapPoint>,
    val originIndex: Int? = null
)

data class VehiclePoint(
    val lat: Double,
    val lon: Double,
    val vehicleRef: String,
    val recordedAtIso: String?,
    val line: String? = null,
    val note: String = ""
)

data class RouteMapUiState(
    val origin: MapPoint? = null,
    val destination: MapPoint? = null,
    val routePaths: List<MapRoutePath> = emptyList(),
    val vehicles: List<VehiclePoint> = emptyList(),
    val selectedLine: String? = null,
    val debugNote: String = ""
)
