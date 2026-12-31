package com.avraam.shouldirun

/*
 * Author: Avraham Makovsky
 * Contact: Avraham Makovsky
 */
import android.os.Bundle
import androidx.activity.ComponentActivity
import androidx.activity.compose.setContent
import androidx.compose.animation.AnimatedVisibility
import androidx.compose.foundation.background
import androidx.compose.foundation.border
import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.*
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.items
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.foundation.text.KeyboardOptions
import androidx.compose.material3.*
import androidx.compose.runtime.*
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.input.KeyboardType
import androidx.compose.ui.unit.dp
import androidx.lifecycle.viewmodel.compose.viewModel

class MainActivity : ComponentActivity() {
    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        setContent {
            ShouldIRunTheme {
                ShouldIRunScreen()
            }
        }
    }
}

@Composable
fun ShouldIRunTheme(content: @Composable () -> Unit) {
    MaterialTheme(
        colorScheme = lightColorScheme(
            primary = Color(0xFF006C55),
            secondary = Color(0xFF2B6CB0),
            background = Color(0xFFF8FAFC),
            surface = Color.White,
            error = Color(0xFFB42318)
        ),
        content = content
    )
}

@Composable
fun ShouldIRunScreen(vm: MainViewModel = viewModel()) {
    val state by vm.state
    var showLogs by remember { mutableStateOf(false) }

    Scaffold(
        containerColor = Color(0xFFF8FAFC),
        topBar = {
            AppHeader(
                loading = state.loading,
                onRefresh = { vm.refresh() }
            )
        },
        bottomBar = {
            BottomStats(state)
        }
    ) { padding ->
        Column(
            modifier = Modifier
                .fillMaxSize()
                .padding(padding)
                .padding(horizontal = 12.dp, vertical = 8.dp),
            verticalArrangement = Arrangement.spacedBy(10.dp)
        ) {
            RouteCard(
                state = state,
                onFromChanged = vm::setFromCode,
                onToChanged = vm::setToCode,
                onPreferredChanged = vm::setPreferredLines,
                onRefresh = { vm.refresh() }
            )

            if (state.error != null) {
                ErrorBox(state.error!!)
            }

            if (state.trips.isEmpty() && !state.loading) {
                EmptyBox(state.message)
            } else {
                TripList(
                    trips = state.trips,
                    loading = state.loading,
                    modifier = Modifier.weight(1f)
                )
            }

            TextButton(
                onClick = { showLogs = !showLogs },
                modifier = Modifier.align(Alignment.End)
            ) {
                Text(if (showLogs) "Hide logs" else "Show logs")
            }

            AnimatedVisibility(showLogs) {
                LogBox(state.logs)
            }
        }
    }
}

@Composable
fun AppHeader(loading: Boolean, onRefresh: () -> Unit) {
    Surface(shadowElevation = 2.dp, color = Color.White) {
        Row(
            modifier = Modifier
                .fillMaxWidth()
                .padding(horizontal = 14.dp, vertical = 10.dp),
            verticalAlignment = Alignment.CenterVertically
        ) {
            Column(modifier = Modifier.weight(1f)) {
                Text(
                    "Should I Run?",
                    style = MaterialTheme.typography.titleLarge,
                    fontWeight = FontWeight.Bold
                )
                Text(
                    "Trust the bus, not just the schedule.",
                    style = MaterialTheme.typography.bodySmall,
                    color = Color(0xFF475569)
                )
            }
            Button(
                onClick = onRefresh,
                enabled = !loading,
                shape = RoundedCornerShape(18.dp)
            ) {
                Text(if (loading) "..." else "↻")
            }
        }
    }
}

