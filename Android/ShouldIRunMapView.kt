package com.avraam.shouldirun

/*
 * Author: Avraham Makovsky
 * Contact: Avraham Makovsky
 *
 * Jetpack Compose wrapper around MapLibre Native MapView.
 *
 * This uses AndroidView instead of a Compose-only map wrapper because the official
 * MapLibre Native SDK is more mature and predictable for Android MVP work.
 */
import android.graphics.Color
import android.os.Bundle
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.runtime.Composable
import androidx.compose.runtime.DisposableEffect
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.ui.Modifier
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.unit.dp
import androidx.compose.ui.viewinterop.AndroidView
import androidx.lifecycle.Lifecycle
import androidx.lifecycle.LifecycleEventObserver
import androidx.lifecycle.compose.LocalLifecycleOwner
import org.maplibre.android.MapLibre
import org.maplibre.android.annotations.MarkerOptions
import org.maplibre.android.annotations.PolylineOptions
import org.maplibre.android.camera.CameraPosition
import org.maplibre.android.geometry.LatLng
import org.maplibre.android.maps.MapLibreMap
import org.maplibre.android.maps.MapView

private const val DEFAULT_MAP_STYLE_URL = "https://demotiles.maplibre.org/style.json"

@Composable
fun ShouldIRunMapView(
    mapState: RouteMapUiState,
    modifier: Modifier = Modifier
        .fillMaxWidth()
        .height(300.dp),
    styleUrl: String = DEFAULT_MAP_STYLE_URL
) {
    val context = LocalContext.current
    val lifecycle = LocalLifecycleOwner.current.lifecycle
    val mapRef = remember { mutableStateOf<MapLibreMap?>(null) }

    val mapView = remember {
        MapLibre.getInstance(context)
        MapView(context).apply {
            onCreate(Bundle())
            getMapAsync { map ->
                mapRef.value = map
                map.setStyle(styleUrl) {
                    redrawShouldIRunMap(map, mapState)
                }
            }
        }
    }

    DisposableEffect(lifecycle, mapView) {
        val observer = LifecycleEventObserver { _, event ->
            when (event) {
                Lifecycle.Event.ON_START -> mapView.onStart()
                Lifecycle.Event.ON_RESUME -> mapView.onResume()
                Lifecycle.Event.ON_PAUSE -> mapView.onPause()
                Lifecycle.Event.ON_STOP -> mapView.onStop()
                Lifecycle.Event.ON_DESTROY -> mapView.onDestroy()
                else -> Unit
            }
        }

        lifecycle.addObserver(observer)

        onDispose {
            lifecycle.removeObserver(observer)
        }
    }

    LaunchedEffect(mapState) {
        mapRef.value?.let { redrawShouldIRunMap(it, mapState) }
    }

    AndroidView(
        factory = { mapView },
        modifier = modifier,
        update = { view ->
            view.getMapAsync { map ->
                mapRef.value = map
                redrawShouldIRunMap(map, mapState)
            }
        }
    )
}

@Suppress("DEPRECATION")
private fun redrawShouldIRunMap(map: MapLibreMap, state: RouteMapUiState) {
    map.clear()

    val allPoints = buildList {
        state.origin?.let { add(it) }
        state.destination?.let { add(it) }
        state.routePaths.forEach { path -> addAll(path.points) }
        state.vehicles.forEach { vehicle -> add(MapPoint(vehicle.lat, vehicle.lon, vehicle.vehicleRef)) }
    }

    state.origin?.let {
        map.addMarker(
            MarkerOptions()
                .position(LatLng(it.lat, it.lon))
                .title("From ${it.code}".trim())
                .snippet(it.label)
        )
    }

    state.destination?.let {
        map.addMarker(
            MarkerOptions()
                .position(LatLng(it.lat, it.lon))
                .title("To ${it.code}".trim())
                .snippet(it.label)
        )
    }

    for (path in state.routePaths) {
        val latLngs = path.points.map { LatLng(it.lat, it.lon) }
        if (latLngs.size < 2) continue

        map.addPolyline(
            PolylineOptions()
                .addAll(latLngs)
                .color(routeColor(path.line))
                .width(5f)
        )
    }

    for (vehicle in state.vehicles) {
        map.addMarker(
            MarkerOptions()
                .position(LatLng(vehicle.lat, vehicle.lon))
                .title("Vehicle ${vehicle.vehicleRef}")
                .snippet(vehicle.recordedAtIso ?: vehicle.note)
        )
    }

    val center = centerPoint(allPoints)
    if (center != null) {
        map.cameraPosition = CameraPosition.Builder()
            .target(LatLng(center.lat, center.lon))
            .zoom(if (state.routePaths.isNotEmpty()) 12.7 else 14.0)
            .build()
    }
}

private fun centerPoint(points: List<MapPoint>): MapPoint? {
    val usable = points.filter { it.lat != 0.0 && it.lon != 0.0 }
    if (usable.isEmpty()) return null

    return MapPoint(
        lat = usable.map { it.lat }.average(),
        lon = usable.map { it.lon }.average()
    )
}

private fun routeColor(line: String): Int {
    val palette = intArrayOf(
        Color.rgb(11, 103, 209),
        Color.rgb(21, 128, 61),
        Color.rgb(183, 121, 0),
        Color.rgb(185, 28, 28),
        Color.rgb(109, 40, 217),
        Color.rgb(8, 145, 178),
        Color.rgb(190, 24, 93)
    )
    val idx = kotlin.math.abs(line.hashCode()) % palette.size
    return palette[idx]
}
