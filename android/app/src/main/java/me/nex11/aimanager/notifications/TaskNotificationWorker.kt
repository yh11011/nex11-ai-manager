package me.nex11.aimanager.notifications

import android.content.Context
import androidx.work.Constraints
import androidx.work.CoroutineWorker
import androidx.work.ExistingPeriodicWorkPolicy
import androidx.work.NetworkType
import androidx.work.PeriodicWorkRequestBuilder
import androidx.work.WorkManager
import androidx.work.WorkerParameters
import me.nex11.aimanager.data.AiManagerApi
import me.nex11.aimanager.data.AuthSessionStore
import java.util.concurrent.TimeUnit

class TaskNotificationWorker(
    appContext: Context,
    params: WorkerParameters
) : CoroutineWorker(appContext, params) {

    override suspend fun doWork(): Result {
        val store = AuthSessionStore(applicationContext)
        if (store.getSessionCookie().isNullOrBlank()) {
            return Result.success()
        }
        return try {
            val api = AiManagerApi(store)
            PushRegistrationWorker.schedule(applicationContext)
            val tasks = api.listTasks()
            NotificationHelper.inspectAndNotify(applicationContext, store, tasks, initialSync = false)
            Result.success()
        } catch (_: Exception) {
            Result.retry()
        }
    }

    companion object {
        private const val WORK_NAME = "ai_manager_task_poll"

        fun schedule(context: Context) {
            val constraints = Constraints.Builder()
                .setRequiredNetworkType(NetworkType.CONNECTED)
                .build()

            val request = PeriodicWorkRequestBuilder<TaskNotificationWorker>(15, TimeUnit.MINUTES)
                .setConstraints(constraints)
                .build()

            WorkManager.getInstance(context).enqueueUniquePeriodicWork(
                WORK_NAME,
                ExistingPeriodicWorkPolicy.KEEP,
                request
            )
        }
    }
}
