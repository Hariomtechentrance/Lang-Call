package com.techentrance.languageapp

import android.app.Application
import com.techentrance.languageapp.auth.FirebaseSetup
import com.techentrance.languageapp.data.RetrofitClient
import com.techentrance.languageapp.data.SessionManager

class LangCallApp : Application() {

    companion object {
        /** Backend on your computer (debug builds): see devHost in app/build.gradle. */
        val LOCAL_SERVER: String = BuildConfig.DEV_SERVER
    }

    override fun onCreate() {
        super.onCreate()
        SystemBars.install(this)
        FirebaseSetup.init(this)
        RetrofitClient.init(this)
        if (BuildConfig.DEBUG) {
            // Debug builds can be pointed at another server (⚙ on the home screen). Release builds
            // always use the production server baked in at build time, so nobody can be talked into
            // pointing their app at an impostor server.
            val saved = SessionManager(this).serverUrl
            when {
                saved != null -> RetrofitClient.configure(saved)
                // Test-mode sign-ins come from the local Auth emulator, which only a local backend
                // (started with FIREBASE_AUTH_EMULATOR_HOST) can check — so default to it.
                FirebaseSetup.usingEmulator -> RetrofitClient.configure(LOCAL_SERVER)
            }
        }
    }
}
