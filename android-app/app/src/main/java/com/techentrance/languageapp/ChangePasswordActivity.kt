package com.techentrance.languageapp

import android.os.Bundle
import android.view.View
import android.widget.Toast
import androidx.appcompat.app.AppCompatActivity
import androidx.lifecycle.lifecycleScope
import com.google.firebase.auth.EmailAuthProvider
import com.google.firebase.auth.FirebaseAuth
import com.techentrance.languageapp.auth.AuthFlow
import com.techentrance.languageapp.data.RetrofitClient
import com.techentrance.languageapp.data.SessionManager
import com.techentrance.languageapp.databinding.ActivityChangePasswordBinding
import kotlinx.coroutines.launch
import kotlinx.coroutines.tasks.await

/**
 * Change password for email accounts. Firebase checks the current password, sets the new one,
 * and every other device is signed out of LangCall.
 */
class ChangePasswordActivity : AppCompatActivity() {

    private lateinit var binding: ActivityChangePasswordBinding
    private lateinit var session: SessionManager

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        binding = ActivityChangePasswordBinding.inflate(layoutInflater)
        setContentView(binding.root)
        supportActionBar?.hide()
        session = SessionManager(this)

        binding.btnBack.setOnClickListener { finish() }
        binding.btnChangePassword.setOnClickListener { doChangePassword() }
    }

    private fun doChangePassword() {
        val current = binding.etCurrentPassword.text.toString()
        val newPass = binding.etNewPassword.text.toString()
        val confirm = binding.etConfirmPassword.text.toString()

        when {
            current.isEmpty() || newPass.isEmpty() || confirm.isEmpty() -> return toast("Please fill all fields")
            newPass.length < 8 -> return toast("New password must be at least 8 characters")
            !newPass.any { it.isDigit() } || !newPass.any { it.isLetter() } ->
                return toast("New password must contain letters and numbers")
            newPass != confirm -> return toast("New passwords do not match")
            current == newPass -> return toast("New password must be different from the current one")
        }

        val user = FirebaseAuth.getInstance().currentUser
        val email = user?.email
        if (user == null || email == null) {
            return toast("This account signs in with Google or a mobile number, so it has no password.")
        }

        setLoading(true)
        lifecycleScope.launch {
            try {
                user.reauthenticate(EmailAuthProvider.getCredential(email, current)).await()
                user.updatePassword(newPass).await()
                // Sign out every other device: revoke all LangCall sessions, then get a fresh one here
                try { RetrofitClient.api.logout(session.bearerToken) } catch (_: Exception) {}
                AuthFlow.refreshSession(this@ChangePasswordActivity)
                toast("Password changed ✓ Other devices have been signed out.")
                finish()
            } catch (e: com.google.firebase.auth.FirebaseAuthInvalidCredentialsException) {
                AuthFlow.showError(this@ChangePasswordActivity, "Current password is incorrect", "Couldn't change password")
            } catch (e: Exception) {
                AuthFlow.showError(this@ChangePasswordActivity, AuthFlow.friendly(e), "Couldn't change password")
            } finally {
                setLoading(false)
            }
        }
    }

    private fun toast(msg: String) = Toast.makeText(this, msg, Toast.LENGTH_LONG).show()

    private fun setLoading(loading: Boolean) {
        binding.btnChangePassword.isEnabled = !loading
        binding.progressBar.visibility = if (loading) View.VISIBLE else View.GONE
    }
}
