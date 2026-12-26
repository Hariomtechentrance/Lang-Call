package com.techentrance.languageapp

import android.content.BroadcastReceiver
import android.content.Context
import android.content.Intent

/**
 * The Decline button on the incoming-call notification. Declared in the manifest, so it works
 * when the call arrived by push message and none of our services is running.
 */
class CallActionReceiver : BroadcastReceiver() {
    override fun onReceive(context: Context, intent: Intent) {
        if (intent.action != CallNotificationService.ACTION_DECLINE) return
        val pending = goAsync()   // the decline request to the server finishes after onReceive returns
        CallAlerts.decline(context, intent.getIntExtra(CallNotificationService.EXTRA_CALL_ID, -1)) {
            pending.finish()
        }
    }
}
