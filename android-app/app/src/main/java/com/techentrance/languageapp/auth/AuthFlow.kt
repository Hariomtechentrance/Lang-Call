package com.techentrance.languageapp.auth

import android.app.Activity
import android.content.Context
import android.content.Intent
import androidx.credentials.CredentialManager
import androidx.credentials.CustomCredential
import androidx.credentials.GetCredentialRequest
import com.google.android.libraries.identity.googleid.GetSignInWithGoogleOption
import com.google.android.libraries.identity.googleid.GoogleIdTokenCredential
import com.google.firebase.auth.FirebaseAuth
import com.google.firebase.auth.GoogleAuthProvider
import com.techentrance.languageapp.CompleteProfileActivity
import com.techentrance.languageapp.HomeActivity
import com.techentrance.languageapp.LoginActivity
import com.techentrance.languageapp.PhoneAuthActivity
import com.techentrance.languageapp.data.FirebaseLoginRequest
import com.techentrance.languageapp.data.RetrofitClient
import com.techentrance.languageapp.data.SessionManager
import kotlinx.coroutines.tasks.await
import org.json.JSONArray
import org.json.JSONObject

/** Shared sign-in steps used by every login screen. */
object AuthFlow {

    class AuthError(message: String) : Exception(message)

    /**
     * The user is signed in to Firebase (email, Google or mobile OTP). Swap that for a LangCall
     * session on our server, then open the right next screen. Throws AuthError with a
     * user-readable message on failure.
     */
    suspend fun completeSignIn(activity: Activity, name: String? = null, language: String? = null) {
        val user = FirebaseAuth.getInstance().currentUser ?: throw AuthError("Sign-in failed. Please try again.")
        val idToken = user.getIdToken(true).await().token ?: throw AuthError("Sign-in failed. Please try again.")
        val resp = try {
            RetrofitClient.api.firebaseLogin(FirebaseLoginRequest(idToken, name, language))
        } catch (e: Exception) {
            throw AuthError("Cannot reach the LangCall server. Check your internet connection.")
        }
        val body = resp.body()
        if (!resp.isSuccessful || body == null) {
            FirebaseAuth.getInstance().signOut()
            throw AuthError(parseError(resp.errorBody()?.string()))
        }
        SessionManager(activity).save(body)

        val next = when {
            body.needs_profile -> Intent(activity, CompleteProfileActivity::class.java)
            body.needs_phone -> PhoneAuthActivity.linkIntent(activity, firstTimeSetup = true)
            else -> Intent(activity, HomeActivity::class.java)
        }
        next.flags = Intent.FLAG_ACTIVITY_NEW_TASK or Intent.FLAG_ACTIVITY_CLEAR_TASK
        activity.startActivity(next)
    }

    /** After a profile change (e.g. a newly verified phone), refresh the LangCall session. */
    suspend fun refreshSession(context: Context): Boolean {
        val user = FirebaseAuth.getInstance().currentUser ?: return false
        val idToken = user.getIdToken(true).await().token ?: return false
        val resp = RetrofitClient.api.firebaseLogin(FirebaseLoginRequest(idToken))
        val body = resp.body() ?: throw AuthError(parseError(resp.errorBody()?.string()))
        SessionManager(context).save(body)
        return true
    }

    // ── Google ──────────────────────────────────────────────────

    /** Real Google sign-in via Credential Manager. Needs google-services.json (web client id). */
    suspend fun signInWithGoogle(activity: Activity) {
        val resId = activity.resources.getIdentifier("default_web_client_id", "string", activity.packageName)
        if (resId == 0) throw AuthError("Google sign-in is not set up yet (google-services.json missing).")
        val option = GetSignInWithGoogleOption.Builder(activity.getString(resId)).build()
        val request = GetCredentialRequest.Builder().addCredentialOption(option).build()
        val credential = CredentialManager.create(activity).getCredential(activity, request).credential
        if (credential !is CustomCredential ||
            credential.type != GoogleIdTokenCredential.TYPE_GOOGLE_ID_TOKEN_CREDENTIAL) {
            throw AuthError("Google sign-in returned an unexpected response.")
        }
        val googleIdToken = GoogleIdTokenCredential.createFrom(credential.data).idToken
        FirebaseAuth.getInstance().signInWithCredential(GoogleAuthProvider.getCredential(googleIdToken, null)).await()
    }

    /** Emulator only: the Auth emulator accepts an unsigned stand-in for a Google ID token. */
    suspend fun signInWithGoogleOnEmulator(email: String, name: String) {
        val fake = JSONObject().apply {
            put("sub", "emu-google-" + email.lowercase().hashCode().toUInt())
            put("email", email)
            put("email_verified", true)
            put("name", name)
        }.toString()
        FirebaseAuth.getInstance().signInWithCredential(GoogleAuthProvider.getCredential(fake, null)).await()
    }

