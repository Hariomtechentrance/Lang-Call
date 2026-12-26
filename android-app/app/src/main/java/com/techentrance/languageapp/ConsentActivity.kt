package com.techentrance.languageapp

import android.app.Activity
import android.content.Intent
import android.os.Bundle
import android.view.View
import android.widget.TextView
import android.widget.Toast
import androidx.activity.OnBackPressedCallback
import androidx.appcompat.app.AlertDialog
import androidx.appcompat.app.AppCompatActivity
import androidx.lifecycle.lifecycleScope
import com.google.android.material.chip.Chip
import com.techentrance.languageapp.auth.AuthFlow
import com.techentrance.languageapp.data.ConsentRequest
import com.techentrance.languageapp.data.NOTICE_LANGUAGE_FOR
import com.techentrance.languageapp.data.NoticeResponse
import com.techentrance.languageapp.data.RetrofitClient
import com.techentrance.languageapp.data.SessionManager
import com.techentrance.languageapp.databinding.ActivityConsentBinding
import kotlinx.coroutines.launch

/**
 * The privacy notice and the Terms of Use, accepted before the first call (DPDP Act 2023 and
 * Rules 2025: a clear notice, in English or an Indian language, and consent given by a clear
 * action; LangCall is 18+ only). Calls are refused by the server until this is accepted.
 *
 * Also shown once a year as a reminder of the rules (IT Rules 2021, rule 3(1)(c)), and again
 * whenever the Terms or Privacy Policy change (the server's version moves on).
 */
class ConsentActivity : AppCompatActivity() {

    companion object {
        private const val EXTRA_REMINDER = "reminder"

        @Volatile private var showing = false

        /** @param reminder accepted before: this is the yearly reminder, and "Not now" just closes it. */
        fun open(activity: Activity, reminder: Boolean) {
            if (showing) return
            showing = true
            activity.startActivity(Intent(activity, ConsentActivity::class.java).putExtra(EXTRA_REMINDER, reminder))
        }
    }

    private lateinit var binding: ActivityConsentBinding
    private lateinit var session: SessionManager
    private var notice: NoticeResponse? = null
    private var lang = "en"
    private val reminder by lazy { intent.getBooleanExtra(EXTRA_REMINDER, false) }

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        showing = true
        binding = ActivityConsentBinding.inflate(layoutInflater)
        setContentView(binding.root)
        supportActionBar?.hide()
        session = SessionManager(this)
        lang = NOTICE_LANGUAGE_FOR[session.userLanguage] ?: "en"

        // Without accepting, LangCall can't be used: Back closes the app (the reminder just closes)
        onBackPressedDispatcher.addCallback(this, object : OnBackPressedCallback(true) {
            override fun handleOnBackPressed() {
                if (reminder) finish() else finishAffinity()
            }
        })

