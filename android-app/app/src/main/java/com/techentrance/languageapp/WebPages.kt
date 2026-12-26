package com.techentrance.languageapp

import android.content.ActivityNotFoundException
import android.content.Context
import android.content.Intent
import android.net.Uri
import android.widget.Toast
import com.techentrance.languageapp.data.RetrofitClient

/**
 * LangCall's public pages (backend/site_pages.py), served by the same server the app talks to.
 * Google Play's listing links to the same pages.
 */
object WebPages {
    const val PRIVACY = "/privacy"
    const val TERMS = "/terms"
    const val REFUNDS = "/refunds"
    const val CHILD_SAFETY = "/child-safety"
    const val GRIEVANCE = "/grievance"
    const val DELETE_ACCOUNT = "/delete-account"

    fun url(path: String): String = RetrofitClient.baseUrl.trimEnd('/') + path

    fun open(context: Context, path: String) {
        try {
            context.startActivity(Intent(Intent.ACTION_VIEW, Uri.parse(url(path))))
        } catch (_: ActivityNotFoundException) {
            Toast.makeText(context, "No web browser on this phone. The page is at ${url(path)}", Toast.LENGTH_LONG).show()
        }
    }
}
