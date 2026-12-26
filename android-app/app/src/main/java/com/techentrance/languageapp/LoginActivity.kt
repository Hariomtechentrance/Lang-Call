package com.techentrance.languageapp

import android.content.Intent
import android.os.Bundle
import android.util.Patterns
import android.view.View
import android.widget.EditText
import android.widget.LinearLayout
import android.widget.Toast
import androidx.appcompat.app.AlertDialog
import androidx.appcompat.app.AppCompatActivity
import androidx.lifecycle.lifecycleScope
import com.google.firebase.auth.FirebaseAuth
import com.techentrance.languageapp.auth.AuthFlow
import com.techentrance.languageapp.auth.FirebaseSetup
import com.techentrance.languageapp.databinding.ActivityLoginBinding
import kotlinx.coroutines.launch
import kotlinx.coroutines.tasks.await

/**
 * Sign in with Google, a mobile number (SMS OTP) or email + password.
 * New users can create an account; "Forgot password?" emails a reset link.
 */
class LoginActivity : AppCompatActivity() {

    companion object {
        const val EXTRA_MESSAGE = "message"
    }

    private lateinit var binding: ActivityLoginBinding
    private val auth by lazy { FirebaseAuth.getInstance() }

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        binding = ActivityLoginBinding.inflate(layoutInflater)
        setContentView(binding.root)
        supportActionBar?.hide()

        binding.tvTestMode.visibility = if (FirebaseSetup.usingEmulator) View.VISIBLE else View.GONE
        intent.getStringExtra(EXTRA_MESSAGE)?.let { showDialog("Please sign in", it) }

        binding.btnLogin.setOnClickListener { signInWithEmail() }
        binding.btnGoogle.setOnClickListener { signInWithGoogle() }
        binding.btnPhone.setOnClickListener {
            startActivity(Intent(this, PhoneAuthActivity::class.java))
        }
        binding.tvForgot.setOnClickListener { forgotPassword() }
        binding.tvTerms.setOnClickListener { WebPages.open(this, WebPages.TERMS) }
        binding.tvPrivacy.setOnClickListener { WebPages.open(this, WebPages.PRIVACY) }
        // Signed out: the website's complaint form (it can also look up a ticket's answer)
        binding.tvHelp.setOnClickListener { WebPages.open(this, WebPages.GRIEVANCE) }
        binding.tvGoRegister.setOnClickListener {
            startActivity(Intent(this, RegisterActivity::class.java))
        }
    }

    // ── Email + password ────────────────────────────────────────

    private fun signInWithEmail() {
        val email = binding.etEmail.text.toString().trim()
        val password = binding.etPassword.text.toString()   // never trim passwords
        if (!Patterns.EMAIL_ADDRESS.matcher(email).matches()) { toast("Enter a valid email address"); return }
        if (password.isEmpty()) { toast("Enter your password"); return }

        runWithProgress {
            val user = auth.signInWithEmailAndPassword(email, password).await().user!!
            if (!user.isEmailVerified) {
                auth.signOut()
                askToVerifyEmail(email, password)
                return@runWithProgress
            }
            val (name, language) = AuthFlow.pendingProfile(this, email)
            AuthFlow.completeSignIn(this, name, language)
        }
    }

    private fun askToVerifyEmail(email: String, password: String) {
        AlertDialog.Builder(this)
            .setTitle("Verify your email")
            .setMessage("We sent a verification link to $email. Open it, then sign in again.\n\nDidn't get it? Check spam, or send it again.")
            .setPositiveButton("OK", null)
            .setNeutralButton("Send again") { _, _ ->
                runWithProgress {
                    val user = auth.signInWithEmailAndPassword(email, password).await().user!!
                    user.sendEmailVerification().await()
                    auth.signOut()
                    toast("Verification email sent to $email")
                }
            }
            .show()
    }

    // ── Forgot password ─────────────────────────────────────────

    private fun forgotPassword() {
        val input = EditText(this).apply {
            hint = "Email address"
            inputType = android.text.InputType.TYPE_TEXT_VARIATION_EMAIL_ADDRESS
            setText(binding.etEmail.text)
        }
        val box = LinearLayout(this).apply { setPadding(60, 20, 60, 0); addView(input) }
        AlertDialog.Builder(this)
            .setTitle("Reset your password")
            .setMessage("Enter your account email. We'll send you a link to choose a new password.")
            .setView(box)
            .setPositiveButton("Send link") { _, _ ->
                val email = input.text.toString().trim()
                if (!Patterns.EMAIL_ADDRESS.matcher(email).matches()) { toast("Enter a valid email address"); return@setPositiveButton }
                runWithProgress {
                    try {
                        auth.sendPasswordResetEmail(email).await()
                    } catch (e: com.google.firebase.auth.FirebaseAuthInvalidUserException) {
                        // Same message either way, so nobody can test which emails have accounts
                    }
                    showDialog("Check your email",
                        "If an account exists for $email, a password reset link is on its way. " +
                        "Open it, choose a new password, then sign in here.")
                }
            }
            .setNegativeButton("Cancel", null)
            .show()
    }

    // ── Google ──────────────────────────────────────────────────

    private fun signInWithGoogle() {
        if (FirebaseSetup.usingEmulator) { emulatorGoogleDialog(); return }
        runWithProgress {
            AuthFlow.signInWithGoogle(this)
            AuthFlow.completeSignIn(this)
        }
    }

    /** Test mode only: pretend to be a Google account (the emulator can't talk to Google). */
    private fun emulatorGoogleDialog() {
        val email = EditText(this).apply { hint = "Google email (test)"; setText("test.user@gmail.com") }
        val name = EditText(this).apply { hint = "Name"; setText("Test User") }
        val box = LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL; setPadding(60, 20, 60, 0); addView(email); addView(name)
        }
        AlertDialog.Builder(this)
            .setTitle("Test Google sign-in")
            .setMessage("Test mode uses a pretend Google account.")
            .setView(box)
            .setPositiveButton("Sign in") { _, _ ->
                runWithProgress {
                    AuthFlow.signInWithGoogleOnEmulator(email.text.toString().trim(), name.text.toString().trim())
                    AuthFlow.completeSignIn(this)
                }
            }
            .setNegativeButton("Cancel", null)
            .show()
    }

    // ── Helpers ─────────────────────────────────────────────────

    private fun runWithProgress(block: suspend () -> Unit) {
        setLoading(true)
        lifecycleScope.launch {
            try {
                block()
            } catch (e: Exception) {
                AuthFlow.showError(this@LoginActivity, AuthFlow.friendly(e))
            } finally {
                setLoading(false)
            }
        }
    }

    private fun setLoading(loading: Boolean) {
        listOf(binding.btnLogin, binding.btnGoogle, binding.btnPhone).forEach { it.isEnabled = !loading }
        binding.progressBar.visibility = if (loading) View.VISIBLE else View.GONE
    }

    private fun showDialog(title: String, message: String) {
        AlertDialog.Builder(this).setTitle(title).setMessage(message).setPositiveButton("OK", null).show()
    }

    private fun toast(msg: String) = Toast.makeText(this, msg, Toast.LENGTH_LONG).show()
}
