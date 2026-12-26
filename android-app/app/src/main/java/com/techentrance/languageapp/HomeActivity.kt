package com.techentrance.languageapp

import android.Manifest
import android.content.Context
import android.content.Intent
import android.content.pm.PackageManager
import android.app.NotificationManager
import android.net.Uri
import android.os.Bundle
import android.provider.Settings
import android.provider.ContactsContract
import android.text.InputType
import android.util.Log
import android.view.View
import android.widget.*
import androidx.activity.result.contract.ActivityResultContracts
import androidx.appcompat.app.AlertDialog
import androidx.appcompat.app.AppCompatActivity
import androidx.appcompat.app.AppCompatDelegate
import androidx.core.content.ContextCompat
import androidx.lifecycle.lifecycleScope
import com.google.android.material.textfield.TextInputEditText
import com.google.firebase.auth.FirebaseAuth
import com.techentrance.languageapp.auth.AuthFlow
import com.techentrance.languageapp.auth.FirebaseSetup
import com.techentrance.languageapp.data.*
import com.techentrance.languageapp.databinding.ActivityHomeBinding
import com.techentrance.languageapp.push.Push
import kotlinx.coroutines.flow.launchIn
import kotlinx.coroutines.flow.onEach
import kotlinx.coroutines.launch
import org.json.JSONObject

class HomeActivity : AppCompatActivity() {

    companion object {
        const val EXTRA_PREFILL_PHONE = "prefill_phone"
        private const val TAG = "HomeActivity"
    }

    private lateinit var binding: ActivityHomeBinding
    private lateinit var session: SessionManager
    private lateinit var connectivity: ConnectivityObserver

    // Contacts picker: Android's own picker lets the app read only the one contact chosen, so no
    // contacts permission is needed and the address book is never read or uploaded.
    private val contactPicker = registerForActivityResult(
        ActivityResultContracts.StartActivityForResult()
    ) { result ->
        if (result.resultCode == RESULT_OK) {
            result.data?.data?.let { uri ->
                val cursor = contentResolver.query(uri,
                    arrayOf(ContactsContract.CommonDataKinds.Phone.NUMBER), null, null, null)
                cursor?.use {
                    if (it.moveToFirst()) {
                        val number = it.getString(0)?.replace("\\s".toRegex(), "") ?: return@use
                        binding.etCallPhone.setText(number)
                    }
                }
            }
        }
    }

    private val notifPermissionLauncher = registerForActivityResult(
        ActivityResultContracts.RequestPermission()
    ) { granted -> if (granted) listenForCalls() }

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        binding = ActivityHomeBinding.inflate(layoutInflater)
        setContentView(binding.root)
        supportActionBar?.hide()
        session = SessionManager(this)
        connectivity = ConnectivityObserver(this)

        if (session.isLoggedIn && (session.authProvider == "legacy" || FirebaseAuth.getInstance().currentUser == null)) {
            // Signed in with the old email/password login: move them to the new secure login
            lifecycleScope.launch {
                AuthFlow.signOut(this@HomeActivity)
                AuthFlow.goToLogin(this@HomeActivity,
                    "We've upgraded sign-in. Please sign in again with Google, your mobile number, or email.\n\n" +
                    "Had an email account before? Tap 'Create an account' with the same email — your call history is kept.")
            }
            return
        }

        populateUI()
        refreshProfileFromServer()
        requestNotifPermissionThenStartService()
        observeConnectivity()

        intent.getStringExtra(EXTRA_PREFILL_PHONE)?.let { binding.etCallPhone.setText(it) }

