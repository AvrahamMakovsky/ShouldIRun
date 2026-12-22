package com.avraam.shouldirun

/* Synthetic CI-only defaults; configure real route locally before use. */
object AppDefaults {
    const val DEFAULT_FROM_CODE = ""
    const val DEFAULT_FROM_LABEL = "Demo origin (not configured)"

    const val DEFAULT_TO_CODE = ""
    const val DEFAULT_TO_LABEL = "Demo destination (not configured)"

    // Known from previous route-lab testing. The app will rediscover if these fail.
    const val DEFAULT_FROM_GTFS_ID = ""
    const val DEFAULT_FROM_SIRI_ID = ""

    const val DEFAULT_CITY = ""
}
