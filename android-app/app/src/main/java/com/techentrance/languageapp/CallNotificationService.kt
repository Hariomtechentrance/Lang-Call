package com.techentrance.languageapp

import android.app.*
import android.content.BroadcastReceiver
import android.content.Context
import android.content.Intent
import android.content.IntentFilter
import android.media.AudioAttributes
import android.media.Ringtone
import android.media.RingtoneManager
import android.os.Build
import android.os.IBinder
import android.os.VibrationEffect
import android.os.Vibrator
import android.util.Log
import androidx.core.app.NotificationCompat
import com.techentrance.languageapp.auth.SessionRefresher
import com.techentrance.languageapp.data.RetrofitClient
import com.techentrance.languageapp.data.SessionManager
import kotlinx.coroutines.*
import okhttp3.*
import org.json.JSONObject
import java.util.concurrent.TimeUnit

class CallNotificationService : Service() {

    companion object {
        const val CHANNEL_ID = "langcall_service"
        const val CHANNEL_CALL_ID = "langcall_incoming_v2"
        const val NOTIF_ID_SERVICE = 1001
        const val NOTIF_ID_CALL = 1002

        const val EXTRA_ROOM_ID = "room_id"
        const val EXTRA_CALL_ID = "call_id"
        const val EXTRA_FROM_NAME = "from_name"
        const val EXTRA_FROM_LANG = "from_lang"

        const val ACTION_ACCEPT = "com.techentrance.languageapp.ACCEPT_CALL"
        const val ACTION_DECLINE = "com.techentrance.languageapp.DECLINE_CALL"
        const val ACTION_STOP_RINGTONE = "com.techentrance.languageapp.STOP_RINGTONE"
        /** The caller hung up, or it rang out: the ringing screen closes. */
        const val ACTION_CALL_CANCELLED = "com.techentrance.languageapp.CALL_CANCELLED"
        const val CHANNEL_MISSED_ID = "langcall_missed"
        const val NOTIF_ID_MISSED = 1003

        private const val REPLACED_CODE = 4000
        private const val MIN_RECONNECT_MS = 2_000L
        private const val MAX_RECONNECT_MS = 60_000L

        /** Opens the call (answers it) from the extras of a ringing intent. */
        fun answerIntent(context: Context, ringing: Intent): Intent? {
            val roomId = ringing.getStringExtra(EXTRA_ROOM_ID) ?: return null
            return Intent(context, CallActivity::class.java).apply {
                putExtra(CallActivity.EXTRA_ROOM_ID, roomId)
                putExtra(CallActivity.EXTRA_LANGUAGE, SessionManager(context).userLanguage ?: "hindi")
                putExtra(CallActivity.EXTRA_CALL_ID, ringing.getIntExtra(EXTRA_CALL_ID, -1))
                putExtra(CallActivity.EXTRA_CALLEE_NAME, ringing.getStringExtra(EXTRA_FROM_NAME) ?: "Caller")
                putExtra(CallActivity.EXTRA_CALLEE_LANGUAGE, ringing.getStringExtra(EXTRA_FROM_LANG).orEmpty())
                flags = Intent.FLAG_ACTIVITY_NEW_TASK or Intent.FLAG_ACTIVITY_CLEAR_TOP
            }
        }
    }

    private val TAG = "CallNotifService"
    private val scope = CoroutineScope(Dispatchers.IO + SupervisorJob())
    private var webSocket: WebSocket? = null
    private lateinit var session: SessionManager

    private var ringtone: Ringtone? = null
    private var vibrator: Vibrator? = null

    /** The call ringing right now (-1 = none), so a late "caller hung up" for an old call is ignored. */
    @Volatile private var ringingCallId = -1
    @Volatile private var ringingFrom = ""

