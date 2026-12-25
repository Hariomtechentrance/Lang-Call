package com.techentrance.languageapp

import android.content.Context
import android.content.Intent
import android.os.Bundle
import android.os.CountDownTimer
import android.view.View
import android.widget.Toast
import androidx.appcompat.app.AppCompatActivity
import androidx.lifecycle.lifecycleScope
import com.google.firebase.FirebaseException
import com.google.firebase.auth.FirebaseAuth
import com.google.firebase.auth.PhoneAuthCredential
import com.google.firebase.auth.PhoneAuthOptions
import com.google.firebase.auth.PhoneAuthProvider
import com.techentrance.languageapp.auth.AuthFlow
import com.techentrance.languageapp.auth.FirebaseSetup
import com.techentrance.languageapp.data.SessionManager
import com.techentrance.languageapp.databinding.ActivityPhoneAuthBinding
import kotlinx.coroutines.launch
import kotlinx.coroutines.tasks.await
import java.util.concurrent.TimeUnit

/**
 * Mobile number + SMS OTP, in two modes:
 *  • sign-in  — "Continue with mobile number" on the login screen
 *  • link     — add/verify a number on the account you're signed in to. Calls are routed by
 *               phone number, so LangCall only ever stores numbers proven with an OTP.
 */
class PhoneAuthActivity : AppCompatActivity() {

    companion object {
        private const val EXTRA_LINK = "link"
        private const val EXTRA_FIRST_TIME = "first_time"
        private const val EXTRA_PREFILL = "prefill"
        private const val RESEND_SECONDS = 30L

        fun linkIntent(context: Context, firstTimeSetup: Boolean = false, prefill: String? = null) =
            Intent(context, PhoneAuthActivity::class.java).apply {
                putExtra(EXTRA_LINK, true)
                putExtra(EXTRA_FIRST_TIME, firstTimeSetup)
                prefill?.let { putExtra(EXTRA_PREFILL, it) }
            }

        /** "98765 43210" → "+919876543210"; numbers starting with + are kept as typed. */
        fun toE164(raw: String): String? {
            val s = raw.replace(Regex("[\\s\\-()]"), "")
            return when {
                s.startsWith("+") && s.drop(1).all(Char::isDigit) && s.length in 9..16 -> s
                s.length == 10 && s.all(Char::isDigit) && s[0] in "6789" -> "+91$s"
                s.length == 11 && s.startsWith("0") && s.all(Char::isDigit) -> "+91${s.drop(1)}"
                s.length == 12 && s.startsWith("91") && s.all(Char::isDigit) -> "+$s"
                else -> null
            }
        }
    }

    private lateinit var binding: ActivityPhoneAuthBinding
    private val auth by lazy { FirebaseAuth.getInstance() }
    private val linkMode by lazy { intent.getBooleanExtra(EXTRA_LINK, false) }
    private val firstTime by lazy { intent.getBooleanExtra(EXTRA_FIRST_TIME, false) }

    private var phoneE164: String? = null
    private var verificationId: String? = null
    private var resendToken: PhoneAuthProvider.ForceResendingToken? = null
    private var timer: CountDownTimer? = null

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        binding = ActivityPhoneAuthBinding.inflate(layoutInflater)
        setContentView(binding.root)
        supportActionBar?.hide()

        if (linkMode && auth.currentUser == null) {
            // Accounts from the old login have no Firebase identity to attach a number to
            lifecycleScope.launch {
                AuthFlow.signOut(this@PhoneAuthActivity)
                AuthFlow.goToLogin(this@PhoneAuthActivity,
                    "Please sign in again with the new login, then verify your mobile number.")
            }
            return
        }

        binding.tvTitle.text = if (linkMode) "Verify your mobile number" else "Sign in with mobile"
        binding.tvSubtitle.text = if (linkMode)
            "People call you on LangCall using this number. We'll send a 6-digit code by SMS to confirm it's yours."
        else "We'll send a 6-digit code by SMS. New here? We'll create your account."
        binding.tvSkip.visibility = if (firstTime) View.VISIBLE else View.GONE
        binding.btnBack.visibility = if (firstTime) View.GONE else View.VISIBLE
        binding.tvTestMode.visibility = if (FirebaseSetup.usingEmulator) View.VISIBLE else View.GONE
        intent.getStringExtra(EXTRA_PREFILL)?.let { binding.etPhone.setText(it.removePrefix("+91")) }

