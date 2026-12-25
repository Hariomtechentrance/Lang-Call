package com.techentrance.languageapp

import android.content.Intent
import android.os.Bundle
import android.view.View
import android.widget.Toast
import androidx.appcompat.app.AppCompatActivity
import androidx.lifecycle.lifecycleScope
import com.techentrance.languageapp.auth.AuthFlow
import com.techentrance.languageapp.data.INDIAN_LANGUAGES
import com.techentrance.languageapp.data.languageAdapter
import com.techentrance.languageapp.data.RetrofitClient
import com.techentrance.languageapp.data.SessionManager
import com.techentrance.languageapp.data.UpdateProfileRequest
import com.techentrance.languageapp.databinding.ActivityCompleteProfileBinding
import kotlinx.coroutines.launch

/** First sign-in with Google or a mobile number: ask for name and preferred language. */
class CompleteProfileActivity : AppCompatActivity() {

    private lateinit var binding: ActivityCompleteProfileBinding
    private lateinit var session: SessionManager

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        binding = ActivityCompleteProfileBinding.inflate(layoutInflater)
        setContentView(binding.root)
        supportActionBar?.hide()
        session = SessionManager(this)

        session.userName?.takeIf { it != "LangCall user" }?.let { binding.etName.setText(it) }
        binding.spinnerLanguage.adapter = languageAdapter(this)
        binding.spinnerLanguage.setSelection(
            INDIAN_LANGUAGES.indexOf(session.userLanguage ?: "hindi").coerceAtLeast(0))

        binding.btnContinue.setOnClickListener { save() }
    }

    private fun save() {
        val name = binding.etName.text.toString().trim()
        if (name.length < 2) return toast("Please enter your name")
        val language = INDIAN_LANGUAGES[binding.spinnerLanguage.selectedItemPosition]

        setLoading(true)
        lifecycleScope.launch {
            try {
                val resp = RetrofitClient.api.updateProfile(
                    session.bearerToken, UpdateProfileRequest(name = name, preferred_language = language))
                val user = resp.body()
                if (!resp.isSuccessful || user == null) {
                    AuthFlow.showError(this@CompleteProfileActivity, AuthFlow.parseError(resp.errorBody()?.string()), "Couldn't save profile"); return@launch
                }
                session.saveUser(user)
                val next = if (user.phone_verified) Intent(this@CompleteProfileActivity, HomeActivity::class.java)
                           else PhoneAuthActivity.linkIntent(this@CompleteProfileActivity, firstTimeSetup = true)
                next.flags = Intent.FLAG_ACTIVITY_NEW_TASK or Intent.FLAG_ACTIVITY_CLEAR_TASK
                startActivity(next)
            } catch (_: Exception) {
                AuthFlow.showError(this@CompleteProfileActivity, "Cannot reach the LangCall server. Check your internet connection.", "Couldn't save profile")
            } finally {
                setLoading(false)
            }
        }
    }

    private fun setLoading(loading: Boolean) {
        binding.btnContinue.isEnabled = !loading
        binding.progressBar.visibility = if (loading) View.VISIBLE else View.GONE
    }

    private fun toast(msg: String) = Toast.makeText(this, msg, Toast.LENGTH_LONG).show()
}
