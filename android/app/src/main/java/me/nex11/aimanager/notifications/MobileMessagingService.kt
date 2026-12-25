package me.nex11.aimanager.notifications

import android.content.Context
import androidx.work.CoroutineWorker
import androidx.work.WorkerParameters
import androidx.work.WorkManager
import androidx.work.OneTimeWorkRequestBuilder
import androidx.work.ExistingWorkPolicy
import androidx.work.Constraints
import androidx.work.NetworkType
import com.google.firebase.FirebaseApp
import com.google.firebase.messaging.FirebaseMessaging
import com.google.firebase.messaging.FirebaseMessagingService
import com.google.firebase.messaging.RemoteMessage
import kotlinx.coroutines.suspendCancellableCoroutine
import kotlin.coroutines.resume
import kotlin.coroutines.resumeWithException
import me.nex11.aimanager.data.AuthSessionStore
import me.nex11.aimanager.data.AiManagerApi

class MobileMessagingService : FirebaseMessagingService() {
    override fun onNewToken(token: String) {
        PushRegistrationWorker.schedule(this)
    }

    override fun onMessageReceived(message: RemoteMessage) {
        val store = AuthSessionStore(this)
        if (store.getSessionCookie().isNullOrBlank() || store.pushSubscription() == null ||
            message.data["subscription_id"] != store.pushSubscription()) return
        val taskId = message.data[NotificationHelper.EXTRA_TASK_ID] ?: return
        NotificationHelper.notifyEvent(this, AuthSessionStore(this), taskId,
            message.data["event_id"] ?: taskId)
    }
}

class PushRegistrationWorker(context: Context, params: WorkerParameters) : CoroutineWorker(context, params) {
    override suspend fun doWork(): Result {
        val store = AuthSessionStore(applicationContext)
        if (store.getSessionCookie().isNullOrBlank()) return Result.success()
        if (FirebaseApp.initializeApp(applicationContext) == null) return Result.success()
        return try {
            val token = suspendCancellableCoroutine<String> { continuation ->
                FirebaseMessaging.getInstance().token.addOnCompleteListener { task ->
                    if (continuation.isActive) {
                        if (task.isSuccessful) continuation.resume(task.result)
                        else continuation.resumeWithException(task.exception ?: IllegalStateException("FCM unavailable"))
                    }
                }
            }
            AiManagerApi(store).registerPush(token)
            Result.success()
        } catch (e: kotlinx.coroutines.CancellationException) {
            throw e
        } catch (_: Exception) {
            Result.retry()
        }
    }

    companion object {
        fun schedule(context: Context) {
            WorkManager.getInstance(context).enqueueUniqueWork("mobile_push_registration", ExistingWorkPolicy.KEEP,
                OneTimeWorkRequestBuilder<PushRegistrationWorker>()
                    .setConstraints(Constraints.Builder().setRequiredNetworkType(NetworkType.CONNECTED).build()).build())
        }
    }
}
