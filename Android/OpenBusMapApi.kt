package com.avraam.shouldirun

/*
 * Author: Avraham Makovsky
 * Contact: Avraham Makovsky
 *
 * Add-on API layer for map-related features:
 * - build approximate route paths from GTFS ride stop sequences
 * - fetch live vehicle locations for SIRI vehicle refs
 *
 * This is separate from OpenBusApi.kt so you can add map functionality without
 * immediately rewriting your existing ViewModel.
 */
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.withContext
import org.json.JSONArray
import org.json.JSONObject
import java.net.HttpURLConnection
import java.net.URL
import java.net.URLEncoder
import java.nio.charset.StandardCharsets
import java.time.OffsetDateTime
import java.time.ZoneId

class OpenBusMapApi {
    private val baseUrl = "https://open-bus-stride-api.hasadna.org.il"
    private val jerusalemZone = ZoneId.of("Asia/Jerusalem")
    private val rideStopsCache = mutableMapOf<String, List<JSONObject>>()

    suspend fun buildRouteMapState(
        origin: StopInfo?,
        destination: StopInfo?,
        plannedTrips: List<PlannedTrip>,
        siriEvidence: List<SiriEvidence>,
        maxPaths: Int = 6,
        maxVehicles: Int = 12
    ): RouteMapUiState = withContext(Dispatchers.IO) {
        val paths = fetchFirstPathsForTrips(plannedTrips, maxPaths)
        val vehicles = fetchVehicleLocations(siriEvidence, maxVehicles)

        RouteMapUiState(
            origin = origin?.toMapPoint(),
            destination = destination?.toMapPoint(),
            routePaths = paths,
            vehicles = vehicles,
            debugNote = "paths=${paths.size}, vehicles=${vehicles.size}"
        )
    }

    suspend fun fetchFirstPathsForTrips(
        plannedTrips: List<PlannedTrip>,
        maxPaths: Int = 6
    ): List<MapRoutePath> = withContext(Dispatchers.IO) {
        val out = mutableListOf<MapRoutePath>()
        val seenLines = linkedSetOf<String>()

        for (trip in plannedTrips) {
            val line = trip.line.trim()
            if (line.isBlank() || line in seenLines) continue

            val rideId = trip.gtfsRideId?.trim().orEmpty()
            if (rideId.isBlank()) continue

            val path = fetchPathForPlannedTrip(trip)
            if (path != null && path.points.size >= 2) {
                out += path
                seenLines += line
            }

            if (out.size >= maxPaths) break
        }

        out
    }

    suspend fun fetchPathForPlannedTrip(trip: PlannedTrip): MapRoutePath? = withContext(Dispatchers.IO) {
        val rideId = trip.gtfsRideId?.trim().orEmpty()
        if (rideId.isBlank()) return@withContext null

        val rows = fetchRideStopsForRide(rideId)
        val points = rows.mapNotNull { rowToMapPoint(it) }
        if (points.size < 2) return@withContext null

        val originIndex = points.indexOfFirst { it.code.isNotBlank() && trip.routeLongName.contains(it.code).not() }
            .takeIf { it >= 0 }

        MapRoutePath(
            line = trip.line,
            gtfsRideId = rideId,
            journeyRef = trip.journeyRef,
            routeLongName = trip.routeLongName,
            status = null,
            points = points,
            originIndex = originIndex
        )
    }

    suspend fun fetchVehicleLocations(
        siriEvidence: List<SiriEvidence>,
        maxVehicles: Int = 12
    ): List<VehiclePoint> = withContext(Dispatchers.IO) {
        val refs = siriEvidence
            .mapNotNull { it.vehicleRef?.trim()?.takeIf { ref -> ref.isNotBlank() } }
            .distinct()
            .take(maxVehicles)

        val out = mutableListOf<VehiclePoint>()

        for (ref in refs) {
            val found = fetchVehicleLocationForRef(ref)
            if (found != null) out += found
        }

        out
    }

    private fun fetchRideStopsForRide(rideId: String): List<JSONObject> {
        rideStopsCache[rideId]?.let { return it }

        val arr = apiArray(
            "/gtfs_ride_stops/list",
            mapOf(
                "gtfs_ride_ids" to rideId,
                "limit" to "300"
            )
        )

        val rows = mutableListOf<JSONObject>()
        for (i in 0 until arr.length()) {
            arr.optJSONObject(i)?.let { rows += it }
        }

        rows.sortBy {
            it.optIntAny("stop_sequence")
                ?: it.optIntAny("gtfs_ride_stop__stop_sequence")
                ?: 0
        }

        rideStopsCache[rideId] = rows
        return rows
    }

    private fun fetchVehicleLocationForRef(ref: String): VehiclePoint? {
        val now = OffsetDateTime.now(jerusalemZone)
        val attempts = listOf(
            mapOf(
                "siri_ride__vehicle_ref" to ref,
                "recorded_at_time_from" to now.minusMinutes(75).toString(),
                "recorded_at_time_to" to now.plusMinutes(5).toString(),
                "limit" to "5",
                "order_by" to "recorded_at_time desc"
            ),
            mapOf(
                "siri_ride__vehicle_ref" to ref,
                "limit" to "5",
                "order_by" to "id desc"
            )
        )

        for (params in attempts) {
            val arr = apiArray("/siri_vehicle_locations/list", params)
            val rows = mutableListOf<JSONObject>()

            for (i in 0 until arr.length()) {
                val row = arr.optJSONObject(i) ?: continue
                val rowRef = findFirstString(row, "vehicle_ref", "siri_ride__vehicle_ref", "siri_vehicle_location__vehicle_ref")
                if (rowRef == ref) rows += row
            }

            val newest = rows.maxByOrNull {
                findFirstString(
                    it,
                    "recorded_at_time",
                    "siri_vehicle_location__recorded_at_time",
                    "nearest_siri_vehicle_location__recorded_at_time"
                ).orEmpty()
            }

            val point = newest?.let { rowToVehiclePoint(ref, it) }
            if (point != null) return point
        }

        return null
    }

