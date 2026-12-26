package com.techentrance.languageapp

import android.Manifest
import android.content.Intent
import android.content.pm.PackageManager
import android.graphics.Color
import android.media.AudioAttributes
import android.media.AudioFocusRequest
import android.media.AudioManager
import android.os.Build
import android.os.Bundle
import android.os.Handler
import android.os.Looper
import android.os.PowerManager
import android.os.SystemClock
import android.view.View
import android.widget.Toast
import androidx.activity.OnBackPressedCallback
import androidx.activity.result.contract.ActivityResultContracts
import androidx.appcompat.app.AlertDialog
import androidx.appcompat.app.AppCompatActivity
import androidx.core.content.ContextCompat
import androidx.lifecycle.lifecycleScope
import com.techentrance.languageapp.data.CallRecordRequest
import com.techentrance.languageapp.data.RetrofitClient
import com.techentrance.languageapp.data.SessionManager
import com.techentrance.languageapp.data.minutesLeftText
import com.techentrance.languageapp.databinding.ActivityCallBinding
import com.techentrance.languageapp.db.AppDatabase
import com.techentrance.languageapp.db.TranscriptEntity
import kotlinx.coroutines.launch

class CallActivity : AppCompatActivity() {

    companion object {
        const val EXTRA_ROOM_ID = "room_id"
        const val EXTRA_LANGUAGE = "language"
        const val EXTRA_CALLEE_NAME = "callee_name"
        const val EXTRA_CALLEE_ID = "callee_id"
        const val EXTRA_CALLEE_LANGUAGE = "callee_language"
        const val EXTRA_CALL_ID = "call_id"
    }

    private lateinit var binding: ActivityCallBinding
    private lateinit var session: SessionManager
    private lateinit var wsManager: WebSocketManager
    private lateinit var audioStreamer: AudioStreamer
    private lateinit var audioPlayer: AudioPlayer
    private lateinit var audioManager: AudioManager

    private lateinit var roomId: String
    private lateinit var language: String
    private var calleeName: String = "Other person"
    private var calleeId: Int = -1
    private var calleeLanguage: String = ""
    private var callId: Int = -1
    private var callActive = false
    private var muted = false
    private var speakerOn = false
    private var callStatus = "timeout"   // updated to "completed" when both connect
    private var bothConnected = false
    private var outOfMinutes = false     // this phone's minutes ran out: offer more after the call

    // While a translation plays, the mic sends silence instead of sound: otherwise the phone
    // would hear its own speaker and translate that back to the other person (an echo loop).
    // Read from the recording thread, hence @Volatile.
    @Volatile private var playingTranslation = false
    @Volatile private var micQuietUntil = 0L        // a short tail after playback, for room echo
    private val ECHO_TAIL_MS = 400L
    private val peerSpeakingTimeout = Runnable { showIdleStatus() }

    // WakeLock — keeps CPU alive so mic recording doesn't stop when screen turns off
    private var wakeLock: PowerManager.WakeLock? = null

    // Audio focus
    private var audioFocusRequest: AudioFocusRequest? = null
    private val audioFocusListener = AudioManager.OnAudioFocusChangeListener { focusChange ->
        when (focusChange) {
            AudioManager.AUDIOFOCUS_LOSS,
            AudioManager.AUDIOFOCUS_LOSS_TRANSIENT -> {
                // Phone call came in — mute ourselves
                if (!muted) toggleMute()
            }
            AudioManager.AUDIOFOCUS_GAIN -> {
                // Focus returned — unmute if we auto-muted
                if (muted) toggleMute()
            }
        }
    }

    // Timer
    private val timerHandler = Handler(Looper.getMainLooper())
    private var callStartTime = 0L
    private var timerRunnable: Runnable? = null

    // Speaking animation
    private val dotsHandler = Handler(Looper.getMainLooper())
    private var dotsRunnable: Runnable? = null
    private val dotFrames = arrayOf("●○○", "●●○", "●●●", "○●●", "○○●")
    private var dotFrame = 0

    private val micPermission = registerForActivityResult(
        ActivityResultContracts.RequestPermission()
    ) { granted ->
        if (granted) beginStreaming()
        else Toast.makeText(this, "Microphone permission required", Toast.LENGTH_LONG).show()
    }

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        binding = ActivityCallBinding.inflate(layoutInflater)
        setContentView(binding.root)
        supportActionBar?.hide()

