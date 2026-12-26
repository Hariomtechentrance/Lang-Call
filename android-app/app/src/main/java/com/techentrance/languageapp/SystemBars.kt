package com.techentrance.languageapp

import android.app.Activity
import android.app.Application
import android.graphics.drawable.ColorDrawable
import android.graphics.drawable.Drawable
import android.graphics.drawable.GradientDrawable
import android.os.Build
import android.os.Bundle
import android.view.View
import android.view.ViewGroup
import androidx.core.graphics.ColorUtils
import androidx.core.view.ViewCompat
import androidx.core.view.WindowCompat
import androidx.core.view.WindowInsetsCompat

/**
 * Android 15+ draws every app edge to edge: under the status bar, the navigation bar and the
 * keyboard (windowSoftInputMode="adjustResize" no longer makes room for it). This keeps every
 * screen's content clear of them, the way older Android versions laid it out, and picks dark or
 * light status-bar icons to suit the screen's background.
 */
object SystemBars {

    fun install(app: Application) {
        if (Build.VERSION.SDK_INT < Build.VERSION_CODES.VANILLA_ICE_CREAM) return   // laid out as before
        app.registerActivityLifecycleCallbacks(object : Application.ActivityLifecycleCallbacks {
            override fun onActivityPostCreated(activity: Activity, savedInstanceState: Bundle?) = fit(activity)
            override fun onActivityCreated(activity: Activity, savedInstanceState: Bundle?) {}
            override fun onActivityStarted(activity: Activity) {}
            override fun onActivityResumed(activity: Activity) {}
            override fun onActivityPaused(activity: Activity) {}
            override fun onActivityStopped(activity: Activity) {}
            override fun onActivitySaveInstanceState(activity: Activity, outState: Bundle) {}
            override fun onActivityDestroyed(activity: Activity) {}
        })
    }

    private fun fit(activity: Activity) {
        val root = activity.findViewById<ViewGroup>(android.R.id.content)?.getChildAt(0) ?: return
        val left = root.paddingLeft
        val top = root.paddingTop
        val right = root.paddingRight
        val bottom = root.paddingBottom
        ViewCompat.setOnApplyWindowInsetsListener(root) { v, insets ->
            val bars = insets.getInsets(
                WindowInsetsCompat.Type.systemBars() or WindowInsetsCompat.Type.displayCutout() or
                    WindowInsetsCompat.Type.ime())
            v.setPadding(left + bars.left, top + bars.top, right + bars.right, bottom + bars.bottom)
            WindowInsetsCompat.CONSUMED
        }
        // The screen's own background now shows behind the bars: dark icons on light screens
        val light = isLight(root.background) ?: isLight(activity.window.decorView.background) ?: true
        WindowCompat.getInsetsController(activity.window, activity.window.decorView).apply {
            isAppearanceLightStatusBars = light
            isAppearanceLightNavigationBars = light
        }
        if (root.isAttachedToWindow) ViewCompat.requestApplyInsets(root)
        else root.addOnAttachStateChangeListener(object : View.OnAttachStateChangeListener {
            override fun onViewAttachedToWindow(v: View) {
                v.removeOnAttachStateChangeListener(this)
                ViewCompat.requestApplyInsets(v)
            }
            override fun onViewDetachedFromWindow(v: View) {}
        })
    }

    /** null = can't tell from this drawable. */
    private fun isLight(background: Drawable?): Boolean? {
        val color = when (background) {
            is ColorDrawable -> background.color
            is GradientDrawable -> background.colors?.firstOrNull() ?: background.color?.defaultColor
            else -> null
        } ?: return null
        if (android.graphics.Color.alpha(color) < 128) return null
        return ColorUtils.calculateLuminance(color) > 0.5
    }
}