    private fun rowToMapPoint(row: JSONObject): MapPoint? {
        val lat = findFirstDouble(row, "gtfs_stop__lat", "lat", "stop_lat") ?: return null
        val lon = findFirstDouble(row, "gtfs_stop__lon", "lon", "stop_lon") ?: return null

        return MapPoint(
            lat = lat,
            lon = lon,
            label = findFirstString(row, "gtfs_stop__name", "name", "stop_name").orEmpty(),
            code = findFirstString(row, "gtfs_stop__code", "code", "stop_code").orEmpty()
        )
    }

    private fun rowToVehiclePoint(ref: String, row: JSONObject): VehiclePoint? {
        val lat = findFirstDouble(
            row,
            "lat",
            "lon_lat__lat",
            "location__lat",
            "nearest_siri_vehicle_location__lat",
            "siri_vehicle_location__lat"
        ) ?: return null

        val lon = findFirstDouble(
            row,
            "lon",
            "lon_lat__lon",
            "location__lon",
            "nearest_siri_vehicle_location__lon",
            "siri_vehicle_location__lon"
        ) ?: return null

        return VehiclePoint(
            lat = lat,
            lon = lon,
            vehicleRef = ref,
            recordedAtIso = findFirstString(
                row,
                "recorded_at_time",
                "siri_vehicle_location__recorded_at_time",
                "nearest_siri_vehicle_location__recorded_at_time"
            ),
            note = "SIRI vehicle location"
        )
    }

    private fun StopInfo.toMapPoint(): MapPoint? {
        val la = lat ?: return null
        val lo = lon ?: return null
        return MapPoint(
            lat = la,
            lon = lo,
            label = label,
            code = code
        )
    }

    private fun apiArray(path: String, params: Map<String, String?>): JSONArray {
        return try {
            val url = buildUrl(path, params)
            val conn = (URL(url).openConnection() as HttpURLConnection).apply {
                requestMethod = "GET"
                connectTimeout = 8_000
                readTimeout = 18_000
                useCaches = false
                setRequestProperty("Accept", "application/json")
                setRequestProperty("Accept-Language", "he,en;q=0.9")
                setRequestProperty("User-Agent", "ShouldIRunAndroid/0.3")
            }

            conn.use {
                val stream = if (responseCode in 200..299) inputStream else errorStream
                val text = stream?.bufferedReader(StandardCharsets.UTF_8)?.use { it.readText() }.orEmpty().trim()
                if (responseCode !in 200..299 || text.isBlank()) {
                    JSONArray()
                } else {
                    when {
                        text.startsWith("[") -> JSONArray(text)
                        text.startsWith("{") -> jsonObjectToArray(JSONObject(text))
                        else -> JSONArray()
                    }
                }
            }
        } catch (_: Exception) {
            JSONArray()
        }
    }

    private fun jsonObjectToArray(obj: JSONObject): JSONArray {
        return when {
            obj.has("data") && obj.opt("data") is JSONArray -> obj.getJSONArray("data")
            obj.has("results") && obj.opt("results") is JSONArray -> obj.getJSONArray("results")
            obj.has("items") && obj.opt("items") is JSONArray -> obj.getJSONArray("items")
            obj.has("rows") && obj.opt("rows") is JSONArray -> obj.getJSONArray("rows")
            else -> JSONArray().put(obj)
        }
    }

    private fun buildUrl(path: String, params: Map<String, String?>): String {
        val query = params.entries
            .filter { !it.value.isNullOrBlank() }
            .joinToString("&") { (k, v) -> "${enc(k)}=${enc(v.orEmpty())}" }
        return if (query.isBlank()) "$baseUrl$path" else "$baseUrl$path?$query"
    }

    private fun enc(value: String): String =
        URLEncoder.encode(value, StandardCharsets.UTF_8.name())

    private fun JSONObject.optIntAny(key: String): Int? {
        if (!has(key) || isNull(key)) return null
        return runCatching {
            val value = opt(key)
            when (value) {
                is Number -> value.toInt()
                is String -> value.toIntOrNull()
                else -> null
            }
        }.getOrNull()
    }

    private fun findFirstString(value: Any?, vararg keys: String): String? {
        val found = findFirstValue(value, keys.toSet()) ?: return null
        val s = found.toString().trim()
        return if (s.isBlank() || s == "null") null else s
    }

    private fun findFirstDouble(value: Any?, vararg keys: String): Double? {
        val found = findFirstValue(value, keys.toSet()) ?: return null
        return when (found) {
            is Number -> found.toDouble()
            is String -> found.toDoubleOrNull()
            else -> null
        }
    }

    private fun findFirstValue(value: Any?, keys: Set<String>): Any? {
        return when (value) {
            is JSONObject -> {
                for (key in keys) {
                    if (value.has(key) && !value.isNull(key)) return value.opt(key)
                }
                val names = value.keys()
                while (names.hasNext()) {
                    val nested = findFirstValue(value.opt(names.next()), keys)
                    if (nested != null) return nested
                }
                null
            }
            is JSONArray -> {
                for (i in 0 until value.length()) {
                    val nested = findFirstValue(value.opt(i), keys)
                    if (nested != null) return nested
                }
                null
            }
            else -> null
        }
    }

    private inline fun <T : HttpURLConnection, R> T.use(block: T.() -> R): R {
        try {
            return block()
        } finally {
            disconnect()
        }
    }
}
