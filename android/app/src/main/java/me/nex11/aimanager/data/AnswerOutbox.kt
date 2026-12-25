package me.nex11.aimanager.data

import android.content.Context
import androidx.security.crypto.EncryptedSharedPreferences
import androidx.security.crypto.MasterKeys
import org.json.JSONObject

/** Durable answers are stored only in encrypted preferences; no plaintext fallback. */
class AnswerOutbox(context: Context) {
    private val prefs = EncryptedSharedPreferences.create("mobile_answers", MasterKeys.getOrCreate(MasterKeys.AES256_GCM_SPEC),
        context.applicationContext, EncryptedSharedPreferences.PrefKeyEncryptionScheme.AES256_SIV,
        EncryptedSharedPreferences.PrefValueEncryptionScheme.AES256_GCM)
    fun save(id: String, value: JSONObject) { check(prefs.edit().putString(id, value.toString()).commit()) }
    fun remove(id: String) = synchronized(lock) {
        val entry = prefs.getString(id, null)?.let { JSONObject(it) }
        if (entry?.optString("state") != "sending") prefs.edit().remove(id).commit()
    }
    fun enqueue(id: String, entry: JSONObject): Boolean = synchronized(lock) {
        if (prefs.contains(id)) return@synchronized false
        save(id, entry)
        true
    }
    fun claim(id: String): Boolean = synchronized(lock) {
        val entry = prefs.getString(id, null)?.let { JSONObject(it) } ?: return@synchronized false
        if (entry.optString("state") != "queued") return@synchronized false
        save(id, entry.put("state", "sending"))
        true
    }
    companion object { private val lock = Any() }
    fun all(): Map<String, JSONObject> = prefs.all.mapNotNull { (key, value) ->
        runCatching { key to JSONObject(value as String) }.getOrNull()
    }.toMap()
    fun clear() { prefs.edit().clear().commit() }
}