@Composable
fun RouteCard(
    state: UiState,
    onFromChanged: (String) -> Unit,
    onToChanged: (String) -> Unit,
    onPreferredChanged: (String) -> Unit,
    onRefresh: () -> Unit
) {
    Surface(
        shape = RoundedCornerShape(18.dp),
        shadowElevation = 2.dp,
        color = Color.White,
        modifier = Modifier.fillMaxWidth()
    ) {
        Column(
            modifier = Modifier.padding(12.dp),
            verticalArrangement = Arrangement.spacedBy(8.dp)
        ) {
            Text("Route", fontWeight = FontWeight.Bold, color = Color(0xFF0F172A))

            Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                OutlinedTextField(
                    value = state.fromCodeInput,
                    onValueChange = onFromChanged,
                    label = { Text("From stop code") },
                    keyboardOptions = KeyboardOptions(keyboardType = KeyboardType.Number),
                    singleLine = true,
                    modifier = Modifier.weight(1f)
                )
                OutlinedTextField(
                    value = state.toCodeInput,
                    onValueChange = onToChanged,
                    label = { Text("To stop code") },
                    keyboardOptions = KeyboardOptions(keyboardType = KeyboardType.Number),
                    singleLine = true,
                    modifier = Modifier.weight(1f)
                )
            }

            Text(
                "${state.from.display()} → ${state.to.display()}",
                style = MaterialTheme.typography.bodySmall,
                color = Color(0xFF475569)
            )

            OutlinedTextField(
                value = state.preferredLinesInput,
                onValueChange = onPreferredChanged,
                label = { Text("Preferred lines - optional, e.g. 36 56 72") },
                singleLine = true,
                modifier = Modifier.fillMaxWidth()
            )

            Button(
                onClick = onRefresh,
                enabled = !state.loading,
                modifier = Modifier.fillMaxWidth(),
                shape = RoundedCornerShape(16.dp)
            ) {
                Text(if (state.loading) "Loading..." else "Find buses")
            }
        }
    }
}

@Composable
fun TripList(trips: List<PlannedTrip>, loading: Boolean, modifier: Modifier = Modifier) {
    LazyColumn(
        modifier = modifier.fillMaxWidth(),
        verticalArrangement = Arrangement.spacedBy(8.dp)
    ) {
        if (loading) {
            item {
                LinearProgressIndicator(modifier = Modifier.fillMaxWidth())
            }
        }

        items(trips) { trip ->
            var expanded by remember(trip.arrivalIso, trip.line) { mutableStateOf(false) }
            TripRow(
                trip = trip,
                expanded = expanded,
                onClick = { expanded = !expanded }
            )
        }
    }
}

@Composable
fun TripRow(trip: PlannedTrip, expanded: Boolean, onClick: () -> Unit) {
    val evidence = trip.siriEvidence
    val trustEmoji = when {
        evidence?.vehicleRef != null -> "🙂"
        evidence != null -> "🛸"
        else -> "👻"
    }
    val action = actionForTrip(trip)

    Surface(
        shape = RoundedCornerShape(18.dp),
        shadowElevation = 1.dp,
        color = Color.White,
        modifier = Modifier
            .fillMaxWidth()
            .clickable { onClick() }
    ) {
        Column(modifier = Modifier.padding(12.dp)) {
            Row(verticalAlignment = Alignment.CenterVertically) {
                Text(
                    "🚌 ${trip.line}",
                    style = MaterialTheme.typography.titleLarge,
                    fontWeight = FontWeight.Bold,
                    modifier = Modifier.width(88.dp)
                )
                Column(modifier = Modifier.weight(1f)) {
                    Text(
                        trip.arrivalText,
                        style = MaterialTheme.typography.titleMedium,
                        fontWeight = FontWeight.SemiBold
                    )
                    Text(
                        trip.routeLongName.ifBlank { trip.agency.ifBlank { "Planned trip" } },
                        style = MaterialTheme.typography.bodySmall,
                        color = Color(0xFF475569),
                        maxLines = 2
                    )
                }
                StatusPill("$trustEmoji ${action.label}")
            }

            if (trip.warning != null) {
                Spacer(Modifier.height(6.dp))
                Text(
                    "⚠ ${trip.warning}",
                    color = Color(0xFFB45309),
                    style = MaterialTheme.typography.bodySmall
                )
            }

            AnimatedVisibility(expanded) {
                Column(
                    modifier = Modifier
                        .padding(top = 10.dp)
                        .border(1.dp, Color(0xFFE2E8F0), RoundedCornerShape(14.dp))
                        .padding(10.dp),
                    verticalArrangement = Arrangement.spacedBy(5.dp)
                ) {
                    Text("Details", fontWeight = FontWeight.Bold)
                    Text("Line: ${trip.line}")
                    Text("Arrival: ${trip.arrivalText}")
                    Text("Agency: ${trip.agency.ifBlank { "-" }}")
                    Text("GTFS ride: ${trip.gtfsRideId ?: "-"}")
                    Text("GTFS journey: ${trip.journeyRef ?: "-"}")
                    Divider()
                    if (evidence != null) {
                        Text("SIRI: ${evidence.note}")
                        Text("Vehicle: ${evidence.vehicleRef ?: "-"}")
                        Text("SIRI route: ${evidence.routeId ?: "-"}")
                        Text("SIRI journey: ${evidence.journeyRef ?: "-"}")
                    } else {
                        Text("SIRI: no line-mapped live proof yet")
                    }
                }
            }
        }
    }
}

