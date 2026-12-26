package com.techentrance.languageapp

import android.content.Intent
import android.os.Bundle
import android.view.View
import android.widget.Toast
import androidx.appcompat.app.AlertDialog
import androidx.appcompat.app.AppCompatActivity
import androidx.lifecycle.lifecycleScope
import com.google.firebase.auth.FirebaseAuth
import com.techentrance.languageapp.auth.AuthFlow
import com.techentrance.languageapp.db.AppDatabase
import com.techentrance.languageapp.data.INDIAN_LANGUAGES
import com.techentrance.languageapp.data.languageAdapter
import com.techentrance.languageapp.data.RetrofitClient
import com.techentrance.languageapp.data.SessionManager
import com.techentrance.languageapp.data.UpdateProfileRequest
import com.techentrance.languageapp.databinding.ActivityProfileBinding
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.launch
import kotlinx.coroutines.tasks.await
import kotlinx.coroutines.withContext

class ProfileActivity : AppCompatActivity() {

    private lateinit var binding: ActivityProfileBinding
    private lateinit var session: SessionManager

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        binding = ActivityProfileBinding.inflate(layoutInflater)
        setContentView(binding.root)
        supportActionBar?.hide()

        session = SessionManager(this)
        populateUI()
        setupActions()
    }

    override fun onResume() {
        super.onResume()
        refreshFromServer()   // also picks up a number just verified with OTP
    }

    private fun populateUI() {
        val name = session.userName ?: "User"
        val parts = name.trim().split(" ")
        val initials = if (parts.size >= 2)
            "${parts[0].firstOrNull() ?: ""}${parts[1].firstOrNull() ?: ""}".uppercase()
        else name.take(2).uppercase()

        binding.tvAvatar.text = initials
        binding.tvProfileName.text = name
        binding.tvProfileEmail.text = session.userEmail ?: ""
        binding.tvAccountEmail.text = "Email: ${session.userEmail ?: "—"}"
        binding.etPhone.setText(session.userPhone ?: "")
        binding.btnSavePhone.text = if (session.userPhone != null && session.phoneVerified) "Change number" else "Verify number (OTP)"

        binding.spinnerLanguage.adapter = languageAdapter(this)
        val idx = INDIAN_LANGUAGES.indexOf(session.userLanguage ?: "hindi").coerceAtLeast(0)
        binding.spinnerLanguage.setSelection(idx)
    }

    private fun setupActions() {
        binding.btnBack.setOnClickListener { finish() }
        binding.btnDeleteAccount.setOnClickListener { confirmDeleteAccount() }

        binding.btnSavePhone.setOnClickListener {
            // Numbers are only saved after an SMS OTP proves the user owns them
            val typed = binding.etPhone.text.toString().trim().takeIf { it.isNotEmpty() && it != session.userPhone }
            startActivity(PhoneAuthActivity.linkIntent(this, prefill = typed))
        }

        binding.btnSaveLanguage.setOnClickListener {
            val selectedIdx = binding.spinnerLanguage.selectedItemPosition
            if (selectedIdx < 0 || selectedIdx >= INDIAN_LANGUAGES.size) return@setOnClickListener
            val language = INDIAN_LANGUAGES[selectedIdx]
            setLoading(true)
            lifecycleScope.launch {
                try {
                    val resp = RetrofitClient.api.updateProfile(session.bearerToken, UpdateProfileRequest(preferred_language = language))
                    if (resp.isSuccessful) {
                        session.userLanguage = language
                        toast("Language saved ✓")
                    } else {
                        toast("Failed to save language")
                    }
                } catch (_: Exception) { toast("Cannot connect to server") }
                finally { setLoading(false) }
            }
        }
    }

    private fun refreshFromServer() {
        lifecycleScope.launch {
            try {
                val resp = RetrofitClient.api.getMe(session.bearerToken)
                if (resp.isSuccessful && resp.body() != null) {
                    val user = resp.body()!!
                    session.saveUser(user)
                    session.userLanguage = user.preferred_language
                    if (!user.phone.isNullOrEmpty()) binding.etPhone.setText(user.phone)
                    binding.btnSavePhone.text = if (!user.phone.isNullOrEmpty() && user.phone_verified) "Change number" else "Verify number (OTP)"
                    val idx = INDIAN_LANGUAGES.indexOf(user.preferred_language).coerceAtLeast(0)
                    binding.spinnerLanguage.setSelection(idx)
                    binding.tvAccountJoined.text = "Member since: ${user.created_at.take(10)}"
                }
            } catch (_: Exception) {}
        }
    }

    // ── Delete account (Google Play requires this inside the app) ──────────────

    private fun confirmDeleteAccount() {
        AlertDialog.Builder(this)
            .setTitle("Delete your account?")
            .setMessage("This permanently deletes your LangCall account: your name, email, mobile number, " +
                "settings and the call transcripts saved on this phone. People you have called will see " +
                "\"Deleted user\" in their call history.\n\nAny minutes you have left are lost, " +
                "and signing up again doesn't bring back free minutes.\n\nThis cannot be undone.")
            .setPositiveButton("Delete account") { _, _ -> deleteAccount() }
            .setNegativeButton("Cancel", null)
            .show()
    }

    private fun deleteAccount() {
        setLoading(true)
        binding.btnDeleteAccount.isEnabled = false
        lifecycleScope.launch {
            try {
                val resp = RetrofitClient.api.deleteAccount(session.bearerToken)
                if (!resp.isSuccessful) {
                    AuthFlow.showError(this@ProfileActivity, AuthFlow.parseError(resp.errorBody()?.string()),
                        "Couldn't delete your account")
                    return@launch
                }
                // The Firebase sign-in as well. Firebase can insist on a recent sign-in first; the
                // LangCall account and its data are already gone, so that is not an error for the user.
                try { FirebaseAuth.getInstance().currentUser?.delete()?.await() } catch (_: Exception) {}
                runCatching { stopService(Intent(this@ProfileActivity, CallNotificationService::class.java)) }
                withContext(Dispatchers.IO) { AppDatabase.get(this@ProfileActivity).clearAllTables() }
                AuthFlow.signOut(this@ProfileActivity)
                AuthFlow.goToLogin(this@ProfileActivity, "Your LangCall account has been deleted.")
            } catch (_: Exception) {
                toast("Can't reach LangCall. Check your internet connection and try again.")
            } finally {
                setLoading(false)
                binding.btnDeleteAccount.isEnabled = true
            }
        }
    }

    private fun toast(msg: String) = Toast.makeText(this, msg, Toast.LENGTH_SHORT).show()

    private fun setLoading(loading: Boolean) {
        binding.progressProfile.visibility = if (loading) View.VISIBLE else View.GONE
        binding.btnSavePhone.isEnabled = !loading
        binding.btnSaveLanguage.isEnabled = !loading
    }
}
