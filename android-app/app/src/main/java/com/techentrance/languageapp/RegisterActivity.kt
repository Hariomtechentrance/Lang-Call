package com.techentrance.languageapp

import android.os.Bundle
import android.util.Patterns
import android.view.View
import android.widget.Toast
import androidx.appcompat.app.AlertDialog
import androidx.appcompat.app.AppCompatActivity
import androidx.lifecycle.lifecycleScope
import com.google.firebase.auth.FirebaseAuth
import com.google.firebase.auth.UserProfileChangeRequest
import com.techentrance.languageapp.auth.AuthFlow
import com.techentrance.languageapp.data.INDIAN_LANGUAGES
import com.techentrance.languageapp.data.languageAdapter
import com.techentrance.languageapp.databinding.ActivityRegisterBinding
import kotlinx.coroutines.launch
import kotlinx.coroutines.tasks.await

/**
 * Email sign-up. Firebase creates the account and emails a verification link; the user can sign
 * in once the address is verified. Name and language are kept until that first sign-in.
 */
class RegisterActivity : AppCompatActivity() {

    private lateinit var binding: ActivityRegisterBinding

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        binding = ActivityRegisterBinding.inflate(layoutInflater)
        setContentView(binding.root)
        supportActionBar?.hide()

        binding.spinnerLanguage.adapter = languageAdapter(this)

        binding.btnRegister.setOnClickListener { doRegister() }
        binding.tvGoLogin.setOnClickListener { finish() }
    }

    private fun doRegister() {
        val name = binding.etName.text.toString().trim()
        val email = binding.etEmail.text.toString().trim()
        val password = binding.etPassword.text.toString()          // never trim passwords
        val confirm = binding.etConfirmPassword.text.toString()
        val language = INDIAN_LANGUAGES[binding.spinnerLanguage.selectedItemPosition]

        when {
            name.length < 2 -> return toast("Name must be at least 2 characters")
            !Patterns.EMAIL_ADDRESS.matcher(email).matches() -> return toast("Enter a valid email address")
            password.length < 8 -> return toast("Password must be at least 8 characters")
            !password.any { it.isDigit() } || !password.any { it.isLetter() } ->
                return toast("Password must contain letters and numbers")
            password != confirm -> return toast("Passwords do not match")
        }

        setLoading(true)
        lifecycleScope.launch {
            val auth = FirebaseAuth.getInstance()
            try {
                val user = auth.createUserWithEmailAndPassword(email, password).await().user!!
                user.updateProfile(UserProfileChangeRequest.Builder().setDisplayName(name).build()).await()
                user.sendEmailVerification().await()
                AuthFlow.savePendingProfile(this@RegisterActivity, email, name, language)
                auth.signOut()
                AlertDialog.Builder(this@RegisterActivity)
                    .setTitle("Check your email")
                    .setMessage("We sent a verification link to $email.\n\nOpen it to activate your account, then sign in.")
                    .setCancelable(false)
                    .setPositiveButton("Go to sign in") { _, _ -> finish() }
                    .show()
            } catch (e: Exception) {
                AuthFlow.showError(this@RegisterActivity, AuthFlow.friendly(e), "Couldn't create account")
            } finally {
                setLoading(false)
            }
        }
    }

    private fun toast(msg: String) = Toast.makeText(this, msg, Toast.LENGTH_LONG).show()

    private fun setLoading(loading: Boolean) {
        binding.btnRegister.isEnabled = !loading
        binding.progressBar.visibility = if (loading) View.VISIBLE else View.GONE
    }
}