data class ActionAdvice(val label: String)

fun actionForTrip(trip: PlannedTrip): ActionAdvice {
    // Minimal first version. Later: compare arrival time with walking distance/GPS.
    return when {
        trip.siriEvidence?.vehicleRef != null -> ActionAdvice("🚶 WALK")
        trip.siriEvidence != null -> ActionAdvice("❓ CHECK")
        else -> ActionAdvice("🛑 DON'T RUN")
    }
}

@Composable
fun StatusPill(text: String) {
    Surface(
        color = Color(0xFFEFF6FF),
        shape = RoundedCornerShape(999.dp)
    ) {
        Text(
            text,
            modifier = Modifier.padding(horizontal = 10.dp, vertical = 6.dp),
            color = Color(0xFF1E3A8A),
            fontWeight = FontWeight.SemiBold,
            style = MaterialTheme.typography.bodySmall
        )
    }
}

@Composable
fun ErrorBox(error: String) {
    Surface(color = Color(0xFFFFE4E6), shape = RoundedCornerShape(14.dp)) {
        Text(
            error,
            color = Color(0xFF9F1239),
            modifier = Modifier.padding(12.dp)
        )
    }
}

@Composable
fun EmptyBox(message: String) {
    Surface(color = Color.White, shape = RoundedCornerShape(18.dp), shadowElevation = 1.dp) {
        Text(
            message.ifBlank { "No trips loaded yet. Press Find buses." },
            modifier = Modifier.padding(16.dp),
            color = Color(0xFF475569)
        )
    }
}

@Composable
fun LogBox(logs: List<String>) {
    Surface(color = Color(0xFF0F172A), shape = RoundedCornerShape(14.dp)) {
        Column(Modifier.padding(12.dp)) {
            logs.ifEmpty { listOf("No logs yet") }.forEach {
                Text(it, color = Color(0xFFE2E8F0), style = MaterialTheme.typography.bodySmall)
            }
        }
    }
}

@Composable
fun BottomStats(state: UiState) {
    Surface(color = Color.White, shadowElevation = 3.dp) {
        Text(
            "origin ${state.stats.originRaw} | dest ${state.stats.destinationRaw} | visible ${state.stats.visible} | SIRI ${state.stats.siriRaw} | common ${state.stats.commonLines.sorted().joinToString(",").ifBlank { "-" }}",
            modifier = Modifier
                .fillMaxWidth()
                .padding(horizontal = 12.dp, vertical = 8.dp),
            color = Color(0xFF475569),
            style = MaterialTheme.typography.bodySmall
        )
    }
}
