package com.techentrance.languageapp

import android.os.Bundle
import android.view.View
import android.widget.ArrayAdapter
import android.widget.LinearLayout
import android.widget.TextView
import android.widget.Toast
import androidx.appcompat.app.AlertDialog
import androidx.appcompat.app.AppCompatActivity
import androidx.lifecycle.lifecycleScope
import com.techentrance.languageapp.auth.AuthFlow
import com.techentrance.languageapp.data.GrievanceRequest
import com.techentrance.languageapp.data.GrievanceView
import com.techentrance.languageapp.data.RetrofitClient
import com.techentrance.languageapp.data.SessionManager
import com.techentrance.languageapp.databinding.ActivityGrievanceBinding
import kotlinx.coroutines.launch

/**
 * Help & complaints: who LangCall's Grievance Officer is, a complaint form, and the answers.
 * Complaints go to the admin panel's Complaints page with a deadline set by law
 * (backend/legal.py). People who aren't signed in use the same form on the website (/grievance).
 */
class GrievanceActivity : AppCompatActivity() {

    private lateinit var binding: ActivityGrievanceBinding
    private lateinit var session: SessionManager

    /** key to label. Replaced by the server's list (GET /legal); the same keys as backend/legal.py. */
    private var categories = listOf(
        "content" to "Abuse, threats or unlawful content on a call",
        "intimate" to "Sexual content or impersonation involving me",
        "privacy" to "My personal data (access, correction, deletion, consent)",
        "deletion" to "Delete my account",
        "payment" to "Minutes, payment or refund",
        "account" to "Sign-in or account problem",
        "other" to "Something else",
    )

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        binding = ActivityGrievanceBinding.inflate(layoutInflater)
        setContentView(binding.root)
        supportActionBar?.hide()
        session = SessionManager(this)

        binding.btnBack.setOnClickListener { finish() }
        binding.btnSubmit.setOnClickListener { submit() }
        binding.etName.setText(session.userName.orEmpty())
        binding.etContact.setText(session.userEmail ?: session.userPhone.orEmpty())
        binding.tvOfficer.text = "Loading…"
        showCategories()
        loadLegal()
        loadMine()
    }

    private fun showCategories() {
        val selected = categories.getOrNull(binding.spCategory.selectedItemPosition)?.first
        binding.spCategory.adapter = ArrayAdapter(this, android.R.layout.simple_spinner_dropdown_item,
            categories.map { it.second })
        categories.indexOfFirst { it.first == selected }.takeIf { it >= 0 }?.let { binding.spCategory.setSelection(it) }
    }

    private fun loadLegal() {
        lifecycleScope.launch {
            try {
                val legal = RetrofitClient.api.getLegal().body() ?: return@launch
                if (legal.grievance_categories.isNotEmpty()) {
                    categories = legal.grievance_categories.toList()
                    showCategories()
                }
                val officer = legal.grievance_officer
                binding.tvOfficer.text = listOfNotNull(
                    officer?.name?.let { "$it, ${officer.title ?: "Grievance Officer"}" },
                    legal.company,
                    officer?.email?.let { "Email: $it" },
                    "Or use the form below.",
                ).joinToString("\n")
            } catch (_: Exception) {
                binding.tvOfficer.text = "Use the form below. Our answer comes to the email or number you give."
            }
        }
    }

    private fun loadMine() {
        if (!session.isLoggedIn) return
        lifecycleScope.launch {
            try {
                val resp = RetrofitClient.api.myGrievances(session.bearerToken)
                val list = resp.body()?.grievances ?: return@launch
                binding.llTickets.removeAllViews()
                binding.tvNoTickets.visibility = if (list.isEmpty()) View.VISIBLE else View.GONE
                list.forEach { binding.llTickets.addView(ticketView(it)) }
            } catch (_: Exception) {}
        }
    }

    private fun ticketView(g: GrievanceView): View = LinearLayout(this).apply {
        orientation = LinearLayout.VERTICAL
        setPadding(0, dp(12), 0, dp(4))
        addView(text("${g.ticket}  ·  ${g.status_label}", 14f, 0xFF111827.toInt(), bold = true))
        addView(text(g.category_label, 13f, 0xFF374151.toInt()))
        val dates = buildList {
            g.created_at?.let { add("Sent ${it.take(10)}") }
            if (g.status == "open" || g.status == "in_progress") g.due_at?.let { add("answer due by ${it.take(10)}") }
            g.resolved_at?.let { add("closed ${it.take(10)}") }
        }
        if (dates.isNotEmpty()) addView(text(dates.joinToString(" · "), 12f, 0xFF757575.toInt()))
        g.response?.takeIf { it.isNotBlank() }?.let { addView(text("Our answer: $it", 13f, 0xFF111827.toInt())) }
    }

    private fun text(value: String, size: Float, color: Int, bold: Boolean = false) = TextView(this).apply {
        text = value
        textSize = size
        setTextColor(color)
        setTextIsSelectable(true)
        if (bold) setTypeface(typeface, android.graphics.Typeface.BOLD)
        setPadding(0, dp(2), 0, 0)
    }

    private fun submit() {
        val name = binding.etName.text?.toString()?.trim().orEmpty()
        val contact = binding.etContact.text?.toString()?.trim().orEmpty()
        val description = binding.etDescription.text?.toString()?.trim().orEmpty()
        val category = categories.getOrNull(binding.spCategory.selectedItemPosition)?.first ?: "other"
        when {
            name.length < 2 -> { binding.etName.error = "Enter your name"; return }
            contact.isEmpty() -> { binding.etContact.error = "Enter an email or mobile number for our answer"; return }
            description.length < 10 -> { binding.etDescription.error = "Tell us a little more (at least 10 characters)"; return }
        }
        val isEmail = "@" in contact
        setBusy(true)
        lifecycleScope.launch {
            try {
                val token = if (session.isLoggedIn) session.bearerToken else null
                val resp = RetrofitClient.api.fileGrievance(token, GrievanceRequest(
                    name = name,
                    email = contact.takeIf { isEmail },
                    phone = contact.takeUnless { isEmail },
                    category = category,
                    description = description,
                ))
                val filed = resp.body()
                when {
                    resp.isSuccessful && filed != null -> {
                        binding.etDescription.setText("")
                        AlertDialog.Builder(this@GrievanceActivity)
                            .setTitle("Complaint sent")
                            .setMessage(filed.message ?: "Your ticket number is ${filed.ticket}.")
                            .setPositiveButton("OK", null)
                            .show()
                        loadMine()
                    }
                    resp.code() == 429 -> toast("You've sent several complaints already. Please try again in an hour, or email us.")
                    else -> toast(AuthFlow.parseError(resp.errorBody()?.string()))
                }
            } catch (_: Exception) {
                toast("Can't reach LangCall. Check your internet connection and try again.")
            } finally {
                setBusy(false)
            }
        }
    }

    private fun setBusy(busy: Boolean) {
        binding.btnSubmit.isEnabled = !busy
        binding.progress.visibility = if (busy) View.VISIBLE else View.GONE
    }

    private fun toast(msg: String) = Toast.makeText(this, msg, Toast.LENGTH_LONG).show()

    private fun dp(v: Int) = (v * resources.displayMetrics.density).toInt()
}