        session = SessionManager(this)
        // Answering from the notification's button leaves it ringing on screen otherwise
        CallAlerts.stopRinging(this)
        audioManager = getSystemService(AUDIO_SERVICE) as AudioManager

        roomId = intent.getStringExtra(EXTRA_ROOM_ID) ?: "room1"
        language = intent.getStringExtra(EXTRA_LANGUAGE) ?: session.userLanguage ?: "hindi"
        calleeName = intent.getStringExtra(EXTRA_CALLEE_NAME) ?: "Other person"
        calleeId = intent.getIntExtra(EXTRA_CALLEE_ID, -1)
        calleeLanguage = intent.getStringExtra(EXTRA_CALLEE_LANGUAGE) ?: ""
        callId = intent.getIntExtra(EXTRA_CALL_ID, -1)

        binding.tvRoomId.text = calleeName
        binding.tvCalleeName.text = calleeName
        binding.tvYourLanguage.text = language.replaceFirstChar { it.uppercase() }
        binding.tvTheirLanguage.text = calleeLanguage.ifEmpty { "?" }.replaceFirstChar { it.uppercase() }

        acquireWakeLock()
        requestAudioFocus()

        volumeControlStream = AudioManager.STREAM_VOICE_CALL   // volume keys set the call volume
        audioPlayer = AudioPlayer(cacheDir) { playing -> onTranslationPlaying(playing) }
        audioStreamer = AudioStreamer { chunk ->
            if (!callActive || muted) return@AudioStreamer
            val listening = playingTranslation || SystemClock.elapsedRealtime() < micQuietUntil
            // Silence (not nothing) keeps the server's sentence timing right
            wsManager.sendAudio(if (listening) ByteArray(chunk.size) else chunk)
        }

        if (callId != -1) {
            lifecycleScope.launch {
                val gone = try {
                    RetrofitClient.api.answerCall(session.bearerToken, callId).code() == 410
                } catch (_: Exception) { false }
                // 410 = the caller hung up (or it rang out) before this phone answered
                if (gone && !isFinishing) {
                    setStatus("$calleeName already hung up", connected = false)
                    Toast.makeText(this@CallActivity, "$calleeName already hung up", Toast.LENGTH_LONG).show()
                    Handler(Looper.getMainLooper()).postDelayed({ if (!isFinishing) endCall() }, 2000)
                }
            }
        }

