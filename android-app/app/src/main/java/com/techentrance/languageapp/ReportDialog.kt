package com.techentrance.languageapp

import android.view.LayoutInflater
import android.widget.Toast
import androidx.appcompat.app.AlertDialog
import androidx.appcompat.app.AppCompatActivity
import androidx.lifecycle.lifecycleScope
import com.techentrance.languageapp.auth.AuthFlow
import com.techentrance.languageapp.data.ReportRequest
import com.techentrance.languageapp.data.RetrofitClient
import com.techentrance.languageapp.data.SessionManager
import com.techentrance.languageapp.databinding.DialogReportBinding
import kotlinx.coroutines.launch

/**
 * "Report this person": asks why (abuse, hate speech, spam, scam, sexual, other), takes optional details,
 * and can block them at the same time. The report goes to LangCall's admin panel.
 */
object ReportDialog {

    /** @param onSent called after the server accepted the report; blocked = they are now blocked. */
    fun show(
        activity: AppCompatActivity,
        roomId: String,
        name: String,
        onSent: (blocked: Boolean) -> Unit = {},
    ) {
        if (activity.isFinishing || activity.isDestroyed) return
        val b = DialogReportBinding.inflate(LayoutInflater.from(activity))
        b.tvReportIntro.text = "Why are you reporting $name?"
        b.cbBlock.text = "Also block $name"

        val dialog = AlertDialog.Builder(activity)
            .setTitle("Report $name")
            .setView(b.root)
            .setPositiveButton("Send report", null)   // set below, so a missing reason keeps it open
            .setNegativeButton("Cancel", null)
            .create()

        dialog.setOnShowListener {
            val send = dialog.getButton(AlertDialog.BUTTON_POSITIVE)
            send.setOnClickListener {
                val reason = when (b.rgReason.checkedRadioButtonId) {
                    R.id.rbAbuse -> "abuse"
                    R.id.rbHate -> "hate"
                    R.id.rbSpam -> "spam"
                    R.id.rbScam -> "scam"
                    R.id.rbSexual -> "sexual"
                    R.id.rbOther -> "other"
                    else -> null
                }
                if (reason == null) {
                    Toast.makeText(activity, "Choose why you are reporting $name", Toast.LENGTH_SHORT).show()
                    return@setOnClickListener
                }
                send.isEnabled = false
                val body = ReportRequest(
                    room_id = roomId,
                    reason = reason,
                    details = b.etDetails.text?.toString()?.trim()?.take(500)?.ifEmpty { null },
                    block = b.cbBlock.isChecked,
                )
                activity.lifecycleScope.launch {
                    try {
                        val resp = RetrofitClient.api.reportUser(SessionManager(activity).bearerToken, body)
                        val result = resp.body()
                        if (resp.isSuccessful && result != null) {
                            dialog.dismiss()
                            val text = if (result.blocked) "${result.message} $name is blocked." else result.message
                            Toast.makeText(activity, text, Toast.LENGTH_LONG).show()
                            onSent(result.blocked)
                        } else {
                            send.isEnabled = true
                            val msg = if (resp.code() == 429) "You've sent a lot of reports. Please try again later."
                                      else AuthFlow.parseError(resp.errorBody()?.string())
                            Toast.makeText(activity, msg, Toast.LENGTH_LONG).show()
                        }
                    } catch (_: Exception) {
                        send.isEnabled = true
                        Toast.makeText(activity, "Couldn't send the report. Check your connection and try again.",
                            Toast.LENGTH_LONG).show()
                    }
                }
            }
        }
        dialog.show()
    }
}
