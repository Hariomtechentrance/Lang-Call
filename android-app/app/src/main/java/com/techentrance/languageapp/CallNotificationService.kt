package com.techentrance.languageapp

import android.app.Notification
import android.app.PendingIntent
import android.app.Service
import android.content.BroadcastReceiver
import android.content.Context
import android.content.Intent
import android.content.IntentFilter
import android.content.pm.ServiceInfo
import android.media.Ringtone
import android.media.RingtoneManager
import android.os.Build
import android.os.IBinder
import android.os.VibrationEffect
import android.os.Vibrator
import android.util.Log
import androidx.core.app.NotificationCompat
import androidx.core.app.ServiceCompat
import com.techentrance.languageapp.auth.SessionRefresher
import com.techentrance.languageapp.data.AppInfo
import com.techentrance.languageapp.data.RetrofitClient
import com.techentrance.languageapp.data.SessionManager
import kotlinx.coroutines.*
import okhttp3.*
import org.json.JSONObject
import java.util.concurrent.TimeUnit

/**
 * Waits for incoming calls over an open connection to the server (/notify), as a foreground service.
 * Only used when the server can't ring this phone by push message (see push/Push.kt): Android 15
 * allows this kind of service 6 hours a day. The ringing itself is CallAlerts.
 */
class CallNotificationService : Service() {

    companion object {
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

    /** Stops our ringtone: the call was answered, declined, rang out, or the caller gave up. */
    private val stopAlarmReceiver = object : BroadcastReceiver() {
        override fun onReceive(context: Context, intent: Intent) = stopAlarm()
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
            CallAlerts.createChannels(this)
            ServiceCompat.startForeground(this, NOTIF_ID_SERVICE, buildServiceNotification(),
                if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.Q) ServiceInfo.FOREGROUND_SERVICE_TYPE_DATA_SYNC else 0)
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
            addAction(ACTION_STOP_RINGTONE)
            addAction(ACTION_CALL_CANCELLED)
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
            .header(AppInfo.HEADER, AppInfo.value)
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
                        val rang = CallAlerts.ring(this@CallNotificationService,
                            callId = json.optInt("call_id"),
                            roomId = json.optString("room_id"),
                            fromName = json.optString("from_name"),
                            fromLang = json.optString("from_language"),
                            insistent = false)
                        if (rang) startAlarm()   // not if a push message already rang this call
                    }
                    "call_cancelled" -> CallAlerts.callerGaveUp(this@CallNotificationService,
                        json.optInt("call_id", -1), json.optString("reason"))
                }
            }

            override fun onClosing(ws: WebSocket, code: Int, reason: String) {
                ws.close(1000, null)
                pingJob?.cancel()
                // 4000 = this account connected again from somewhere else (that connection gets the
                // calls now). Anything else — e.g. the server restarting for an update — reconnect.
                // (4001 = LangCall suspended or closed the account: the reconnect is refused with 403,
                // and reconnectSoon then signs out with the right message.)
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
                    SessionRefresher.signOut(this@CallNotificationService, SessionRefresher.refusalMessage())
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
        return NotificationCompat.Builder(this, CallAlerts.CHANNEL_SERVICE)
            .setSmallIcon(android.R.drawable.ic_menu_call)
            .setContentTitle("LangCall is active")
            .setContentText("Listening for incoming calls")
            .setContentIntent(intent)
            .setOngoing(true)
            .build()
    }

    override fun onStartCommand(intent: Intent?, flags: Int, startId: Int): Int = START_STICKY

    /**
     * Android 15+: a dataSync service may run 6 hours a day. Stop when told to (or Android ends
     * the app). It starts again the next time LangCall is opened.
     */
    override fun onTimeout(startId: Int, fgsType: Int) {
        Log.w(TAG, "Android's daily limit for background listening was reached; stopping")
        stopSelf()
    }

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
