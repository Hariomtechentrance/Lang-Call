package com.techentrance.languageapp.auth

import android.content.Context
import android.content.Intent
import android.os.Handler
import android.os.Looper
import android.util.Log
import com.google.android.gms.tasks.Tasks
import com.google.firebase.auth.FirebaseAuth
import com.google.firebase.auth.FirebaseAuthInvalidUserException
import com.techentrance.languageapp.CallNotificationService
import com.techentrance.languageapp.LoginActivity
import com.techentrance.languageapp.data.FirebaseLoginRequest
import com.techentrance.languageapp.data.RetrofitClient
import com.techentrance.languageapp.data.SessionManager
import java.io.IOException
import java.util.concurrent.ExecutionException
import java.util.concurrent.TimeUnit
import java.util.concurrent.TimeoutException

/**
 * Keeps the user signed in. A LangCall session (server token) lasts 7 days; the Firebase sign-in
 * on the phone lasts until the user signs out. When the server says the session is over, this
 * swaps the Firebase sign-in for a new LangCall session, without bothering the user.
 * (Before this, sessions silently died after 7 days and incoming calls stopped arriving.)
 */
object SessionRefresher {
    private const val TAG = "SessionRefresher"
    private val lock = Any()

    const val SESSION_ENDED = "Your session has ended. Please sign in again."
    const val SUSPENDED = "This account has been suspended. Contact LangCall support."

    /** True when the last renewal was refused because LangCall suspended this account. */
    @Volatile private var lastRefusalSuspended = false

    /** What to tell the user after refreshBlocking returned null. */
    fun refusalMessage(): String = if (lastRefusalSuspended) SUSPENDED else SESSION_ENDED

    /**
     * Blocking — call from a background thread only.
     * @param staleToken the token the server just refused (so a refresh another thread already did is reused)
     * @return the new token, or null when the user must sign in again (signed out, account deleted or
     *   suspended: refusalMessage() then says which)
     * @throws IOException when Firebase or the server can't be reached: keep the session and try later
     */
    @Throws(IOException::class)
    fun refreshBlocking(context: Context, staleToken: String?): String? = synchronized(lock) {
        lastRefusalSuspended = false
        val session = SessionManager(context)
        val current = session.token
        if (current != null && staleToken != null && current != staleToken) return current

        val user = FirebaseAuth.getInstance().currentUser ?: return null
        val idToken = try {
            Tasks.await(user.getIdToken(true), 20, TimeUnit.SECONDS).token
        } catch (e: ExecutionException) {
            if (e.cause is FirebaseAuthInvalidUserException) return null   // deleted or disabled in Firebase
            throw IOException("Firebase unreachable", e.cause)
        } catch (e: TimeoutException) {
            throw IOException("Firebase timed out", e)
        } catch (e: InterruptedException) {
            throw IOException("Interrupted", e)
        } ?: return null

        val resp = RetrofitClient.authApi.firebaseLoginBlocking(FirebaseLoginRequest(idToken)).execute()
        if (resp.code() == 401 || resp.code() == 403) {
            lastRefusalSuspended = resp.code() == 403 &&
                (resp.errorBody()?.string()?.contains("suspended", ignoreCase = true) == true)
            return null
        }
        val body = resp.body() ?: throw IOException("Session refresh failed: HTTP ${resp.code()}")
        session.save(body)
        Log.i(TAG, "LangCall session renewed")
        return body.access_token
    }

    /** The session can't be renewed: sign out on this phone and show the login screen. */
    fun signOut(context: Context, message: String) {
        val app = context.applicationContext
        Handler(Looper.getMainLooper()).post {
            val session = SessionManager(app)
            if (session.token == null) return@post   // already signed out (several requests failed at once)
            session.clear()
            FirebaseAuth.getInstance().signOut()
            runCatching { app.stopService(Intent(app, CallNotificationService::class.java)) }
            app.startActivity(Intent(app, LoginActivity::class.java).apply {
                flags = Intent.FLAG_ACTIVITY_NEW_TASK or Intent.FLAG_ACTIVITY_CLEAR_TASK
                putExtra(LoginActivity.EXTRA_MESSAGE, message)
            })
        }
    }
}
