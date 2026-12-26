package com.techentrance.languageapp.data

import android.os.Build
import com.techentrance.languageapp.BuildConfig

/**
 * Sent with every request as X-LangCall-App, e.g. "1.4 (5); Android 14; Google Pixel 7",
 * so LangCall's admin panel can see which app version and phone a user has (helps support).
 */
object AppInfo {
    const val HEADER = "X-LangCall-App"

    val value: String by lazy {
        val raw = "${BuildConfig.VERSION_NAME} (${BuildConfig.VERSION_CODE}); " +
            "Android ${Build.VERSION.RELEASE}; ${Build.MANUFACTURER} ${Build.MODEL}"
        // Header values must be plain ASCII: drop anything else (some models have non-ASCII names)
        raw.filter { it in ' '..'~' }.take(120)
    }
}
