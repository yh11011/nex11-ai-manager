package me.nex11.aimanager.ui.screens

import android.content.Intent
import android.provider.Settings
import androidx.compose.foundation.layout.*
import androidx.compose.material3.*
import androidx.compose.runtime.*
import androidx.compose.ui.Modifier
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.unit.dp
import androidx.core.app.NotificationManagerCompat
import kotlinx.coroutines.delay
import kotlinx.coroutines.launch
import me.nex11.aimanager.data.*

@Composable
fun MobileReadinessCard(taskId: String? = null) {
    val context = LocalContext.current
    val scope = rememberCoroutineScope()
    var testResult by remember { mutableStateOf<String?>(null) }
    var status by remember { mutableStateOf("檢查通知與連線中…") }
    var entries by remember { mutableStateOf<Map<String, org.json.JSONObject>>(emptyMap()) }
    LaunchedEffect(taskId) {
        while (true) {
            val store = AuthSessionStore(context)
            status = try {
                val health = AiManagerApi(store).pushStatus()
                when {
                    !NotificationManagerCompat.from(context).areNotificationsEnabled() -> "通知未允許：可能錯過待處理問題"
                    !health.optBoolean("configured") -> "即時推播尚未設定，目前使用輪詢提醒"
                    !health.optBoolean("registered") -> "手機尚未完成推播註冊"
                    else -> "通知已設定 · 連線正常"
                }
            } catch (_: Exception) { "暫時無法同步，已保存的回答會保留" }
            entries = runCatching { AnswerOutbox(context).all().filterValues {
                it.optString("state") != "draft" && it.optString("server") == store.getServerUrl() && it.optString("user") == store.username.value &&
                    (taskId == null || it.optString("task") == taskId)
            } }.getOrDefault(emptyMap())
            entries = entries.mapValues { (_, entry) ->
                if (entry.optString("state") in setOf("server_received", "sending", "check_required")) {
                    runCatching {
                        val receipt = AiManagerApi(store).answerReceipt(entry.getString("task"), entry.getString("request"))
                        entry.put("display_state", when {
                            receipt.optBoolean("resumed") -> "resumed"
                            receipt.optBoolean("agent_received") -> "agent_received"
                            receipt.optBoolean("server_received") -> "server_received"
                            else -> "check_required"
                        })
                    }
                }
                entry
            }
            delay(5000)
        }
    }
    Card(Modifier.fillMaxWidth()) {
        Column(Modifier.padding(12.dp), verticalArrangement = Arrangement.spacedBy(8.dp)) {
            Text(status, style = MaterialTheme.typography.bodySmall)
            if (taskId == null) {
                TextButton(onClick = { scope.launch {
                    testResult = try { AiManagerApi(AuthSessionStore(context)).testPush(); "已提交測試推播，請確認手機是否顯示" }
                    catch (e: Exception) { e.message ?: "測試失敗" }
                } }) { Text("測試通知") }
                testResult?.let { Text(it, style = MaterialTheme.typography.bodySmall) }
                TextButton(onClick = {
                    context.startActivity(Intent(Settings.ACTION_APP_NOTIFICATION_SETTINGS)
                        .putExtra(Settings.EXTRA_APP_PACKAGE, context.packageName))
                }) { Text("通知設定") }
            }
            entries.forEach { (key, entry) ->
                Text(when (entry.optString("display_state", entry.optString("state"))) {
                    "resumed" -> "任務已接續：已有回答後的執行紀錄"
                    "agent_received" -> "AI 已確認接收，等待後續進度"
                    "sending" -> "回答傳送中，請稍候核對送達結果"
                    "queued" -> "回答已保存，等待連線後送出"
                    "server_received" -> "回答已送達伺服器；AI 接收與接續以任務紀錄為準"
                    else -> "回答需要核對：問題可能已變更、已回答或失效"
                }, style = MaterialTheme.typography.bodySmall)
                if (entry.optString("state") == "queued") TextButton(onClick = {
                    AnswerOutbox(context).remove(key)
                    entries = entries - key
                }) { Text("取消排隊") }
            }
        }
    }
}
