package com.techentrance.languageapp

import android.app.NotificationManager
import android.content.BroadcastReceiver
import android.content.Context
import android.content.Intent
import android.content.IntentFilter
import android.os.Build
import android.os.Bundle
import android.os.Handler
import android.os.Looper
import android.view.WindowManager
import androidx.appcompat.app.AppCompatActivity
import com.techentrance.languageapp.data.SessionManager
import com.techentrance.languageapp.databinding.ActivityIncomingCallBinding

/**
 * The ringing screen, shown over the lock screen when a call comes in.
 * The call is only answered (and the microphone only turned on) when the user presses Answer.
 */
class IncomingCallActivity : AppCompatActivity() {

    private lateinit var binding: ActivityIncomingCallBinding
    private val handler = Handler(Looper.getMainLooper())
    // The caller's side times out after 45 s too. Ringing out is not declining: the caller isn't
    // told "declined", the server already told them "no answer"
    private val giveUp = Runnable { stopRinging(declined = false) }

    /** The caller hung up (or it rang out): stop showing the ringing screen. */
    private val cancelled = object : BroadcastReceiver() {
        override fun onReceive(context: Context, i: Intent) {
            val id = i.getIntExtra(CallNotificationService.EXTRA_CALL_ID, -1)
            if (id == -1 || id == intent.getIntExtra(CallNotificationService.EXTRA_CALL_ID, -1)) {
                handler.removeCallbacks(giveUp)
                finish()
            }
        }
    }

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.O_MR1) {
            setShowWhenLocked(true)
            setTurnScreenOn(true)
        } else {
            @Suppress("DEPRECATION")
            window.addFlags(WindowManager.LayoutParams.FLAG_SHOW_WHEN_LOCKED or WindowManager.LayoutParams.FLAG_TURN_SCREEN_ON)
        }
        binding = ActivityIncomingCallBinding.inflate(layoutInflater)
        setContentView(binding.root)
        supportActionBar?.hide()

        val fromName = intent.getStringExtra(CallNotificationService.EXTRA_FROM_NAME) ?: "Someone"
        val fromLang = intent.getStringExtra(CallNotificationService.EXTRA_FROM_LANG).orEmpty()
        val myLang = SessionManager(this).userLanguage ?: "hindi"
        binding.tvCallerName.text = fromName
        binding.tvCallerLanguage.text =
            if (fromLang.isEmpty()) "You will hear them in ${myLang.replaceFirstChar { it.uppercase() }}"
            else "Speaks ${fromLang.replaceFirstChar { it.uppercase() }} — you will hear ${myLang.replaceFirstChar { it.uppercase() }}"

        binding.btnAnswer.setOnClickListener { answer() }
        binding.btnDecline.setOnClickListener { stopRinging(declined = true) }
        handler.postDelayed(giveUp, 45_000)
        val filter = IntentFilter(CallNotificationService.ACTION_CALL_CANCELLED)
        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.TIRAMISU) {
            registerReceiver(cancelled, filter, RECEIVER_NOT_EXPORTED)
        } else {
            @Suppress("UnspecifiedRegisterReceiverFlag")
            registerReceiver(cancelled, filter)
        }
    }

    private fun answer() {
        handler.removeCallbacks(giveUp)
        CallNotificationService.answerIntent(this, intent)?.let { startActivity(it) }
        finish()
    }

    private fun stopRinging(declined: Boolean) {
        handler.removeCallbacks(giveUp)
        val action = if (declined) CallNotificationService.ACTION_DECLINE else CallNotificationService.ACTION_STOP_RINGTONE
        sendBroadcast(Intent(action)
            .putExtra(CallNotificationService.EXTRA_CALL_ID, intent.getIntExtra(CallNotificationService.EXTRA_CALL_ID, -1))
            .setPackage(packageName))
        getSystemService(NotificationManager::class.java).cancel(CallNotificationService.NOTIF_ID_CALL)
        finish()
    }

    override fun onDestroy() {
        handler.removeCallbacks(giveUp)
        runCatching { unregisterReceiver(cancelled) }
        super.onDestroy()
    }
}
