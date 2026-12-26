package com.techentrance.languageapp.push

import com.google.firebase.messaging.FirebaseMessagingService
import com.google.firebase.messaging.RemoteMessage
import com.techentrance.languageapp.CallAlerts
import com.techentrance.languageapp.data.SessionManager

/**
 * Push messages from the server (backend/push.py): "incoming_call" rings the phone,
 * "call_cancelled" stops it (the caller hung up, or nobody answered).
 */
class PushMessagingService : FirebaseMessagingService() {

    override fun onNewToken(token: String) {
        Push.uploadBlocking(this, token)
    }

    override fun onMessageReceived(message: RemoteMessage) {
        if (!SessionManager(this).isLoggedIn) return   // signed out on this phone: not for us
        val data = message.data
        when (data["type"]) {
            "incoming_call" -> {
                val callId = data["call_id"]?.toIntOrNull() ?: return
                val roomId = data["room_id"].orEmpty().ifEmpty { return }
                CallAlerts.ring(this, callId, roomId,
                    fromName = data["from_name"].orEmpty().ifEmpty { "Someone" },
                    fromLang = data["from_language"].orEmpty(),
                    insistent = true)
            }
            "call_cancelled" -> CallAlerts.callerGaveUp(this, data["call_id"]?.toIntOrNull() ?: -1,
                data["reason"].orEmpty())
        }
    }
}