        binding.btnCall.setOnClickListener { initiateCall() }
        binding.btnMinutes.setOnClickListener { startActivity(Intent(this, WalletActivity::class.java)) }
        binding.btnPickContact.setOnClickListener { openContactsPicker() }
        binding.btnSavePhone.setOnClickListener { savePhone() }
        binding.btnSaveLanguage.setOnClickListener { saveLanguage() }
        binding.btnSettings.setOnClickListener { showServerUrlDialog() }
        // Choosing another server is a developer tool: release builds always use the production server
        binding.btnSettings.visibility = if (BuildConfig.DEBUG) View.VISIBLE else View.GONE
        binding.btnDarkMode.setOnClickListener { toggleDarkMode() }
        binding.btnCallHistory.setOnClickListener { startActivity(Intent(this, CallHistoryActivity::class.java)) }
        binding.btnProfile.setOnClickListener { startActivity(Intent(this, ProfileActivity::class.java)) }
        binding.btnInviteFriend.setOnClickListener { inviteFriend() }
        binding.btnChangePassword.setOnClickListener { startActivity(Intent(this, ChangePasswordActivity::class.java)) }
        // Google and mobile-OTP accounts have no LangCall password to change
        binding.btnChangePassword.visibility = if (session.authProvider == "password") View.VISIBLE else View.GONE
        binding.btnLogout.setOnClickListener { confirmLogout() }
    }

    override fun onResume() {
        super.onResume()
        // Coming back from phone verification / profile: show the latest number
        if (::binding.isInitialized && session.isLoggedIn) {
            showPhone(session.userPhone)
            refreshMinutes()   // after a call, or after buying minutes
        }
    }

    // ── Minutes ──────────────────────────────────────────────────────────────

    private fun refreshMinutes() {
        lifecycleScope.launch {
            try {
                val resp = RetrofitClient.api.getWallet(session.bearerToken)
                val w = resp.body() ?: return@launch
                if (!resp.isSuccessful) return@launch
                // Server has minutes switched off: calls are free, nothing to show
                binding.btnMinutes.visibility = if (w.billing_enabled) View.VISIBLE else View.GONE
                binding.btnMinutes.text = "⏱ ${minutesLeftText(w.balance_seconds)} left"
            } catch (_: Exception) {}
        }
    }

    private fun showOutOfMinutes(msg: String) {
        AlertDialog.Builder(this)
            .setTitle("You're out of minutes")
            .setMessage(msg)
            .setPositiveButton("Buy minutes") { _, _ ->
                startActivity(Intent(this, WalletActivity::class.java)
                    .putExtra(WalletActivity.EXTRA_REASON, "You're out of minutes. Buy a pack to make calls (answering stays free)."))
            }
            .setNegativeButton("Not now", null)
            .show()
    }

    private fun showPhone(phone: String?) {
        val verified = phone != null && session.phoneVerified
        binding.tvUserPhone.text = when {
            phone == null -> "No mobile number yet — verify it below so people can call you"
            verified -> "📱 $phone ✓ verified"
            else -> "📱 $phone (not verified yet)"
        }
        phone?.let { binding.etMyPhone.setText(it) }
        binding.btnSavePhone.text = if (verified) "Change mobile number" else "Verify mobile number (OTP)"
    }

    override fun onNewIntent(intent: Intent?) {
        super.onNewIntent(intent)
        intent?.getStringExtra(EXTRA_PREFILL_PHONE)?.let { binding.etCallPhone.setText(it) }
    }

    // ── Offline banner ───────────────────────────────────────────────────────

    private fun observeConnectivity() {
        connectivity.statusFlow.onEach { isOnline ->
            binding.tvOfflineBanner.visibility = if (isOnline) View.GONE else View.VISIBLE
        }.launchIn(lifecycleScope)
    }

    // ── Dark mode ────────────────────────────────────────────────────────────

    private fun toggleDarkMode() {
        val prefs = getSharedPreferences("langcall_app", Context.MODE_PRIVATE)
        val isDark = prefs.getBoolean("dark_mode", true)
        val newDark = !isDark
        prefs.edit().putBoolean("dark_mode", newDark).apply()
        AppCompatDelegate.setDefaultNightMode(
            if (newDark) AppCompatDelegate.MODE_NIGHT_YES else AppCompatDelegate.MODE_NIGHT_NO
        )
    }

    // ── Avatar with initials ─────────────────────────────────────────────────

    private fun populateUI() {
        val name = session.userName ?: "User"
        binding.tvUserName.text = "Hi, $name 👋"
        showPhone(session.userPhone)

        // Avatar: first letter of first + last name
        val parts = name.trim().split(" ")
        val initials = if (parts.size >= 2)
            "${parts[0].firstOrNull() ?: ""}${parts[1].firstOrNull() ?: ""}".uppercase()
        else
            name.take(2).uppercase()
        binding.tvAvatar.text = initials

        binding.spinnerLanguage.adapter = languageAdapter(this)
        val idx = INDIAN_LANGUAGES.indexOf(session.userLanguage ?: "hindi").coerceAtLeast(0)
        binding.spinnerLanguage.setSelection(idx)
    }

    // ── Contacts picker ──────────────────────────────────────────────────────

    private fun openContactsPicker() {
        val intent = Intent(Intent.ACTION_PICK, ContactsContract.CommonDataKinds.Phone.CONTENT_URI)
        try {
            contactPicker.launch(intent)
        } catch (_: android.content.ActivityNotFoundException) {
            Toast.makeText(this, "No contacts app on this phone", Toast.LENGTH_SHORT).show()
        }
    }

    // ── Invite friend ────────────────────────────────────────────────────────

    private fun inviteFriend() {
        val myPhone = session.userPhone ?: ""
        val msg = "Hey! I use LangCall to make translation calls across Indian languages. " +
                "You can call me on $myPhone. Download LangCall and let's talk! 🌏📞"
        startActivity(Intent.createChooser(Intent(Intent.ACTION_SEND).apply {
            type = "text/plain"
            putExtra(Intent.EXTRA_TEXT, msg)
        }, "Invite friend via"))
    }

    // ── Profile sync ─────────────────────────────────────────────────────────

    private fun refreshProfileFromServer() {
        lifecycleScope.launch {
            try {
                val resp = RetrofitClient.api.getMe(session.bearerToken)
                if (resp.isSuccessful && resp.body() != null) {
                    val user = resp.body()!!
                    session.saveUser(user)
                    showPhone(user.phone)
                    val idx = INDIAN_LANGUAGES.indexOf(user.preferred_language).coerceAtLeast(0)
                    binding.spinnerLanguage.setSelection(idx)
                    // New Terms/Privacy Policy, never accepted, or the yearly reminder is due
                    if (user.needs_consent || user.consent_reminder) {
                        ConsentActivity.open(this@HomeActivity, reminder = !user.needs_consent)
                    }
                }
            } catch (_: Exception) {}
        }
    }

    // ── Phone number save ────────────────────────────────────────────────────

    private fun savePhone() {
        // Numbers are only saved after an SMS OTP proves the user owns them
        val typed = binding.etMyPhone.text.toString().trim().takeIf { it.isNotEmpty() && it != session.userPhone }
        startActivity(PhoneAuthActivity.linkIntent(this, prefill = typed))
    }

    // ── Outgoing call ────────────────────────────────────────────────────────

    private fun initiateCall() {
        val phone = binding.etCallPhone.text.toString().trim()
        if (phone.isEmpty()) { Toast.makeText(this, "Enter the phone number to call", Toast.LENGTH_SHORT).show(); return }
        if (session.userPhone.isNullOrEmpty()) {
            Toast.makeText(this, "Please save your own phone number first", Toast.LENGTH_LONG).show(); return
        }
        if (!connectivity.isOnline) {
            Toast.makeText(this, "No internet connection", Toast.LENGTH_SHORT).show(); return
        }
        val language = INDIAN_LANGUAGES[binding.spinnerLanguage.selectedItemPosition]
        binding.btnCall.isEnabled = false
        binding.callProgress.visibility = View.VISIBLE
        binding.tvCallStatus.text = "Looking up user…"
        binding.tvCallStatus.visibility = View.VISIBLE
        lifecycleScope.launch {
            try {
                val resp = RetrofitClient.api.initiateCall(session.bearerToken, InitiateCallRequest(phone, language))
                if (resp.isSuccessful && resp.body() != null) {
                    val call = resp.body()!!
                    binding.tvCallStatus.text = call.message
                    var calleeId = -1
                    try {
                        val userResp = RetrofitClient.api.findByPhone(session.bearerToken, phone)
                        if (userResp.isSuccessful) calleeId = userResp.body()?.id ?: -1
                    } catch (_: Exception) {}
                    startActivity(Intent(this@HomeActivity, CallActivity::class.java).apply {
                        putExtra(CallActivity.EXTRA_ROOM_ID, call.room_id)
                        putExtra(CallActivity.EXTRA_LANGUAGE, language)
                        putExtra(CallActivity.EXTRA_CALLEE_NAME, call.callee_name)
                        putExtra(CallActivity.EXTRA_CALLEE_ID, calleeId)
                        putExtra(CallActivity.EXTRA_CALLEE_LANGUAGE, call.callee_language)
                    })
                } else {
                    val error = parseError(resp.errorBody()?.string())   // the body can be read only once
                    when {
                        resp.code() == 402 -> showOutOfMinutes(error)
                        // Terms/Privacy not accepted yet (or changed): show them
                        resp.code() == 403 && error.contains("Terms of Use") ->
                            ConsentActivity.open(this@HomeActivity, reminder = false)
                        else -> Toast.makeText(this@HomeActivity, error, Toast.LENGTH_LONG).show()
                    }
                }
            } catch (e: Exception) {
                Toast.makeText(this@HomeActivity, "Can't reach LangCall. Check your internet connection and try again.", Toast.LENGTH_LONG).show()
            } finally {
                binding.btnCall.isEnabled = true
                binding.callProgress.visibility = View.GONE
                binding.tvCallStatus.visibility = View.GONE
            }
        }
    }

    // ── Language save ────────────────────────────────────────────────────────

    private fun saveLanguage() {
        val language = INDIAN_LANGUAGES[binding.spinnerLanguage.selectedItemPosition]
        binding.btnSaveLanguage.isEnabled = false
        val label = binding.btnSaveLanguage.text
        binding.btnSaveLanguage.text = "Saving…"
        lifecycleScope.launch {
            try {
                val resp = RetrofitClient.api.updateProfile(session.bearerToken, UpdateProfileRequest(preferred_language = language))
                if (resp.isSuccessful) {
                    session.userLanguage = language
                    Toast.makeText(this@HomeActivity, "Language saved ✓", Toast.LENGTH_SHORT).show()
                } else {
                    Toast.makeText(this@HomeActivity, parseError(resp.errorBody()?.string()), Toast.LENGTH_LONG).show()
                }
            } catch (_: Exception) {
                Toast.makeText(this@HomeActivity, "Could not save. Check your internet connection.", Toast.LENGTH_SHORT).show()
            } finally {
                binding.btnSaveLanguage.isEnabled = true
                binding.btnSaveLanguage.text = label
            }
        }
    }

    // ── Server URL dialog ────────────────────────────────────────────────────

    private fun showServerUrlDialog() {
        val currentUrl = session.serverUrl ?: RetrofitClient.baseUrl.trimEnd('/')
        // Test sign-ins (Auth emulator) can only be checked by your local backend
        val resetUrl = if (FirebaseSetup.usingEmulator) LangCallApp.LOCAL_SERVER else RetrofitClient.DEFAULT_SERVER
        val input = TextInputEditText(this).apply {
            setText(currentUrl)
            hint = "https://lang-call.onrender.com"
            inputType = InputType.TYPE_CLASS_TEXT or InputType.TYPE_TEXT_VARIATION_URI
            setPadding(48, 32, 48, 32)
        }
        AlertDialog.Builder(this)
            .setTitle("Server URL")
            .setMessage(
                "Production: ${RetrofitClient.DEFAULT_SERVER}" +
                    (if (BuildConfig.DEBUG) "\nLocal (this build): ${LangCallApp.LOCAL_SERVER}" else "")
            )
            .setView(input)
            .setPositiveButton("Save") { _, _ ->
                val url = input.text.toString().trim().trimEnd('/')
                if (url.isNotEmpty()) {
                    session.serverUrl = url
                    RetrofitClient.configure(url)
                    Toast.makeText(this, "Server URL updated ✓", Toast.LENGTH_SHORT).show()
                }
            }
            .setNegativeButton("Cancel", null)
            .setNeutralButton("Reset") { _, _ ->
                session.serverUrl = null
                RetrofitClient.configure(resetUrl)
                Toast.makeText(this, "Reset to $resetUrl", Toast.LENGTH_SHORT).show()
            }
            .show()
    }

    // ── Notification service ─────────────────────────────────────────────────

    private fun requestNotifPermissionThenStartService() {
        if (android.os.Build.VERSION.SDK_INT >= android.os.Build.VERSION_CODES.TIRAMISU) {
            when {
                ContextCompat.checkSelfPermission(this, Manifest.permission.POST_NOTIFICATIONS)
                        == PackageManager.PERMISSION_GRANTED -> listenForCalls()
                else -> notifPermissionLauncher.launch(Manifest.permission.POST_NOTIFICATIONS)
            }
        } else listenForCalls()
    }

    /**
     * Incoming calls: by push message when the server can send them (push/Push.kt), otherwise
     * over an open connection kept by CallNotificationService.
     */
    private fun listenForCalls() {
        askForLockScreenRinging()
        lifecycleScope.launch {
            if (Push.register(this@HomeActivity)) {
                Log.i(TAG, "Calls arrive by push message")
                runCatching { stopService(Intent(this@HomeActivity, CallNotificationService::class.java)) }
            } else {
                launchNotificationService()
            }
        }
    }

    /**
     * Android 14+ lets an app ring over the lock screen only with "full-screen notifications"
     * allowed. Calling apps get it on Google Play, but people (or the phone maker) can turn it off.
     */
    private fun askForLockScreenRinging() {
        if (android.os.Build.VERSION.SDK_INT < 34) return
        if (getSystemService(NotificationManager::class.java).canUseFullScreenIntent()) return
        val prefs = getSharedPreferences("langcall_app", Context.MODE_PRIVATE)
        if (prefs.getBoolean("asked_full_screen", false)) return
        prefs.edit().putBoolean("asked_full_screen", true).apply()
        AlertDialog.Builder(this)
            .setTitle("Show calls on the lock screen")
            .setMessage("So you can see who is calling and answer when your phone is locked, allow LangCall " +
                "to use full-screen notifications.")
            .setPositiveButton("Allow") { _, _ ->
                runCatching {
                    startActivity(Intent(Settings.ACTION_MANAGE_APP_USE_FULL_SCREEN_INTENT, Uri.parse("package:$packageName")))
                }
            }
            .setNegativeButton("Not now", null)
            .show()
    }

    private fun launchNotificationService() {
        try {
            val intent = Intent(this, CallNotificationService::class.java)
            if (android.os.Build.VERSION.SDK_INT >= android.os.Build.VERSION_CODES.O)
                startForegroundService(intent)
            else startService(intent)
        } catch (e: Exception) {
            Log.e(TAG, "Could not start notification service: ${e.message}")
        }
    }

    // ── Helpers ──────────────────────────────────────────────────────────────

    private fun parseError(errorBody: String?): String {
        if (errorBody.isNullOrEmpty()) return "Something went wrong"
        return try { JSONObject(errorBody).getString("detail") } catch (_: Exception) { errorBody }
    }

    private fun confirmLogout() {
        AlertDialog.Builder(this)
            .setTitle("Logout")
            .setMessage("Are you sure?")
            .setPositiveButton("Logout") { _, _ ->
                try { stopService(Intent(this, CallNotificationService::class.java)) } catch (_: Exception) {}
                lifecycleScope.launch {
                    AuthFlow.signOut(this@HomeActivity)   // server token revoked, Firebase + device cleared
                    AuthFlow.goToLogin(this@HomeActivity)
                }
            }
            .setNegativeButton("Cancel", null)
            .show()
    }
}