        setupWebSocket()
        // Back must not hang up silently (an edge swipe is easy to do by accident mid-call)
        onBackPressedDispatcher.addCallback(this, object : OnBackPressedCallback(true) {
            override fun handleOnBackPressed() {
                AlertDialog.Builder(this@CallActivity)
                    .setMessage("End this call?")
                    .setPositiveButton("End call") { _, _ -> endCall() }
                    .setNegativeButton("Stay", null)
                    .show()
            }
        })
        binding.btnEndCall.setOnClickListener { endCall() }
        // Report the other person; if they're blocked too, the call ends right away
        binding.btnReport.setOnClickListener {
            ReportDialog.show(this, roomId, calleeName) { blocked -> if (blocked) endCall() }
        }
        binding.btnEndCall2.setOnClickListener { endCall() }
        binding.btnMute.setOnClickListener { toggleMute() }
        binding.btnSpeaker.setOnClickListener { toggleSpeaker() }
    }

    // ── WakeLock ─────────────────────────────────────────────────────────────

    private fun acquireWakeLock() {
        val pm = getSystemService(POWER_SERVICE) as PowerManager
        wakeLock = pm.newWakeLock(
            PowerManager.PARTIAL_WAKE_LOCK,
            "LangCall::CallWakeLock"
        ).apply { acquire(60 * 60 * 1000L) }   // max 1 hour
    }

    // ── Audio Focus ──────────────────────────────────────────────────────────

    private fun requestAudioFocus() {
        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.O) {
            val attrs = AudioAttributes.Builder()
                .setUsage(AudioAttributes.USAGE_VOICE_COMMUNICATION)
                .setContentType(AudioAttributes.CONTENT_TYPE_SPEECH)
                .build()
            audioFocusRequest = AudioFocusRequest.Builder(AudioManager.AUDIOFOCUS_GAIN)
                .setAudioAttributes(attrs)
                .setOnAudioFocusChangeListener(audioFocusListener)
                .build()
            audioManager.requestAudioFocus(audioFocusRequest!!)
        } else {
            @Suppress("DEPRECATION")
            audioManager.requestAudioFocus(
                audioFocusListener,
                AudioManager.STREAM_VOICE_CALL,
                AudioManager.AUDIOFOCUS_GAIN
            )
        }
        audioManager.mode = AudioManager.MODE_IN_COMMUNICATION
    }

    private fun releaseAudioFocus() {
        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.O) {
            audioFocusRequest?.let { audioManager.abandonAudioFocusRequest(it) }
        } else {
            @Suppress("DEPRECATION")
            audioManager.abandonAudioFocus(audioFocusListener)
        }
        audioManager.mode = AudioManager.MODE_NORMAL
    }

    // ── WebSocket ────────────────────────────────────────────────────────────

    private fun setupWebSocket() {
        wsManager = WebSocketManager(
            onAudioReceived = { bytes ->
                runOnUiThread {
                    audioPlayer.enqueueMp3(bytes)
                    showSpeakingAnimation()
                }
            },
            onPeerSpeaking = {
                runOnUiThread {
                    setStatus("🗣 $calleeName is speaking…", connected = true)
                    showSpeakingAnimation()
                    // If their sentence turns out to be noise, nothing arrives: don't stay stuck
                    timerHandler.removeCallbacks(peerSpeakingTimeout)
                    timerHandler.postDelayed(peerSpeakingTimeout, 15_000)
                }
            },
            onYouSaid = { original, translated ->
                runOnUiThread {
                    binding.tvYouSaid.text = when {
                        original.isEmpty() -> "🤷 Didn't catch that — please say it again, a little slower"
                        translated.isEmpty() -> "“$original”\n→ ⚠ couldn't translate this one"
                        else -> "“$original”\n→ $translated"
                    }
                    if (original.isNotEmpty()) saveTranscriptLine(original, translated, speakerSlot = "me")
                }
            },
            onPeerLeft = {
                runOnUiThread {
                    if (isFinishing) return@runOnUiThread
                    bothConnected = false
                    setStatus("$calleeName ended the call", connected = false)
                    Toast.makeText(this, "$calleeName ended the call", Toast.LENGTH_SHORT).show()
                    // A moment to read the last translation, then close (endCall saves the record)
                    Handler(Looper.getMainLooper()).postDelayed({ if (!isFinishing) endCall() }, 2500)
                }
            },
            onCallEnded = { msg, reason ->
                runOnUiThread {
                    if (isFinishing) return@runOnUiThread
                    bothConnected = false
                    // Only the caller pays, and only this phone placed the call when it has no call id
                    outOfMinutes = reason == "out_of_minutes" && callId == -1
                    setStatus(msg, connected = false)
                    Toast.makeText(this, msg, Toast.LENGTH_LONG).show()
                    Handler(Looper.getMainLooper()).postDelayed({ if (!isFinishing) endCall() }, 2500)
                }
            },
            onMinutes = { secondsLeft, warning ->
                runOnUiThread {
                    binding.tvMinutesLeft.visibility = View.VISIBLE
                    binding.tvMinutesLeft.text = "⏱ ${minutesLeftText(secondsLeft)} left"
                    if (secondsLeft <= 60) binding.tvMinutesLeft.setTextColor(Color.parseColor("#FFFFB74D"))
                    warning?.let { Toast.makeText(this, it, Toast.LENGTH_LONG).show() }
                }
            },
            onCaption = { original, translated ->
                runOnUiThread {
                    // The words arrive a moment before the voice: show them at once (saved with the voice)
                    timerHandler.removeCallbacks(peerSpeakingTimeout)
                    if (original.isNotEmpty()) {
                        binding.tvOriginal.text = original
                        binding.tvTranslated.text = translated
                    }
                }
            },
            onCallDeclined = { msg ->
                runOnUiThread {
                    if (isFinishing) return@runOnUiThread
                    callStatus = "declined"
                    setStatus(msg, connected = false)
                    Toast.makeText(this, msg, Toast.LENGTH_LONG).show()
                    Handler(Looper.getMainLooper()).postDelayed({ if (!isFinishing) endCall() }, 2500)
                }
            },
            onTranscriptReceived = { original, translated ->
                runOnUiThread {
                    timerHandler.removeCallbacks(peerSpeakingTimeout)
                    if (audioPlayer.isPlaying) showPlayingStatus() else showIdleStatus()
                    if (original.isNotEmpty()) {
                        binding.tvOriginal.text = original
                        // Empty translation = the server couldn't translate this sentence
                        binding.tvTranslated.text = translated.ifEmpty { "⚠ Translation unavailable for this sentence" }
                        saveTranscriptLine(original, translated)
                    }
                }
            },
            onConnected = { slot ->
                runOnUiThread {
                    if (slot == "user_b") bothConnected = true   // joining second: the caller is already there
                    val waiting = if (slot == "user_a") "Ringing… waiting for $calleeName" else "Connected — speak now"
                    setStatus(waiting, connected = true)
                    binding.tvLive.visibility = View.VISIBLE
                    if (slot == "user_b") { startTimer(); binding.tvCallTimer.visibility = View.VISIBLE }
                    requestMicAndStream()
                }
            },
            onBothConnected = {
                runOnUiThread {
                    callStatus = "completed"
                    bothConnected = true
                    startTimer()
                    binding.tvCallTimer.visibility = View.VISIBLE
                    showIdleStatus()
                }
            },
            onCallTimeout = {
                runOnUiThread {
                    callStatus = "timeout"
                    setStatus("No answer — call timed out", connected = false)
                    Toast.makeText(this, "$calleeName didn't answer", Toast.LENGTH_LONG).show()
                    Handler(Looper.getMainLooper()).postDelayed({ endCall() }, 2000)
                }
            },
            onReconnecting = { attempt ->
                runOnUiThread {
                    binding.tvReconnecting.visibility = View.VISIBLE
                    setStatus("Reconnecting… (attempt $attempt)", connected = false)
                }
            },
            onReconnected = {
                runOnUiThread {
                    binding.tvReconnecting.visibility = View.GONE
                    setStatus("Reconnected ✓", connected = true)
                }
            },
            onError = { msg ->
                runOnUiThread {
                    binding.tvReconnecting.visibility = View.GONE
                    setStatus("Disconnected: $msg", connected = false)
                }
            },
        )

        setStatus("Connecting…", connected = false)
        wsManager.connect(
            wsBaseUrl = RetrofitClient.WS_BASE_URL,
            roomId = roomId,
            language = language,
            token = session.token ?: "",
        )
    }

    private fun requestMicAndStream() {
        if (ContextCompat.checkSelfPermission(this, Manifest.permission.RECORD_AUDIO)
            == PackageManager.PERMISSION_GRANTED
        ) beginStreaming()
        else micPermission.launch(Manifest.permission.RECORD_AUDIO)
    }

    private fun beginStreaming() {
        audioStreamer.startStreaming()
        callActive = true
    }

    // ── Turn-taking ──────────────────────────────────────────────────────────

    private fun onTranslationPlaying(playing: Boolean) {
        playingTranslation = playing
        if (playing) {
            timerHandler.removeCallbacks(peerSpeakingTimeout)
            showPlayingStatus()
            binding.tvMicIcon.text = "👂"
        } else {
            micQuietUntil = SystemClock.elapsedRealtime() + ECHO_TAIL_MS
            binding.tvMicIcon.text = if (muted) "🔇" else "🎤"
            showIdleStatus()
        }
    }

    private fun showPlayingStatus() {
        setStatus("🔊 $calleeName, in ${language.replaceFirstChar { it.uppercase() }}… (listening)", connected = true)
    }

    private fun showIdleStatus() {
        if (!bothConnected) return
        setStatus("Your turn — speak in ${language.replaceFirstChar { it.uppercase() }}, then pause", connected = true)
    }

    // ── Mute ────────────────────────────────────────────────────────────────

    fun toggleMute() {
        muted = !muted
        binding.btnMute.text = if (muted) "🔇 Unmute" else "🎤 Mute"
        binding.btnMute.setBackgroundColor(
            if (muted) Color.parseColor("#FFF44336") else Color.parseColor("#FF6200EE")
        )
        binding.tvMicIcon.text = if (muted) "🔇" else "🎤"
    }

    // ── Speaker ──────────────────────────────────────────────────────────────

    private fun toggleSpeaker() {
        speakerOn = !speakerOn
        audioManager.isSpeakerphoneOn = speakerOn
        binding.btnSpeaker.text = if (speakerOn) "🔊 Speaker ON" else "🔈 Speaker"
        binding.btnSpeaker.setBackgroundColor(
            if (speakerOn) Color.parseColor("#FF4CAF50") else Color.parseColor("#FF6200EE")
        )
    }

    // ── Timer ────────────────────────────────────────────────────────────────

    private fun startTimer() {
        if (callStartTime != 0L) return
        callStartTime = System.currentTimeMillis()
        val r = object : Runnable {
            override fun run() {
                val e = (System.currentTimeMillis() - callStartTime) / 1000
                binding.tvCallTimer.text = "%02d:%02d".format(e / 60, e % 60)
                timerHandler.postDelayed(this, 1000)
            }
        }
        timerRunnable = r
        timerHandler.post(r)
    }

    private fun stopTimer(): Int {
        timerRunnable?.let { timerHandler.removeCallbacks(it) }
        timerRunnable = null
        return if (callStartTime != 0L) ((System.currentTimeMillis() - callStartTime) / 1000).toInt() else 0
    }

    // ── Speaking animation ───────────────────────────────────────────────────

    private fun showSpeakingAnimation() {
        binding.tvSpeakingDots.visibility = View.VISIBLE
        dotsRunnable?.let { dotsHandler.removeCallbacks(it) }
        val r = object : Runnable {
            override fun run() {
                binding.tvSpeakingDots.text = dotFrames[dotFrame++ % dotFrames.size]
                dotsHandler.postDelayed(this, 200)
            }
        }
        dotsRunnable = r
        dotsHandler.post(r)
        dotsHandler.postDelayed({
            dotsRunnable?.let { dotsHandler.removeCallbacks(it) }
            binding.tvSpeakingDots.visibility = View.GONE
        }, 3000)
    }

    // ── Transcript saving ────────────────────────────────────────────────────

    private fun saveTranscriptLine(original: String, translated: String, speakerSlot: String = "them") {
        lifecycleScope.launch {
            try {
                val db = AppDatabase.get(this@CallActivity)
                db.transcriptDao().insert(
                    TranscriptEntity(
                        roomId = roomId,
                        otherPersonName = calleeName,
                        originalText = original,
                        translatedText = translated,
                        speakerSlot = speakerSlot,
                    )
                )
            } catch (_: Exception) {}
        }
    }

    // ── End call ─────────────────────────────────────────────────────────────

    private fun endCall() {
        if (!callActive && callStartTime == 0L && callStatus == "timeout") {
            cleanup(); finish(); return
        }
        callActive = false
        timerHandler.removeCallbacks(peerSpeakingTimeout)
        val durationSeconds = stopTimer()
        dotsRunnable?.let { dotsHandler.removeCallbacks(it) }
        audioStreamer.stopStreaming()
        wsManager.disconnect()
        audioPlayer.release()
        saveCallRecord(durationSeconds)
        cleanup()
        if (outOfMinutes) {
            startActivity(Intent(this, WalletActivity::class.java)
                .putExtra(WalletActivity.EXTRA_REASON, "Your minutes ran out during that call. Buy more to keep calling."))
        }
        finish()
    }

    private fun cleanup() {
        wakeLock?.let { if (it.isHeld) it.release() }
        wakeLock = null
        releaseAudioFocus()
        audioManager.isSpeakerphoneOn = false
    }

    private fun saveCallRecord(durationSeconds: Int) {
        val myId = session.userId ?: return
        val myName = session.userName ?: return
        if (calleeId == -1) return
        lifecycleScope.launch {
            try {
                RetrofitClient.api.saveCallRecord(
                    session.bearerToken,
                    CallRecordRequest(
                        room_id = roomId,
                        caller_id = myId,
                        callee_id = calleeId,
                        caller_name = myName,
                        callee_name = calleeName,
                        caller_language = language,
                        callee_language = calleeLanguage,
                        duration_seconds = durationSeconds,
                        status = callStatus,
                    )
                )
            } catch (_: Exception) {}
        }
    }

    // ── Status ───────────────────────────────────────────────────────────────

    private fun setStatus(msg: String, connected: Boolean) {
        binding.tvStatus.text = msg
        binding.statusDot.setBackgroundResource(R.drawable.status_dot)
        binding.statusDot.background.setTint(
            if (connected) Color.parseColor("#FF4CAF50") else Color.parseColor("#FFBDBDBD")
        )
    }

    // ── Lifecycle ────────────────────────────────────────────────────────────

    override fun onDestroy() {
        super.onDestroy()
        callActive = false
        timerHandler.removeCallbacks(peerSpeakingTimeout)
        stopTimer()
        dotsRunnable?.let { dotsHandler.removeCallbacks(it) }
        if (::audioStreamer.isInitialized) audioStreamer.stopStreaming()
        if (::wsManager.isInitialized) wsManager.disconnect()
        if (::audioPlayer.isInitialized) audioPlayer.release()
        cleanup()
    }
}