    private val stopAlarmReceiver = object : BroadcastReceiver() {
        override fun onReceive(context: Context, intent: Intent) {
            stopAlarm()
            val callId = intent.getIntExtra(EXTRA_CALL_ID, -1).takeIf { it != -1 } ?: ringingCallId
            ringingCallId = -1
            if (intent.action == ACTION_DECLINE) {
                getSystemService(NotificationManager::class.java).cancel(NOTIF_ID_CALL)
                // Tell the caller now, instead of letting them ring out for 45 seconds
                val token = session.bearerToken
                if (callId != -1) scope.launch {
                    runCatching { RetrofitClient.api.declineCall(token, callId) }
                }
            }
        }
    }

    private fun onCallerGaveUp(callId: Int, reason: String) {
        if (callId != ringingCallId) return     // not the call that is ringing (already answered, or old)
        ringingCallId = -1
        stopAlarm()
        val manager = getSystemService(NotificationManager::class.java)
        manager.cancel(NOTIF_ID_CALL)
        sendBroadcast(Intent(ACTION_CALL_CANCELLED).putExtra(EXTRA_CALL_ID, callId).setPackage(packageName))
        val open = PendingIntent.getActivity(
            this, 0, Intent(this, CallHistoryActivity::class.java).addFlags(Intent.FLAG_ACTIVITY_NEW_TASK),
            PendingIntent.FLAG_IMMUTABLE
        )
        manager.notify(NOTIF_ID_MISSED, NotificationCompat.Builder(this, CHANNEL_MISSED_ID)
            .setSmallIcon(android.R.drawable.sym_call_missed)
            .setContentTitle("Missed LangCall from $ringingFrom")
            .setContentText(if (reason == "no_answer") "You didn't answer in time" else "They hung up before you answered")
            .setContentIntent(open)
            .setAutoCancel(true)
            .build())
    }

    private val client = OkHttpClient.Builder()
        .connectTimeout(10, TimeUnit.SECONDS)
        .readTimeout(0, TimeUnit.MILLISECONDS)
        .pingInterval(30, TimeUnit.SECONDS)
        .build()

    override fun onCreate() {
        super.onCreate()
        session = SessionManager(this)
        try {
            createNotificationChannels()
            startForeground(NOTIF_ID_SERVICE, buildServiceNotification())
            registerAlarmReceiver()
            connectNotifySocket()
        } catch (e: Exception) {
            Log.e(TAG, "Service startup error: ${e.message}")
            stopSelf()
        }
    }