        binding.cbAge.setOnCheckedChangeListener { _, _ -> updateAgree() }
        binding.cbTerms.setOnCheckedChangeListener { _, _ -> updateAgree() }
        binding.btnAgree.setOnClickListener { accept() }
        binding.btnDecline.setOnClickListener { decline() }
        binding.btnTerms.setOnClickListener { WebPages.open(this, WebPages.TERMS) }
        binding.btnPrivacy.setOnClickListener { WebPages.open(this, WebPages.PRIVACY) }
        binding.btnRetry.setOnClickListener { load(lang) }
        load(lang)
    }

    override fun onDestroy() {
        showing = false
        super.onDestroy()
    }

    private fun load(language: String) {
        binding.progress.visibility = View.VISIBLE
        binding.tvError.visibility = View.GONE
        binding.btnRetry.visibility = View.GONE
        lifecycleScope.launch {
            try {
                val resp = RetrofitClient.api.getNotice(language)
                val body = resp.body()
                if (resp.isSuccessful && body != null) show(body)
                else showError("Couldn't load the Terms. Please try again.")
            } catch (_: Exception) {
                showError("Can't reach LangCall. Check your internet connection and try again.")
            } finally {
                binding.progress.visibility = View.GONE
            }
        }
    }

    private fun showError(msg: String) {
        binding.tvError.text = msg
        binding.tvError.visibility = View.VISIBLE
        binding.btnRetry.visibility = View.VISIBLE
        selectChip(lang)   // a failed switch keeps the language shown
    }

    private fun show(n: NoticeResponse) {
        notice = n
        lang = n.language
        if (reminder) {
            binding.tvReminderTitle.text = n.reminder_title
            binding.tvReminderTitle.visibility = View.VISIBLE
            binding.tvReminderIntro.text = n.reminder_intro
            binding.tvReminderIntro.visibility = View.VISIBLE
        }
        binding.tvTitle.text = n.title
        binding.tvIntro.text = n.intro
        binding.llPoints.removeAllViews()
        for (point in n.points) {
            binding.llPoints.addView(TextView(this).apply {
                text = "•  $point"
                textSize = 14f
                setTextColor(0xFF374151.toInt())
                setPadding(0, dp(6), 0, 0)
            })
        }
        binding.tvRights.text = n.rights
        binding.tvAge.text = n.age
        binding.btnTerms.text = n.terms
        binding.btnPrivacy.text = n.privacy
        binding.cbAge.text = n.check_age
        binding.cbTerms.text = n.check_terms
        binding.btnAgree.text = n.agree
        binding.btnDecline.text = n.decline
        if (binding.chipLanguages.childCount == 0) {
            for ((code, label) in n.languages) {
                binding.chipLanguages.addView(Chip(this).apply {
                    id = View.generateViewId()
                    tag = code
                    text = label
                    isCheckable = true
                    setOnClickListener { if (code != lang) load(code) else selectChip(code) }
                })
            }
        }
        selectChip(n.language)
        updateAgree()
    }

    private fun selectChip(code: String) {
        for (i in 0 until binding.chipLanguages.childCount) {
            val chip = binding.chipLanguages.getChildAt(i) as Chip
            chip.isChecked = chip.tag == code
        }
    }

    private fun updateAgree() {
        binding.btnAgree.isEnabled = notice != null && binding.cbAge.isChecked && binding.cbTerms.isChecked
    }

    private fun accept() {
        val n = notice ?: return
        binding.btnAgree.isEnabled = false
        binding.progress.visibility = View.VISIBLE
        lifecycleScope.launch {
            try {
                val resp = RetrofitClient.api.giveConsent(session.bearerToken,
                    ConsentRequest(version = n.version, age_confirmed = binding.cbAge.isChecked, language = n.language))
                val user = resp.body()
                when {
                    resp.isSuccessful && user != null -> {
                        session.saveUser(user)
                        finish()
                    }
                    resp.code() == 409 -> {   // the Terms changed while this was open: show the new ones
                        toast(AuthFlow.parseError(resp.errorBody()?.string()))
                        binding.cbTerms.isChecked = false
                        load(lang)
                    }
                    else -> toast(AuthFlow.parseError(resp.errorBody()?.string()))
                }
            } catch (_: Exception) {
                toast("Can't reach LangCall. Check your internet connection and try again.")
            } finally {
                binding.progress.visibility = View.GONE
                updateAgree()
            }
        }
    }

    private fun decline() {
        if (reminder) { finish(); return }
        AlertDialog.Builder(this)
            .setTitle("LangCall needs your agreement")
            .setMessage("To make and answer calls, please accept the Terms of Use and Privacy Policy. " +
                "If you don't want to, you can sign out now and come back any time, or delete your account.")
            .setPositiveButton("Sign out") { _, _ ->
                lifecycleScope.launch {
                    runCatching { stopService(Intent(this@ConsentActivity, CallNotificationService::class.java)) }
                    AuthFlow.signOut(this@ConsentActivity)
                    AuthFlow.goToLogin(this@ConsentActivity, "You're signed out. Sign in again whenever you want to use LangCall.")
                }
            }
            .setNeutralButton("Delete account") { _, _ -> WebPages.open(this, WebPages.DELETE_ACCOUNT) }
            .setNegativeButton("Go back", null)
            .show()
    }

    private fun toast(msg: String) = Toast.makeText(this, msg, Toast.LENGTH_LONG).show()

    private fun dp(v: Int) = (v * resources.displayMetrics.density).toInt()
}