    // ── Sign out ────────────────────────────────────────────────

    /** Ends the session everywhere: our server (revokes the token), Firebase and this device. */
    suspend fun signOut(context: Context) {
        val session = SessionManager(context)
        val bearer = session.bearerToken
        session.clear()
        FirebaseAuth.getInstance().signOut()
        try { CredentialManager.create(context).clearCredentialState(androidx.credentials.ClearCredentialStateRequest()) } catch (_: Exception) {}
        try { RetrofitClient.api.logout(bearer) } catch (_: Exception) {}
    }

    fun goToLogin(activity: Activity, message: String? = null) {
        activity.startActivity(Intent(activity, LoginActivity::class.java).apply {
            flags = Intent.FLAG_ACTIVITY_NEW_TASK or Intent.FLAG_ACTIVITY_CLEAR_TASK
            message?.let { putExtra(LoginActivity.EXTRA_MESSAGE, it) }
        })
    }

    // ── Pending profile from the sign-up form (used at first sign-in after email verification) ──

    fun savePendingProfile(context: Context, email: String, name: String, language: String) {
        context.getSharedPreferences("langcall_app", Context.MODE_PRIVATE).edit()
            .putString("pending_name_${email.lowercase()}", name)
            .putString("pending_lang_${email.lowercase()}", language)
            .apply()
    }

    fun pendingProfile(context: Context, email: String): Pair<String?, String?> {
        val p = context.getSharedPreferences("langcall_app", Context.MODE_PRIVATE)
        return p.getString("pending_name_${email.lowercase()}", null) to
               p.getString("pending_lang_${email.lowercase()}", null)
    }

    // ── Errors ──────────────────────────────────────────────────

    fun parseError(body: String?): String {
        if (body.isNullOrEmpty()) return "Something went wrong. Please try again."
        return try {
            when (val detail = JSONObject(body).get("detail")) {
                is JSONArray -> detail.getJSONObject(0).optString("msg", body)
                else -> detail.toString()
            }
        } catch (_: Exception) { body }
    }

    /** Turns Firebase exceptions into plain-language messages. */
    fun friendly(e: Throwable): String = when (e) {
        is AuthError -> e.message ?: "Sign-in failed"
        is com.google.firebase.auth.FirebaseAuthInvalidCredentialsException ->
            when (e.errorCode) {
                "ERROR_INVALID_VERIFICATION_CODE" -> "That code is not correct. Check the SMS and try again."
                "ERROR_INVALID_PHONE_NUMBER" -> "That mobile number doesn't look right."
                "ERROR_INVALID_EMAIL" -> "That email address doesn't look right."
                else -> "Wrong email or password."
            }
        is com.google.firebase.auth.FirebaseAuthUserCollisionException ->
            when (e.errorCode) {
                "ERROR_EMAIL_ALREADY_IN_USE" -> "An account with this email already exists. Sign in instead."
                "ERROR_CREDENTIAL_ALREADY_IN_USE" -> "This mobile number already belongs to another LangCall account."
                else -> "This account already exists."
            }
        is com.google.firebase.auth.FirebaseAuthWeakPasswordException -> "Password is too weak. Use at least 8 characters with letters and numbers."
        is com.google.firebase.auth.FirebaseAuthInvalidUserException -> "No account found, or it was disabled."
        is com.google.firebase.FirebaseTooManyRequestsException -> "Too many attempts. Please wait a few minutes and try again."
        is com.google.firebase.FirebaseNetworkException -> NO_CONNECTION
        is androidx.credentials.exceptions.GetCredentialCancellationException -> "Google sign-in was cancelled."
        is androidx.credentials.exceptions.NoCredentialException -> "No Google account found on this phone. Add one in Settings."
        is java.io.IOException -> NO_CONNECTION
        else -> {
            // Firebase reports connection failures as a generic "internal error" with the cause in the text
            val msg = e.message.orEmpty()
            if (CONNECTION_HINTS.any { msg.contains(it, ignoreCase = true) }) NO_CONNECTION
            else msg.ifBlank { "Something went wrong. Please try again." }
        }
    }

    private const val NO_CONNECTION = "Can't reach the sign-in server. Check your internet connection and try again."
    private val CONNECTION_HINTS = listOf(
        "Failed to connect", "Unable to resolve host", "timeout", "timed out",
        "Connection refused", "Connection reset", "network error", "unreachable",
    )

    /** Shows a sign-in failure in a dialog, so it can't vanish before the user reads it (unlike a toast). */
    fun showError(activity: Activity, message: String, title: String = "Couldn't sign in") {
        if (activity.isFinishing || activity.isDestroyed) return
        androidx.appcompat.app.AlertDialog.Builder(activity)
            .setTitle(title)
            .setMessage(message)
            .setPositiveButton("OK", null)
            .show()
    }
}
