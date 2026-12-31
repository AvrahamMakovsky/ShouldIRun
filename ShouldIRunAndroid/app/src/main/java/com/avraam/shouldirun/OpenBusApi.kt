package com.avraam.shouldirun

/*
 * Author: Avraham Makovsky
 * Contact: Avraham Makovsky
 *
 * Minimal dependency API client for Open Bus / Hasadna public API.
 * Uses Android's built-in org.json and HttpURLConnection to keep the prototype small.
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
import java.time.ZoneOffset
import java.time.format.DateTimeFormatter

class OpenBusApi {
    private val baseUrl = "https://open-bus-stride-api.hasadna.org.il"
    private val routeLineCache = mutableMapOf<String, String?>()

    suspend fun discoverGtfsStopByCode(code: String, fallbackLabel: String = ""): StopInfo? = withContext(Dispatchers.IO) {
        val today = OffsetDateTime.now(ZoneOffset.UTC).toLocalDate().toString()
        val url = buildUrl(
            "/gtfs_stops/list",
            mapOf(
                "code" to code,
                "date_from" to today,
                "date_to" to today,
                "limit" to "30"
            )
        )
        val array = getArray(url)
        val first = firstObject(array) ?: return@withContext null

        StopInfo(
            code = first.optStringAny("code", code) ?: code,
            label = first.optStringAny("name", fallbackLabel) ?: fallbackLabel,
            gtfsStopId = first.optStringAny("id", null),
            lat = first.optDoubleOrNull("lat"),
            lon = first.optDoubleOrNull("lon")
        )
    }

    suspend fun fetchPlannedTrips(gtfsStopId: String, minutesAhead: Long = 100): List<PlannedTrip> = withContext(Dispatchers.IO) {
        val now = OffsetDateTime.now(ZoneOffset.UTC).minusMinutes(2)
        val to = now.plusMinutes(minutesAhead)
        val url = buildUrl(
            "/gtfs_ride_stops/list",
            mapOf(
                "gtfs_stop_ids" to gtfsStopId,
                "arrival_time_from" to now.format(DateTimeFormatter.ISO_OFFSET_DATE_TIME),
                "arrival_time_to" to to.format(DateTimeFormatter.ISO_OFFSET_DATE_TIME),
                "limit" to "100"
            )
        )

        val array = getArray(url)
        val out = mutableListOf<PlannedTrip>()

        for (i in 0 until array.length()) {
            val obj = array.optJSONObject(i) ?: continue
            val line = (obj.optStringAny("gtfs_route__route_short_name", "") ?: "").trim()
            if (line.isBlank()) continue

            val arrivalIso = obj.optStringAny("arrival_time", "") ?: ""
            val routeLongName = obj.optStringAny("gtfs_route__route_long_name", "") ?: ""
            val agency = obj.optStringAny("gtfs_route__agency_name", "") ?: ""
            val direction = obj.optStringAny("gtfs_route__route_direction", "") ?: ""
            val alternative = obj.optStringAny("gtfs_route__route_alternative", "") ?: ""
            val routeMkt = obj.optStringAny("gtfs_route__route_mkt", "") ?: ""

            out += PlannedTrip(
                line = line,
                arrivalIso = arrivalIso,
                arrivalText = formatTime(arrivalIso),
                routeLongName = routeLongName,
                agency = agency,
                gtfsRideId = obj.optStringAny("gtfs_ride_id", obj.optStringAny("gtfs_ride_stop__gtfs_ride_id", null)),
                journeyRef = obj.optStringAny("gtfs_ride__journey_ref", null),
                source = "GTFS planned",
                routeKey = listOf(
                    line,
                    direction,
                    alternative,
                    routeMkt
                ).joinToString("|")
            )
        }

        out.sortedBy { it.arrivalIso }
    }

    suspend fun fetchSiriEvidence(siriStopId: String, maxRoutesToMap: Int = 20): List<SiriEvidence> = withContext(Dispatchers.IO) {
        val url = buildUrl(
            "/siri_ride_stops/list",
            mapOf(
                "siri_stop_ids" to siriStopId,
                "limit" to "80"
            )
        )
        val array = getArray(url)

        val routeIds = linkedSetOf<String>()
        for (i in 0 until array.length()) {
            val obj = array.optJSONObject(i) ?: continue
            obj.optStringAny("siri_ride__siri_route_id", null)?.let { routeIds += it }
            if (routeIds.size >= maxRoutesToMap) break
        }

        val routeLine = mutableMapOf<String, String?>()
        for (routeId in routeIds) {
            routeLine[routeId] = mapSiriRouteToPublicLine(routeId)
        }

        val out = mutableListOf<SiriEvidence>()
        for (i in 0 until array.length()) {
            val obj = array.optJSONObject(i) ?: continue
            val routeId = obj.optStringAny("siri_ride__siri_route_id", null)
            val publicLine = routeId?.let { routeLine[it] }

            out += SiriEvidence(
                line = publicLine,
                vehicleRef = obj.optStringAny("siri_ride__vehicle_ref", null),
                routeId = routeId,
                journeyRef = obj.optStringAny("siri_ride__journey_ref", null),
                scheduledStartIso = obj.optStringAny("siri_ride__scheduled_start_time", null),
                note = if (publicLine != null) "SIRI route mapped to line $publicLine" else "SIRI found, public line unclear"
            )
        }

        out
    }

    private suspend fun mapSiriRouteToPublicLine(routeId: String): String? = withContext(Dispatchers.IO) {
        if (routeLineCache.containsKey(routeId)) return@withContext routeLineCache[routeId]

        val routeObj = runCatching {
            val raw = getJson(buildUrl("/siri_routes/get", mapOf("id" to routeId)))
            when (raw) {
                is JSONObject -> raw
                is JSONArray -> firstObject(raw)
                else -> null
            }
        }.getOrNull()

        val directLine = routeObj?.firstNonBlank(
            "gtfs_route__route_short_name",
            "route_short_name",
            "route_mkt",
            "line_ref"
        )?.takeIf { it.length <= 5 }

        if (directLine != null) {
            routeLineCache[routeId] = directLine
            return@withContext directLine
        }

        val lineRef = routeObj?.optStringAny("line_ref", null)
        val operatorRef = routeObj?.optStringAny("operator_ref", null)

        val mapped = if (!lineRef.isNullOrBlank() && !operatorRef.isNullOrBlank()) {
            runCatching {
                val today = OffsetDateTime.now(ZoneOffset.UTC).toLocalDate().toString()
                val arr = getArray(
                    buildUrl(
                        "/gtfs_routes/list",
                        mapOf(
                            "line_refs" to lineRef,
                            "operator_refs" to operatorRef,
                            "date_from" to today,
                            "date_to" to today,
                            "limit" to "10"
                        )
                    )
                )
                firstObject(arr)?.firstNonBlank("route_short_name", "gtfs_route__route_short_name")
            }.getOrNull()
        } else null

        routeLineCache[routeId] = mapped
        mapped
    }

    private fun getArray(url: String): JSONArray {
        val json = getJson(url)
        return when (json) {
            is JSONArray -> json
            is JSONObject -> {
                when {
                    json.has("data") && json.opt("data") is JSONArray -> json.getJSONArray("data")
                    json.has("results") && json.opt("results") is JSONArray -> json.getJSONArray("results")
                    else -> JSONArray().put(json)
                }
            }
            else -> JSONArray()
        }
    }

    private fun getJson(url: String): Any {
        val conn = (URL(url).openConnection() as HttpURLConnection).apply {
            requestMethod = "GET"
            connectTimeout = 15000
            readTimeout = 25000
            setRequestProperty("Accept", "application/json")
            setRequestProperty("User-Agent", "ShouldIRunAndroid/0.1")
        }

        val stream = if (conn.responseCode in 200..299) conn.inputStream else conn.errorStream
        val text = stream.bufferedReader(StandardCharsets.UTF_8).use { it.readText() }

        if (conn.responseCode !in 200..299) {
            throw IllegalStateException("HTTP ${conn.responseCode}: ${text.take(300)}")
        }

        return if (text.trim().startsWith("[")) JSONArray(text) else JSONObject(text)
    }

    private fun buildUrl(path: String, params: Map<String, String?>): String {
        val query = params.entries
            .filter { !it.value.isNullOrBlank() }
            .joinToString("&") { (k, v) ->
                "${enc(k)}=${enc(v.orEmpty())}"
            }
        return "$baseUrl$path?$query"
    }

    private fun enc(value: String): String =
        URLEncoder.encode(value, StandardCharsets.UTF_8.name())

    private fun firstObject(array: JSONArray): JSONObject? {
        for (i in 0 until array.length()) {
            val obj = array.optJSONObject(i)
            if (obj != null) return obj
        }
        return null
    }

    private fun JSONObject.optStringAny(key: String, fallback: String?): String? {
        if (!has(key) || isNull(key)) return fallback
        val value = opt(key)?.toString()?.trim()
        return if (value.isNullOrBlank() || value == "null") fallback else value
    }

    private fun JSONObject.optDoubleOrNull(key: String): Double? {
        if (!has(key) || isNull(key)) return null
        return runCatching { optDouble(key) }.getOrNull()
    }

    private fun JSONObject.firstNonBlank(vararg keys: String): String? {
        for (key in keys) {
            val value = optStringAny(key, null)
            if (!value.isNullOrBlank()) return value
        }
        return null
    }

    private fun formatTime(iso: String): String {
        return runCatching {
            OffsetDateTime.parse(iso).toLocalTime().toString().take(5)
        }.getOrElse { iso.take(16) }
    }
}
