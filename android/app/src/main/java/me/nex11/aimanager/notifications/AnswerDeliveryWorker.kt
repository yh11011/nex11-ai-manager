package me.nex11.aimanager.notifications

import android.content.Context
import androidx.work.*
import me.nex11.aimanager.data.*

class AnswerDeliveryWorker(context: Context, params: WorkerParameters) : CoroutineWorker(context, params) {
    override suspend fun doWork(): Result {
        val session = AuthSessionStore(applicationContext)
        if (session.getSessionCookie().isNullOrBlank()) return Result.success()
        val outbox = AnswerOutbox(applicationContext)
        val api = AiManagerApi(session)
        var retry = false
        for ((key, entry) in outbox.all()) {
            if (entry.optString("state") == "sending") {
                entry.put("state", "queued")
                outbox.save(key, entry)
            }
            if (entry.optString("state") != "queued") continue
            if (entry.optString("server") != session.getServerUrl() || entry.optString("user") != session.username.value) continue
            try {
                val snapshot = api.getConversation(entry.getString("task"))
                val request = snapshot.requests.firstOrNull { it.id == entry.getString("request") }
                val version = entry.optString("version")
                if (!AnswerDeliveryPolicy.canReplay(request, version, entry.getString("params"))) {
                    entry.put("state", "check_required")
                    outbox.save(key, entry)
                    continue
                }
                if (session.getSessionCookie().isNullOrBlank()) return Result.success()
                if (!outbox.claim(key)) continue
                api.answerConversationRequest(entry.getString("task"), request!!.id, entry.getJSONObject("result"), version)
                entry.put("state", "server_received")
                outbox.save(key, entry)
            } catch (e: kotlinx.coroutines.CancellationException) {
                throw e
            } catch (e: ApiException) {
                if (e.statusCode in 400..499 && e.statusCode != 429) {
                    entry.put("state", "check_required")
                    outbox.save(key, entry)
                } else { entry.put("state", "queued"); outbox.save(key, entry); retry = true }
            } catch (_: Exception) { entry.put("state", "queued"); outbox.save(key, entry); retry = true }
        }
        return if (retry) Result.retry() else Result.success()
    }
    companion object {
        fun schedule(context: Context) {
            WorkManager.getInstance(context).enqueueUniqueWork("mobile_answer_delivery", ExistingWorkPolicy.APPEND_OR_REPLACE,
                OneTimeWorkRequestBuilder<AnswerDeliveryWorker>()
                    .setConstraints(Constraints.Builder().setRequiredNetworkType(NetworkType.CONNECTED).build()).build())
        }
    }
}
