package com.techentrance.languageapp.data

import android.content.Context
import com.techentrance.languageapp.BuildConfig
import com.techentrance.languageapp.auth.SessionRefresher
import okhttp3.Interceptor
import okhttp3.OkHttpClient
import okhttp3.Response
import okhttp3.logging.HttpLoggingInterceptor
import retrofit2.Retrofit
import retrofit2.converter.gson.GsonConverterFactory
import java.io.IOException
import java.util.concurrent.TimeUnit

object RetrofitClient {
    // Production server. Set at build time: -PserverUrl=https://… (see app/build.gradle)
    val DEFAULT_SERVER: String = BuildConfig.SERVER_URL

    private var currentServer: String = DEFAULT_SERVER
    private var _api: ApiService? = null
    private var _authApi: ApiService? = null
    private var appContext: Context? = null

    /** Call once from Application.onCreate, so expired sessions can be renewed automatically. */
    fun init(context: Context) {
        appContext = context.applicationContext
        _api = null
    }

    /** Point the app at another server (debug builds only: see LangCallApp). */
    fun configure(serverUrl: String) {
        val clean = serverUrl.trimEnd('/')
        if (clean != currentServer) {
            currentServer = clean
            _api = null  // force rebuild on next .api access
            _authApi = null
        }
    }

    val baseUrl: String get() = "$currentServer/"

    val WS_BASE_URL: String
        get() = currentServer
            .replace("https://", "wss://")
            .replace("http://", "ws://")

    val api: ApiService
        get() {
            if (_api == null) _api = buildApi(baseUrl, appContext)
            return _api!!
        }

    /** Without the session-renewal step: used by that step itself. */
    val authApi: ApiService
        get() {
            if (_authApi == null) _authApi = buildApi(baseUrl, null)
            return _authApi!!
        }

    private fun buildApi(base: String, context: Context?): ApiService {
        val httpClient = OkHttpClient.Builder()
            .connectTimeout(20, TimeUnit.SECONDS)
            .readTimeout(20, TimeUnit.SECONDS)
            .addInterceptor { chain ->
                chain.proceed(chain.request().newBuilder().header(AppInfo.HEADER, AppInfo.value).build())
            }
            .apply { if (context != null) addInterceptor(SessionRenewal(context)) }
            .addInterceptor(HttpLoggingInterceptor().apply {
                // NONE in release — never log tokens or passwords to logcat
                // BASIC in debug — shows URL + status code only, no headers or body
                level = if (BuildConfig.DEBUG) HttpLoggingInterceptor.Level.BASIC
                        else HttpLoggingInterceptor.Level.NONE
            })
            .build()
        return Retrofit.Builder()
            .baseUrl(base)
            .client(httpClient)
            .addConverterFactory(GsonConverterFactory.create())
            .build()
            .create(ApiService::class.java)
    }

    /**
     * When the server answers 401 (session expired or revoked), renew the session from the
     * Firebase sign-in and repeat the request once with the new token. If it can't be renewed,
     * sign out and show the login screen instead of failing quietly on every screen.
     */
    private class SessionRenewal(private val context: Context) : Interceptor {
        override fun intercept(chain: Interceptor.Chain): Response {
            val request = chain.request()
            val response = chain.proceed(request)
            val header = request.header("Authorization") ?: return response
            val path = request.url.encodedPath
            if (path.endsWith("/auth/logout") || path.endsWith("/auth/firebase")) return response

            if (response.code == 403 && response.peekBody(2048).string().contains("suspended")) {
                SessionRefresher.signOut(context, SessionRefresher.SUSPENDED)
                return response
            }
            if (response.code != 401) return response

            val fresh = try {
                SessionRefresher.refreshBlocking(context, header.removePrefix("Bearer ").trim())
            } catch (e: IOException) {
                return response   // offline right now: the screen shows its usual "can't connect"
            }
            if (fresh == null) {
                SessionRefresher.signOut(context, SessionRefresher.refusalMessage())
                return response
            }
            response.close()
            return chain.proceed(request.newBuilder().header("Authorization", "Bearer $fresh").build())
        }
    }
}
