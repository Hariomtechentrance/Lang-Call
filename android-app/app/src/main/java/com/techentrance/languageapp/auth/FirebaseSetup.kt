package com.techentrance.languageapp.auth

import android.content.Context
import android.util.Log
import com.google.firebase.FirebaseApp
import com.google.firebase.FirebaseOptions
import com.google.firebase.auth.FirebaseAuth
import com.techentrance.languageapp.BuildConfig

/**
 * Starts Firebase.
 *  • With app/google-services.json present → the real Firebase project (production).
 *  • Without it, in debug builds → a local demo project talking to the Firebase Auth
 *    emulator on your computer, so every sign-in flow can be tested with no account.
 */
object FirebaseSetup {
    private const val TAG = "FirebaseSetup"

    /** True when talking to the local Auth emulator instead of real Firebase. */
    var usingEmulator = false
        private set

    fun init(context: Context) {
        if (BuildConfig.HAS_FIREBASE_CONFIG) {
            FirebaseApp.initializeApp(context)   // values come from google-services.json
            return
        }
        if (FirebaseApp.getApps(context).isEmpty()) {
            FirebaseApp.initializeApp(
                context,
                FirebaseOptions.Builder()
                    .setProjectId("demo-langcall")
                    .setApplicationId("1:000000000000:android:0000000000000000")
                    .setApiKey("AIzaDemoKeyForLocalEmulatorOnly000000000")
                    .build(),
            )
        }
        if (BuildConfig.DEBUG && BuildConfig.AUTH_EMULATOR_HOST.isNotEmpty()) {
            val auth = FirebaseAuth.getInstance()
            auth.useEmulator(BuildConfig.AUTH_EMULATOR_HOST, 9099)
            // The emulator never sends real SMS; skip Play Integrity / reCAPTCHA checks
            auth.firebaseAuthSettings.setAppVerificationDisabledForTesting(true)
            usingEmulator = true
            Log.w(TAG, "No google-services.json — using Firebase Auth emulator at ${BuildConfig.AUTH_EMULATOR_HOST}:9099")
        }
    }
}