        binding.btnBack.setOnClickListener { finish() }
        binding.btnSendCode.setOnClickListener { sendCode(resend = false) }
        binding.tvResend.setOnClickListener { sendCode(resend = true) }
        binding.btnVerify.setOnClickListener { verifyTypedCode() }
        binding.tvChangeNumber.setOnClickListener { showStep(code = false) }
        binding.tvSkip.setOnClickListener { goHome() }
    }

    override fun onDestroy() {
        timer?.cancel()
        super.onDestroy()
    }

    // ── Step 1: send the SMS ────────────────────────────────────

    private fun sendCode(resend: Boolean) {
        val number = toE164(binding.etPhone.text.toString())
            ?: return toast("Enter a valid 10-digit mobile number")
        phoneE164 = number
        setLoading(true)
        val options = PhoneAuthOptions.newBuilder(auth)
            .setPhoneNumber(number)
            .setTimeout(60L, TimeUnit.SECONDS)
            .setActivity(this)
            .setCallbacks(callbacks)
            .apply { if (resend) resendToken?.let { setForceResendingToken(it) } }
            .build()
        PhoneAuthProvider.verifyPhoneNumber(options)
    }

    private val callbacks = object : PhoneAuthProvider.OnVerificationStateChangedCallbacks() {
        override fun onCodeSent(id: String, token: PhoneAuthProvider.ForceResendingToken) {
            verificationId = id
            resendToken = token
            setLoading(false)
            showStep(code = true)
            binding.tvSubtitle.text = "Enter the 6-digit code we sent to $phoneE164"
            startResendTimer()
        }

        // Android can read the SMS (or skip it) automatically on many phones
        override fun onVerificationCompleted(credential: PhoneAuthCredential) {
            credential.smsCode?.let { binding.etCode.setText(it) }
            finishWith(credential)
        }

        override fun onVerificationFailed(e: FirebaseException) {
            setLoading(false)
            AuthFlow.showError(this@PhoneAuthActivity, AuthFlow.friendly(e))
        }
    }

    // ── Step 2: check the code ──────────────────────────────────

    private fun verifyTypedCode() {
        val code = binding.etCode.text.toString().trim()
        val id = verificationId ?: return toast("Request a code first")
        if (code.length != 6) return toast("Enter the 6-digit code")
        finishWith(PhoneAuthProvider.getCredential(id, code))
    }

    private fun finishWith(credential: PhoneAuthCredential) {
        setLoading(true)
        lifecycleScope.launch {
            try {
                if (linkMode) {
                    val user = auth.currentUser!!
                    if (user.phoneNumber != null) {
                        user.updatePhoneNumber(credential).await()     // changing an existing number
                    } else {
                        user.linkWithCredential(credential).await()    // first number on this account
                    }
                    AuthFlow.refreshSession(this@PhoneAuthActivity)
                    toast("Mobile number verified ✓")
                    if (firstTime) goHome() else finish()
                } else {
                    auth.signInWithCredential(credential).await()
                    AuthFlow.completeSignIn(this@PhoneAuthActivity)
                }
            } catch (e: Exception) {
                AuthFlow.showError(this@PhoneAuthActivity, AuthFlow.friendly(e))
            } finally {
                setLoading(false)
            }
        }
    }

    // ── UI helpers ──────────────────────────────────────────────

    private fun showStep(code: Boolean) {
        binding.stepNumber.visibility = if (code) View.GONE else View.VISIBLE
        binding.stepCode.visibility = if (code) View.VISIBLE else View.GONE
        if (code) binding.etCode.requestFocus() else timer?.cancel()
    }

    private fun startResendTimer() {
        timer?.cancel()
        binding.tvResend.isEnabled = false
        timer = object : CountDownTimer(RESEND_SECONDS * 1000, 1000) {
            override fun onTick(ms: Long) { binding.tvResend.text = "Resend in ${ms / 1000}s" }
            override fun onFinish() {
                binding.tvResend.text = "Resend code"
                binding.tvResend.isEnabled = true
            }
        }.start()
    }

    private fun goHome() {
        startActivity(Intent(this, HomeActivity::class.java).apply {
            flags = Intent.FLAG_ACTIVITY_NEW_TASK or Intent.FLAG_ACTIVITY_CLEAR_TASK
        })
    }

    private fun setLoading(loading: Boolean) {
        binding.btnSendCode.isEnabled = !loading
        binding.btnVerify.isEnabled = !loading
        binding.progressBar.visibility = if (loading) View.VISIBLE else View.GONE
    }

    private fun toast(msg: String) = Toast.makeText(this, msg, Toast.LENGTH_LONG).show()
}
