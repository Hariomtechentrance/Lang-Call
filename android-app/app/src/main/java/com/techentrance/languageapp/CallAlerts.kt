package com.techentrance.languageapp

import android.app.Notification
import android.app.NotificationChannel
import android.app.NotificationManager
import android.app.PendingIntent
import android.content.Context
import android.content.Intent
import android.media.AudioAttributes
import android.media.RingtoneManager
import android.os.Build
import android.os.Bundle
import androidx.core.app.NotificationCompat
import com.techentrance.languageapp.CallNotificationService.Companion.ACTION_CALL_CANCELLED
import com.techentrance.languageapp.CallNotificationService.Companion.ACTION_DECLINE
import com.techentrance.languageapp.CallNotificationService.Companion.ACTION_STOP_RINGTONE
import com.techentrance.languageapp.CallNotificationService.Companion.EXTRA_CALL_ID
import com.techentrance.languageapp.CallNotificationService.Companion.EXTRA_FROM_LANG
import com.techentrance.languageapp.CallNotificationService.Companion.EXTRA_FROM_NAME
import com.techentrance.languageapp.CallNotificationService.Companion.EXTRA_ROOM_ID
import com.techentrance.languageapp.CallNotificationService.Companion.NOTIF_ID_CALL
import com.techentrance.languageapp.data.RetrofitClient
import com.techentrance.languageapp.data.SessionManager
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.SupervisorJob
import kotlinx.coroutines.launch

/**
 * Ringing for incoming calls, the same however the call arrived: over the open connection
 * (CallNotificationService) or by push message (push/PushMessagingService). A call that arrives
 * both ways rings once.
 */
object CallAlerts {
    const val CHANNEL_SERVICE = "langcall_service"
    const val CHANNEL_CALL = "langcall_incoming_v2"
    const val CHANNEL_MISSED = "langcall_missed"
    const val NOTIF_ID_MISSED = 1003

    // Kept on the notification too, so a "caller hung up" that wakes a fresh app process
    // still finds the call that is ringing
    private const val KEY_CALL_ID = "langcall_call_id"
    private const val KEY_FROM = "langcall_from"

    private val scope = CoroutineScope(SupervisorJob() + Dispatchers.IO)

    /** The call ringing right now (-1 = none), so a late "caller hung up" for an old call is ignored. */
    @Volatile private var ringingCallId = -1
    @Volatile private var ringingFrom = ""

