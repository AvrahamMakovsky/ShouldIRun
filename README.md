# Should I Run? Android

Experimental native Android prototype for testing the "Should I Run?" bus reliability idea.

This is intentionally smaller than the Python route-lab prototype. The first native build focuses on:

- default From / To stop codes
- automatic GTFS stop ID discovery
- planned GTFS arrivals
- common-line detection between origin and destination
- basic SIRI evidence from the origin stop
- manual refresh
- a mobile-friendly native Jetpack Compose UI

## Build through GitHub Actions

1. Create a new private GitHub repository.
2. Upload this project content to the repo root.
3. Go to the repository's **Actions** tab.
4. Run **Build Debug APK** manually, or push to `main`.
5. Download the `should-i-run-debug-apk` artifact.
6. Install `app-debug.apk` on your Android phone.

You may need to allow installing apps from unknown sources on the phone.

## Privacy

The default stop codes are currently stored in code for quick personal testing.

Edit this file before publishing publicly:

```text
app/src/main/java/com/avraam/shouldirun/AppDefaults.kt
```

## Current limitations

- No map yet.
- No GPS yet.
- SIRI-to-public-line mapping is best-effort and depends on what Open Bus returns.
- This is not an official transit app and should not be used as the only source for time-critical travel decisions.

## Credits

Data/API: Open Bus / Hasadna / Public Knowledge Workshop public API.

Motto:

> The useful app is not the one that repeats official data. The useful app is the one that tells you when official data is probably lying.
