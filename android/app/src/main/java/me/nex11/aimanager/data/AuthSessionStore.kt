package me.nex11.aimanager.data

import android.content.Context
import android.content.SharedPreferences
import androidx.security.crypto.EncryptedSharedPreferences
import androidx.security.crypto.MasterKeys
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.StateFlow
import kotlinx.coroutines.flow.asStateFlow
import okhttp3.Interceptor
import okhttp3.Response
import java.net.URI

class AuthSessionStore(context: Context) {
    private val prefs: SharedPreferences = createPreferences(context.applicationContext)

    private val _isLoggedIn = MutableStateFlow(!getSessionCookie().isNullOrBlank())
    val isLoggedIn: StateFlow<Boolean> = _isLoggedIn.asStateFlow()

    private val _username = MutableStateFlow(prefs.getString(KEY_USERNAME, null))
    val username: StateFlow<String?> = _username.asStateFlow()

    private val _serverUrl = MutableStateFlow(
        normalizeServerUrl(prefs.getString(KEY_SERVER_URL, DEFAULT_SERVER_URL) ?: DEFAULT_SERVER_URL)
    )
    val serverUrl: StateFlow<String> = _serverUrl.asStateFlow()

    private val _darkTheme = MutableStateFlow(prefs.getBoolean(KEY_DARK_THEME, false))
    val darkTheme: StateFlow<Boolean> = _darkTheme.asStateFlow()

    private fun createPreferences(context: Context): SharedPreferences {
        return try {
            val masterKeyAlias = MasterKeys.getOrCreate(MasterKeys.AES256_GCM_SPEC)
            EncryptedSharedPreferences.create(
                PREFS_NAME,
                masterKeyAlias,
                context,
                EncryptedSharedPreferences.PrefKeyEncryptionScheme.AES256_SIV,
                EncryptedSharedPreferences.PrefValueEncryptionScheme.AES256_GCM
            )
        } catch (_: Exception) {
            context.getSharedPreferences(PREFS_NAME + "_fallback", Context.MODE_PRIVATE)
        }
    }

    fun getServerUrl(): String = _serverUrl.value

    fun setServerUrl(url: String) {
        val clean = normalizeServerUrl(url)
        prefs.edit().putString(KEY_SERVER_URL, clean).apply()
        _serverUrl.value = clean
    }

    fun getSessionCookie(): String? = prefs.getString(KEY_SESSION_COOKIE, null)

    fun saveSession(cookieValue: String, user: String) {
        prefs.edit()
            .putString(KEY_SESSION_COOKIE, cookieValue)
            .putString(KEY_USERNAME, user)
            .apply()
        _username.value = user
        _isLoggedIn.value = true
    }

    fun clearSession() {
        prefs.edit()
            .remove(KEY_SESSION_COOKIE)
            .remove(KEY_USERNAME)
            .apply()
        _username.value = null
        _isLoggedIn.value = false
    }

    fun setDarkTheme(enabled: Boolean) {
        prefs.edit().putBoolean(KEY_DARK_THEME, enabled).apply()
        _darkTheme.value = enabled
    }

    fun getDraft(taskId: String): String =
        prefs.getString("draft_$taskId", "") ?: ""

    fun saveDraft(taskId: String, text: String) {
        if (text.isBlank()) {
            prefs.edit().remove("draft_$taskId").apply()
        } else {
            prefs.edit().putString("draft_$taskId", text).apply()
        }
    }

    fun getNotifiedState(taskId: String): String? =
        prefs.getString("notif_$taskId", null)

    fun setNotifiedState(taskId: String, signature: String) {
        prefs.edit().putString("notif_$taskId", signature).apply()
    }

    fun createAuthInterceptor(): Interceptor = Interceptor { chain ->
        val original = chain.request()
        val builder = original.newBuilder()
        val baseOrigin = extractOrigin(_serverUrl.value)

        builder.header("Origin", baseOrigin)
        builder.header("Accept", original.header("Accept") ?: "application/json")

        val cookie = getSessionCookie()
        if (!cookie.isNullOrBlank()) {
            builder.header("Cookie", "ai_session=$cookie")
        }

        val response: Response = chain.proceed(builder.build())

        // Capture Set-Cookie from /ai/api/login
        val setCookies = response.headers("Set-Cookie")
        for (header in setCookies) {
            val match = COOKIE_REGEX.find(header)
            if (match != null) {
                val value = match.groupValues[1]
                if (value.isNotBlank()) {
                    saveSession(value, _username.value ?: "yh")
                } else {
                    clearSession()
                }
            }
        }

        if (response.code == 401 && !original.url.encodedPath.endsWith("/login")) {
            clearSession()
        }

        response
    }

    companion object {
        const val DEFAULT_SERVER_URL = "https://nex11.me"
        private const val PREFS_NAME = "ai_manager_secure_prefs"
        private const val KEY_SERVER_URL = "server_url"
        private const val KEY_SESSION_COOKIE = "ai_session_cookie"
        private const val KEY_USERNAME = "username"
        private const val KEY_DARK_THEME = "dark_theme"
        private val COOKIE_REGEX = Regex("""(?:^|;\s*)ai_session=([^;]*)""")

        fun normalizeServerUrl(raw: String): String {
            val trimmed = raw.trim().removeSuffix("/ai/").removeSuffix("/ai").removeSuffix("/")
            if (trimmed.isBlank()) return DEFAULT_SERVER_URL
            return if (trimmed.startsWith("http://") || trimmed.startsWith("https://")) {
                trimmed
            } else {
                "https://$trimmed"
            }
        }

        fun extractOrigin(url: String): String {
            return try {
                val uri = URI(url)
                val portPart = if (uri.port != -1 && uri.port != 80 && uri.port != 443) ":${uri.port}" else ""
                "${uri.scheme}://${uri.host}$portPart"
            } catch (_: Exception) {
                DEFAULT_SERVER_URL
            }
        }
    }
}