    fun createChannels(context: Context) {
        if (Build.VERSION.SDK_INT < Build.VERSION_CODES.O) return   // Android 7: set on each notification
        val manager = context.getSystemService(NotificationManager::class.java)
        NotificationChannel(CHANNEL_SERVICE, "LangCall Service", NotificationManager.IMPORTANCE_LOW).also {
            it.description = "Background call listening"
            manager.createNotificationChannel(it)
        }
        NotificationChannel(CHANNEL_MISSED, "Missed calls", NotificationManager.IMPORTANCE_DEFAULT).also {
            it.description = "Calls that stopped ringing before you answered"
            manager.createNotificationChannel(it)
        }
        val ringtoneUri = RingtoneManager.getDefaultUri(RingtoneManager.TYPE_RINGTONE)
        NotificationChannel(CHANNEL_CALL, "Incoming Calls", NotificationManager.IMPORTANCE_HIGH).also {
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

    /**
     * Shows the ringing notification (and, over the lock screen, the ringing screen).
     * @param insistent repeat the ringtone until it is answered or stops ringing. Used for push
     *   messages, when no service of ours is running to play the ringtone.
     * @return false if this call is already ringing.
     */
    fun ring(context: Context, callId: Int, roomId: String, fromName: String, fromLang: String,
             insistent: Boolean): Boolean {
        if (callId == ringingCallId || ringingInTray(context) == callId) return false
        createChannels(context)
        ringingCallId = callId
        ringingFrom = fromName

        // The ringing screen: shown over the lock screen, answers only when the user presses
        // Answer. (Opening the call screen directly would answer — and turn the mic on — by itself.)
        val ringIntent = Intent(context, IncomingCallActivity::class.java).apply {
            putExtra(EXTRA_ROOM_ID, roomId)
            putExtra(EXTRA_CALL_ID, callId)
            putExtra(EXTRA_FROM_NAME, fromName)
            putExtra(EXTRA_FROM_LANG, fromLang)
            flags = Intent.FLAG_ACTIVITY_NEW_TASK or Intent.FLAG_ACTIVITY_CLEAR_TOP
        }
        val ringPending = PendingIntent.getActivity(
            context, callId + 2000, ringIntent,
            PendingIntent.FLAG_UPDATE_CURRENT or PendingIntent.FLAG_IMMUTABLE
        )
        // The notification's own Answer button is a deliberate tap, so it opens the call directly
        val acceptPending = PendingIntent.getActivity(
            context, callId, CallNotificationService.answerIntent(context, ringIntent)!!,
            PendingIntent.FLAG_UPDATE_CURRENT or PendingIntent.FLAG_IMMUTABLE
        )
        // Declining tells the caller at once; CallActionReceiver works with or without our service
        val declinePending = PendingIntent.getBroadcast(
            context, callId + 1000,
            Intent(context, CallActionReceiver::class.java).setAction(ACTION_DECLINE).putExtra(EXTRA_CALL_ID, callId),
            PendingIntent.FLAG_UPDATE_CURRENT or PendingIntent.FLAG_IMMUTABLE
        )

        val langLabel = fromLang.replaceFirstChar { it.uppercase() }
        val notification = NotificationCompat.Builder(context, CHANNEL_CALL)
            .setSmallIcon(android.R.drawable.ic_menu_call)
            .setContentTitle("Incoming LangCall from $fromName")
            .setContentText(if (langLabel.isEmpty()) "Tap to answer with translation"
                            else "Speaks $langLabel — tap to answer with translation")
            .setPriority(NotificationCompat.PRIORITY_MAX)
            .setCategory(NotificationCompat.CATEGORY_CALL)
            .setFullScreenIntent(ringPending, true)
            .setContentIntent(ringPending)
            .setSound(RingtoneManager.getDefaultUri(RingtoneManager.TYPE_RINGTONE))
            .setVibrate(longArrayOf(0, 800, 400, 800, 400))
            .addAction(android.R.drawable.ic_menu_call, "Answer", acceptPending)
            .addAction(android.R.drawable.ic_delete, "Decline", declinePending)
            .setAutoCancel(true)
            // The caller's side gives up after 45 s; never ring longer than a minute
            .setTimeoutAfter(60_000)
            .addExtras(Bundle().apply { putInt(KEY_CALL_ID, callId); putString(KEY_FROM, fromName) })
            .build()
        if (insistent) notification.flags = notification.flags or Notification.FLAG_INSISTENT

        context.getSystemService(NotificationManager::class.java).notify(NOTIF_ID_CALL, notification)
        return true
    }

    /** Stops ringing on this phone: answered, declined, or rang out on the ringing screen. */
    fun stopRinging(context: Context) {
        ringingCallId = -1
        context.getSystemService(NotificationManager::class.java).cancel(NOTIF_ID_CALL)
        // Our service (if it runs) plays the ringtone itself
        context.sendBroadcast(Intent(ACTION_STOP_RINGTONE).setPackage(context.packageName))
    }

    /** Declines the call: stops ringing here and tells the caller now, instead of after 45 s. */
    fun decline(context: Context, callId: Int, done: () -> Unit = {}) {
        val app = context.applicationContext
        stopRinging(app)
        if (callId == -1) { done(); return }
        val token = SessionManager(app).bearerToken
        scope.launch {
            try { runCatching { RetrofitClient.api.declineCall(token, callId) } } finally { done() }
        }
    }

    /**
     * The caller hung up, or nobody answered in time: stop ringing and show a missed call.
     * Ignored unless that call is the one ringing (it may have been answered already).
     */
    fun callerGaveUp(context: Context, callId: Int, reason: String) {
        val fromTray = trayExtras(context)
        val ringing = callId != -1 && (callId == ringingCallId || fromTray?.getInt(KEY_CALL_ID, -1) == callId)
        if (!ringing) return
        val from = ringingFrom.ifEmpty { fromTray?.getString(KEY_FROM).orEmpty() }.ifEmpty { "someone" }
        ringingCallId = -1
        val manager = context.getSystemService(NotificationManager::class.java)
        manager.cancel(NOTIF_ID_CALL)
        context.sendBroadcast(Intent(ACTION_CALL_CANCELLED).putExtra(EXTRA_CALL_ID, callId).setPackage(context.packageName))

        createChannels(context)
        val open = PendingIntent.getActivity(
            context, 0, Intent(context, CallHistoryActivity::class.java).addFlags(Intent.FLAG_ACTIVITY_NEW_TASK),
            PendingIntent.FLAG_IMMUTABLE
        )
        manager.notify(NOTIF_ID_MISSED, NotificationCompat.Builder(context, CHANNEL_MISSED)
            .setSmallIcon(android.R.drawable.sym_call_missed)
            .setContentTitle("Missed LangCall from $from")
            .setContentText(if (reason == "no_answer") "You didn't answer in time" else "They hung up before you answered")
            .setContentIntent(open)
            .setAutoCancel(true)
            .build())
    }

    private fun trayExtras(context: Context): Bundle? = runCatching {
        context.getSystemService(NotificationManager::class.java).activeNotifications
            .firstOrNull { it.id == NOTIF_ID_CALL }?.notification?.extras
    }.getOrNull()

    private fun ringingInTray(context: Context): Int = trayExtras(context)?.getInt(KEY_CALL_ID, -1) ?: -1
}
