package com.techentrance.languageapp

import android.os.Handler
import android.os.Looper
import android.util.Log
import okhttp3.*
import okio.ByteString.Companion.toByteString
import org.json.JSONObject
import java.util.concurrent.TimeUnit

class WebSocketManager(
    private val onAudioReceived: (ByteArray) -> Unit,
    private val onTranscriptReceived: (String, String) -> Unit,
    private val onConnected: (String) -> Unit,
    private val onBothConnected: () -> Unit = {},
    private val onReconnecting: (Int) -> Unit = {},
    private val onReconnected: () -> Unit = {},
    private val onCallTimeout: () -> Unit = {},
    /** The other person started a sentence; its translation is on the way. */
    private val onPeerSpeaking: () -> Unit = {},
    /** What the server understood from your last sentence ("" = it caught nothing), and its translation. */
    private val onYouSaid: (String, String) -> Unit = { _, _ -> },
    /** The other person ended the call. */
    private val onPeerLeft: () -> Unit = {},
    /** The server ended the call; the message says why. Reason: time_limit | out_of_minutes. */
    private val onCallEnded: (msg: String, reason: String) -> Unit = { _, _ -> },
    /** Caller only: minutes left on this call (seconds), with a warning text in the last minute. */
    private val onMinutes: (secondsLeft: Int, warning: String?) -> Unit = { _, _ -> },
    /** The other person's sentence and its translation, ahead of the translated voice. */
    private val onCaption: (String, String) -> Unit = { _, _ -> },
    /** The person you are calling pressed Decline; the message says so. */
    private val onCallDeclined: (String) -> Unit = {},
    private val onError: (String) -> Unit,
) {
    private val TAG = "WebSocketManager"
    private val SERVER_RESTART_CODES = setOf(1001, 1011, 1012, 1013)
    private var webSocket: WebSocket? = null
    private var reconnectAttempts = 0
    private val maxReconnectAttempts = 4
    private val reconnectHandler = Handler(Looper.getMainLooper())
    private var reconnectRunnable: Runnable? = null

    // Connection params saved for reconnect
    private var wsBaseUrl = ""
    private var roomId = ""
    private var language = ""
    private var token = ""
    private var destroyed = false
    private var currentSlot = ""

    private val client = OkHttpClient.Builder()
        .connectTimeout(12, TimeUnit.SECONDS)
        .readTimeout(0, TimeUnit.MILLISECONDS)
        .pingInterval(20, TimeUnit.SECONDS)
        .build()

    fun connect(wsBaseUrl: String, roomId: String, language: String, token: String) {
        this.wsBaseUrl = wsBaseUrl
        this.roomId = roomId
        this.language = language
        this.token = token
        destroyed = false
        openSocket()
    }

    private fun openSocket() {
        // Token in a header, not the URL: URLs end up in proxy and server logs
        val request = Request.Builder()
            .url("$wsBaseUrl/ws/$roomId")
            .header("Authorization", "Bearer $token")
            .build()

        webSocket = client.newWebSocket(request, object : WebSocketListener() {

            override fun onOpen(ws: WebSocket, response: Response) {
                reconnectAttempts = 0
                val init = JSONObject().apply { put("language", language) }.toString()
                ws.send(init)
            }

            override fun onMessage(ws: WebSocket, text: String) {
                val json = JSONObject(text)
                when (json.optString("type")) {
                    "joined" -> {
                        currentSlot = json.optString("slot")
                        onConnected(currentSlot)
                    }
                    "peer_joined" -> onBothConnected()
                    "call_timeout" -> onCallTimeout()
                    "peer_speaking" -> onPeerSpeaking()
                    "peer_left" -> onPeerLeft()
                    "call_ended" -> onCallEnded(json.optString("msg", "The call has ended"), json.optString("reason"))
                    "minutes" -> onMinutes(json.optInt("seconds_left"), null)
                    "minutes_low" -> onMinutes(json.optInt("seconds_left"), json.optString("msg"))
                    "call_declined" -> onCallDeclined(json.optString("msg", "They can't take your call right now"))
                    "caption" -> onCaption(json.optString("original"), json.optString("translated"))
                    "you_said" -> onYouSaid(json.optString("original"), json.optString("translated"))
                    "audio" -> {
                        onTranscriptReceived(
                            json.optString("original"),
                            json.optString("translated"),
                        )
                        val b64 = json.optString("audio_b64")
                        if (b64.isNotEmpty()) {
                            val bytes = android.util.Base64.decode(b64, android.util.Base64.DEFAULT)
                            onAudioReceived(bytes)
                        }
                    }
                    "error" -> onError(json.optString("msg"))
                }
            }

            override fun onClosing(ws: WebSocket, code: Int, reason: String) {
                ws.close(1000, null)
                // 1001/1011/1012/1013 = the server is restarting (e.g. a new version going live):
                // reconnect, and the call carries on. 1000 and 4xxx = it ended the call on purpose.
                if (!destroyed && code in SERVER_RESTART_CODES) scheduleReconnect("Server restarted")
            }

            override fun onFailure(ws: WebSocket, t: Throwable, response: Response?) {
                Log.e(TAG, "WS failure: ${t.message}")
                if (!destroyed) scheduleReconnect(t.message ?: "Connection failed")
            }
        })
    }

    private fun scheduleReconnect(reason: String) {
        if (destroyed || reconnectAttempts >= maxReconnectAttempts) {
            onError("$reason (gave up after $maxReconnectAttempts attempts)")
            return
        }
        reconnectAttempts++
        onReconnecting(reconnectAttempts)

        // Exponential backoff: 2s, 4s, 8s, 16s
        val delayMs = (1L shl reconnectAttempts) * 1000L
        Log.i(TAG, "Reconnect attempt $reconnectAttempts in ${delayMs}ms")

        val runnable = Runnable {
            if (!destroyed) {
                webSocket?.cancel()
                webSocket = null
                openSocket()
                if (reconnectAttempts > 1) onReconnected()
            }
        }
        reconnectRunnable = runnable
        reconnectHandler.postDelayed(runnable, delayMs)
    }

    fun sendAudio(bytes: ByteArray) {
        webSocket?.send(bytes.toByteString())
    }

    fun disconnect() {
        destroyed = true
        reconnectRunnable?.let { reconnectHandler.removeCallbacks(it) }
        reconnectRunnable = null
        webSocket?.close(1000, "User left")
        webSocket = null
    }
}
