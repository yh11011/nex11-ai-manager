package me.nex11.aimanager.notifications

import android.Manifest
import android.app.NotificationChannel
import android.app.NotificationManager
import android.app.PendingIntent
import android.content.Context
import android.content.Intent
import android.content.pm.PackageManager
import android.os.Build
import androidx.core.app.NotificationCompat
import androidx.core.app.NotificationManagerCompat
import androidx.core.content.ContextCompat
import me.nex11.aimanager.MainActivity
import me.nex11.aimanager.R
import me.nex11.aimanager.data.AuthSessionStore
import me.nex11.aimanager.data.TaskItem

object NotificationHelper {
    const val CHANNEL_QUESTIONS = "ai_questions"
    const val CHANNEL_REVIEWS = "task_reviews"
    const val CHANNEL_ALERTS = "task_alerts"
    const val EXTRA_TASK_ID = "extra_task_id"

    fun ensureChannels(context: Context) {
        val manager = context.getSystemService(Context.NOTIFICATION_SERVICE) as NotificationManager

        val questionsChannel = NotificationChannel(
            CHANNEL_QUESTIONS,
            "AI 提問與權限確認",
            NotificationManager.IMPORTANCE_HIGH
        ).apply {
            description = "當 Codex 提出問題或要求命令／檔案執行權限時立即通知"
        }

        val reviewsChannel = NotificationChannel(
            CHANNEL_REVIEWS,
            "任務完成待審查",
            NotificationManager.IMPORTANCE_DEFAULT
        ).apply {
            description = "當任務完成並等待本人驗收確認時通知"
        }

        val alertsChannel = NotificationChannel(
            CHANNEL_ALERTS,
            "任務異常與送達提醒",
            NotificationManager.IMPORTANCE_HIGH
        ).apply {
            description = "當任務執行失敗或訊息送達結果待確認時通知"
        }

        manager.createNotificationChannels(listOf(questionsChannel, reviewsChannel, alertsChannel))
    }

    fun inspectAndNotify(
        context: Context,
        sessionStore: AuthSessionStore,
        tasks: List<TaskItem>,
        initialSync: Boolean = false
    ) {
        ensureChannels(context)
        for (task in tasks) {
            val eventSpec = classifyTaskNotification(task)
            val signature = "${task.status}:${task.pendingRequestCount}:${task.uncertainRequestCount}:${task.humanApproved}"
            val previous = sessionStore.getNotifiedState(task.id)

            if (eventSpec == null) {
                sessionStore.setNotifiedState(task.id, signature)
                continue
            }

            if (previous == signature) {
                continue
            }

            sessionStore.setNotifiedState(task.id, signature)
            if (!initialSync) {
                postNotification(
                    context = context,
                    taskId = task.id,
                    channelId = eventSpec.channelId,
                    title = eventSpec.title,
                    body = eventSpec.body
                )
            }
        }
    }

    suspend fun syncAttention(context: Context, store: AuthSessionStore) {
        val api = me.nex11.aimanager.data.AiManagerApi(store)
        var offset = 0
        val currentEvents = mutableSetOf<String>()
        do {
            val page = api.mobileAttention(offset)
            val items = page.getJSONArray("items")
            for (i in 0 until items.length()) {
                val item = items.getJSONObject(i)
                currentEvents.add(item.getString("event_id"))
                notifyEvent(context, store, item.getString("task_id"), item.getString("event_id"))
            }
            offset += items.length()
        } while (offset < page.getInt("total"))
        val manager = context.getSystemService(Context.NOTIFICATION_SERVICE) as NotificationManager
        manager.activeNotifications.forEach { notification ->
            val event = notification.notification.extras.getString("event_id")
            if (event != null && !event.startsWith("test:") && event !in currentEvents) manager.cancel(notification.id)
        }
    }

    @Synchronized
    fun notifyEvent(context: Context, store: AuthSessionStore, taskId: String, eventId: String) {
        if (store.getSessionCookie().isNullOrBlank() || store.getNotifiedState(eventId) == "shown") return
        if (!NotificationManagerCompat.from(context).areNotificationsEnabled()) return
        val manager = context.getSystemService(Context.NOTIFICATION_SERVICE) as NotificationManager
        ensureChannels(context)
        if (manager.getNotificationChannel(CHANNEL_QUESTIONS)?.importance == NotificationManager.IMPORTANCE_NONE) return
        postNotification(context, taskId, CHANNEL_QUESTIONS, "AI 任務需要你處理", "點擊查看問題或送達狀態，回答後讓任務接續。", eventId)
        store.setNotifiedState(eventId, "shown")
    }

    data class NotificationSpec(
        val channelId: String,
        val title: String,
        val body: String
    )

    fun classifyTaskNotification(task: TaskItem): NotificationSpec? {
        val name = task.effectiveTitle
        return when {
            task.pendingRequestCount > 0 -> NotificationSpec(
                channelId = CHANNEL_QUESTIONS,
                title = "等待回覆：$name",
                body = if (task.pendingRequestCount > 0) {
                    "AI 有 ${task.pendingRequestCount} 則提問或權限請求等待你決定"
                } else {
                    "任務正在等待你的回覆或指示"
                }
            )
            task.uncertainRequestCount > 0 -> NotificationSpec(
                channelId = CHANNEL_ALERTS,
                title = "回覆結果待確認：$name",
                body = "有 ${task.uncertainRequestCount} 則 AI 提問的送達狀態需確認"
            )
            task.status == "failed" -> NotificationSpec(
                channelId = CHANNEL_ALERTS,
                title = "任務執行失敗：$name",
                body = task.error?.take(120) ?: "點擊查看錯誤原因或接續執行"
            )
            task.status in setOf("waiting_review", "delivered", "waiting_input") && !task.humanApproved -> NotificationSpec(
                channelId = CHANNEL_REVIEWS,
                title = "完成待驗收：$name",
                body = "AI 已完成回合交付，點擊檢視結果並點選「本人驗收確認」"
            )
            else -> null
        }
    }

    fun postNotification(
        context: Context,
        taskId: String,
        channelId: String,
        title: String,
        body: String,
        eventId: String? = null
    ) {
        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.TIRAMISU) {
            val granted = ContextCompat.checkSelfPermission(
                context,
                Manifest.permission.POST_NOTIFICATIONS
            ) == PackageManager.PERMISSION_GRANTED
            if (!granted) return
        }

        val intent = Intent(context, MainActivity::class.java).apply {
            flags = Intent.FLAG_ACTIVITY_SINGLE_TOP or Intent.FLAG_ACTIVITY_CLEAR_TOP
            putExtra(EXTRA_TASK_ID, taskId)
            putExtra("event_id", eventId)
        }

        val pendingIntent = PendingIntent.getActivity(
            context,
            (eventId ?: taskId).hashCode(),
            intent,
            PendingIntent.FLAG_UPDATE_CURRENT or PendingIntent.FLAG_IMMUTABLE
        )

        val notification = NotificationCompat.Builder(context, channelId)
            .setSmallIcon(R.drawable.ic_launcher_foreground)
            .setContentTitle(title)
            .setContentText(body)
            .setStyle(NotificationCompat.BigTextStyle().bigText(body))
            .setPriority(
                if (channelId == CHANNEL_REVIEWS) NotificationCompat.PRIORITY_DEFAULT
                else NotificationCompat.PRIORITY_HIGH
            )
            .addExtras(android.os.Bundle().apply { putString("event_id", eventId) })
            .setAutoCancel(true)
            .setContentIntent(pendingIntent)
            .build()

        NotificationManagerCompat.from(context).notify((eventId ?: taskId).hashCode(), notification)
    }
}