    @Suppress("UnspecifiedRegisterReceiverFlag")
    private fun registerAlarmReceiver() {
        val filter = IntentFilter().apply {
            addAction(ACTION_DECLINE)
            addAction(ACTION_STOP_RINGTONE)
        }
        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.TIRAMISU) {
            registerReceiver(stopAlarmReceiver, filter, RECEIVER_NOT_EXPORTED)
        } else {
            registerReceiver(stopAlarmReceiver, filter)
        }
    }

    private var stopped = false
    private var pingJob: Job? = null
    private var reconnectDelayMs = MIN_RECONNECT_MS

    private fun connectNotifySocket() {
        if (stopped) return
        val token = session.token ?: run { stopSelf(); return }
        // Token in a header, not the URL: URLs end up in proxy and server logs
        val request = Request.Builder()
            .url("${RetrofitClient.WS_BASE_URL}/notify")
            .header("Authorization", "Bearer $token")
            .build()

        webSocket = client.newWebSocket(request, object : WebSocketListener() {
            override fun onOpen(ws: WebSocket, response: Response) {
                Log.d(TAG, "Notify socket connected")
                reconnectDelayMs = MIN_RECONNECT_MS
                pingJob?.cancel()
                pingJob = scope.launch {
                    while (isActive) {
                        delay(25_000)
                        ws.send("ping")
                    }
                }
            }

            override fun onMessage(ws: WebSocket, text: String) {
                // The server answers keep-alive pings with a plain "pong": not JSON, nothing to do.
                // (Parsing it used to throw, which dropped this socket and missed calls for 5 s.)
                val json = runCatching { JSONObject(text) }.getOrNull() ?: return
                when (json.optString("type")) {
                    "incoming_call" -> {
                        val roomId = json.optString("room_id")
                        val callId = json.optInt("call_id")
                        val fromName = json.optString("from_name")
                        val fromLang = json.optString("from_language")
                        ringingCallId = callId
                        ringingFrom = fromName
                        showIncomingCallNotification(callId, roomId, fromName, fromLang)
                    }
                    "call_cancelled" -> onCallerGaveUp(json.optInt("call_id", -1), json.optString("reason"))
                }
            }

            override fun onClosing(ws: WebSocket, code: Int, reason: String) {
                ws.close(1000, null)
                pingJob?.cancel()
                // 4000 = this account connected again from somewhere else (that connection gets the
                // calls now). Anything else — e.g. the server restarting for an update — reconnect.
                if (code != REPLACED_CODE) reconnectSoon(token, refusedSession = false)
            }

            override fun onFailure(ws: WebSocket, t: Throwable, response: Response?) {
                Log.e(TAG, "Notify socket failed: ${t.message}")
                pingJob?.cancel()
                // The server refuses the handshake with 403 when the session expired or was revoked
                reconnectSoon(token, refusedSession = response?.code == 403)
            }
        })
    }

    private fun reconnectSoon(usedToken: String, refusedSession: Boolean) {
        if (stopped) return
        scope.launch {
            if (refusedSession) {
                val fresh = try {
                    SessionRefresher.refreshBlocking(this@CallNotificationService, usedToken)
                } catch (e: java.io.IOException) {
                    "offline"   // can't check right now: keep the session, try again after the delay
                }
                if (fresh == null) {
                    SessionRefresher.signOut(this@CallNotificationService, SessionRefresher.SESSION_ENDED)
                    stopSelf()
                    return@launch
                }
            }
            delay(reconnectDelayMs)
            // 2 s, 4 s, 8 s … up to a minute, so a server outage isn't hammered by every phone at once
            reconnectDelayMs = (reconnectDelayMs * 2).coerceAtMost(MAX_RECONNECT_MS)
            connectNotifySocket()
        }
    }

    private fun showIncomingCallNotification(callId: Int, roomId: String, fromName: String, fromLang: String) {
        // The ringing screen: shown over the lock screen, answers only when the user presses
        // Answer. (Opening the call screen directly would answer — and turn the mic on — by itself.)
        val ringIntent = Intent(this, IncomingCallActivity::class.java).apply {
            putExtra(EXTRA_ROOM_ID, roomId)
            putExtra(EXTRA_CALL_ID, callId)
            putExtra(EXTRA_FROM_NAME, fromName)
            putExtra(EXTRA_FROM_LANG, fromLang)
            flags = Intent.FLAG_ACTIVITY_NEW_TASK or Intent.FLAG_ACTIVITY_CLEAR_TOP
        }
        val ringPending = PendingIntent.getActivity(
            this, callId + 2000, ringIntent,
            PendingIntent.FLAG_UPDATE_CURRENT or PendingIntent.FLAG_IMMUTABLE
        )
        // The notification's own Answer button is a deliberate tap, so it opens the call directly
        val acceptPending = PendingIntent.getActivity(
            this, callId, answerIntent(this, ringIntent)!!,
            PendingIntent.FLAG_UPDATE_CURRENT or PendingIntent.FLAG_IMMUTABLE
        )

        val declineIntent = Intent(ACTION_DECLINE).apply { putExtra(EXTRA_CALL_ID, callId); setPackage(packageName) }
        val declinePending = PendingIntent.getBroadcast(
            this, callId + 1000, declineIntent,
            PendingIntent.FLAG_UPDATE_CURRENT or PendingIntent.FLAG_IMMUTABLE
        )

        val langLabel = fromLang.replaceFirstChar { it.uppercase() }
        val ringtoneUri = RingtoneManager.getDefaultUri(RingtoneManager.TYPE_RINGTONE)

        val notification = NotificationCompat.Builder(this, CHANNEL_CALL_ID)
            .setSmallIcon(android.R.drawable.ic_menu_call)
            .setContentTitle("Incoming LangCall from $fromName")
            .setContentText("Speaks $langLabel — tap to answer with translation")
            .setPriority(NotificationCompat.PRIORITY_MAX)
            .setCategory(NotificationCompat.CATEGORY_CALL)
            .setFullScreenIntent(ringPending, true)
            .setContentIntent(ringPending)
            .setSound(ringtoneUri)
            .setVibrate(longArrayOf(0, 800, 400, 800, 400))
            .addAction(android.R.drawable.ic_menu_call, "Answer", acceptPending)
            .addAction(android.R.drawable.ic_delete, "Decline", declinePending)
            .setAutoCancel(true)
            .build()

        getSystemService(NotificationManager::class.java).notify(NOTIF_ID_CALL, notification)
        startAlarm()
    }

    private fun startAlarm() {
        stopAlarm()
        val uri = RingtoneManager.getDefaultUri(RingtoneManager.TYPE_RINGTONE)
        ringtone = RingtoneManager.getRingtone(this, uri)?.apply {
            if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.P) isLooping = true
            play()
        }
        @Suppress("DEPRECATION")
        vibrator = (getSystemService(VIBRATOR_SERVICE) as Vibrator).also { vib ->
            val pattern = longArrayOf(0, 800, 400, 800, 400, 800, 400)
            if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.O) {
                vib.vibrate(VibrationEffect.createWaveform(pattern, 0))
            } else {
                @Suppress("DEPRECATION")
                vib.vibrate(pattern, 0)
            }
        }
    }

    private fun stopAlarm() {
        runCatching { ringtone?.stop() }
        ringtone = null
        runCatching { vibrator?.cancel() }
        vibrator = null
    }

    private fun buildServiceNotification(): Notification {
        val intent = PendingIntent.getActivity(
            this, 0, Intent(this, HomeActivity::class.java),
            PendingIntent.FLAG_IMMUTABLE
        )
        return NotificationCompat.Builder(this, CHANNEL_ID)
            .setSmallIcon(android.R.drawable.ic_menu_call)
            .setContentTitle("LangCall is active")
            .setContentText("Listening for incoming calls")
            .setContentIntent(intent)
            .setOngoing(true)
            .build()
    }

    private fun createNotificationChannels() {
        val manager = getSystemService(NotificationManager::class.java)

        NotificationChannel(CHANNEL_ID, "LangCall Service", NotificationManager.IMPORTANCE_LOW).also {
            it.description = "Background call listening"
            manager.createNotificationChannel(it)
        }

        NotificationChannel(CHANNEL_MISSED_ID, "Missed calls", NotificationManager.IMPORTANCE_DEFAULT).also {
            it.description = "Calls that stopped ringing before you answered"
            manager.createNotificationChannel(it)
        }

        val ringtoneUri = RingtoneManager.getDefaultUri(RingtoneManager.TYPE_RINGTONE)
        NotificationChannel(CHANNEL_CALL_ID, "Incoming Calls", NotificationManager.IMPORTANCE_HIGH).also {
            it.description = "Incoming LangCall notifications"
            it.enableVibration(true)
            it.vibrationPattern = longArrayOf(0, 800, 400, 800, 400)
            it.setSound(
                ringtoneUri,
                AudioAttributes.Builder()
                    .setUsage(AudioAttributes.USAGE_NOTIFICATION_RINGTONE)
                    .setContentType(AudioAttributes.CONTENT_TYPE_SONIFICATION)
                    .build()
            )
            manager.createNotificationChannel(it)
        }
    }

    override fun onStartCommand(intent: Intent?, flags: Int, startId: Int): Int = START_STICKY

    override fun onBind(intent: Intent?): IBinder? = null

    override fun onDestroy() {
        stopped = true
        super.onDestroy()
        stopAlarm()
        runCatching { unregisterReceiver(stopAlarmReceiver) }
        scope.cancel()
        webSocket?.close(1000, "Service stopped")
    }
}
