package com.techentrance.languageapp

import android.app.NotificationManager
import android.content.Intent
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
    private val giveUp = Runnable { decline() }   // the caller's side times out after 45 s too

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
        binding.btnDecline.setOnClickListener { decline() }
        handler.postDelayed(giveUp, 45_000)
    }

    private fun answer() {
        handler.removeCallbacks(giveUp)
        CallNotificationService.answerIntent(this, intent)?.let { startActivity(it) }
        finish()
    }

    private fun decline() {
        handler.removeCallbacks(giveUp)
        sendBroadcast(Intent(CallNotificationService.ACTION_DECLINE).setPackage(packageName))
        getSystemService(NotificationManager::class.java).cancel(CallNotificationService.NOTIF_ID_CALL)
        finish()
    }

    override fun onDestroy() {
        handler.removeCallbacks(giveUp)
        super.onDestroy()
    }
}
