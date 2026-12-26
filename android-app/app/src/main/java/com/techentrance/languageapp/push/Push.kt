package com.techentrance.languageapp.push

import android.content.Context
import android.util.Log
import com.google.firebase.messaging.FirebaseMessaging
import com.techentrance.languageapp.BuildConfig
import com.techentrance.languageapp.data.RetrofitClient
import com.techentrance.languageapp.data.SessionManager
import com.techentrance.languageapp.data.UpdateProfileRequest
import kotlinx.coroutines.tasks.await

/**
 * Incoming calls by push message (Firebase Cloud Messaging).
 *
 * Google Play expects calling apps to be woken by push messages, not to keep a connection open
 * all day (Android 15 also stops such "dataSync" services after 6 hours a day). When the server
 * can ring this phone by push, HomeActivity doesn't start CallNotificationService at all.
 *
 * Needs a real Firebase project (app/google-services.json) and, on the server,
 * FIREBASE_SERVICE_ACCOUNT. Without either, calls arrive over CallNotificationService as before.
 */
object Push {
    private const val TAG = "Push"

    /** Push needs the real Firebase project; the local demo project has none. */
    val available: Boolean get() = BuildConfig.HAS_FIREBASE_CONFIG

    /**
     * Registers this phone's push token with the server.
     * @return true if the server will ring this phone by push message.
     */
    suspend fun register(context: Context): Boolean {
        if (!available) return false
        val session = SessionManager(context)
        if (!session.isLoggedIn) return false
        return try {
            val messaging = FirebaseMessaging.getInstance()
            messaging.isAutoInitEnabled = true
            val token = messaging.token.await()
            val resp = RetrofitClient.api.updateProfile(session.bearerToken, UpdateProfileRequest(fcm_token = token))
            resp.isSuccessful && resp.body()?.push_ready == true
        } catch (e: Exception) {
            Log.w(TAG, "Push registration failed: ${e.message}")
            false
        }
    }

    /** A new token (Firebase rotates them): tell the server. Runs on a background thread. */
    fun uploadBlocking(context: Context, token: String) {
        val session = SessionManager(context)
        if (!session.isLoggedIn) return
        runCatching {
            RetrofitClient.api.updateProfileBlocking(session.bearerToken, UpdateProfileRequest(fcm_token = token)).execute()
        }.onFailure { Log.w(TAG, "Couldn't send the new push token: ${it.message}") }
    }
}
