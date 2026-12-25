package me.nex11.aimanager.data

import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.withContext
import okhttp3.MediaType.Companion.toMediaType
import okhttp3.OkHttpClient
import okhttp3.Request
import okhttp3.RequestBody.Companion.toRequestBody
import org.json.JSONArray
import org.json.JSONObject
import java.io.IOException
import java.net.URLEncoder
import java.util.concurrent.TimeUnit

class ApiException(val statusCode: Int, message: String) : IOException(message)

class AiManagerApi(val sessionStore: AuthSessionStore) {

    val httpClient: OkHttpClient = OkHttpClient.Builder()
        .addInterceptor(sessionStore.createAuthInterceptor())
        .connectTimeout(15, TimeUnit.SECONDS)
        .readTimeout(35, TimeUnit.SECONDS)
        .writeTimeout(35, TimeUnit.SECONDS)
        .build()

    val streamClient: OkHttpClient = httpClient.newBuilder()
        .readTimeout(0, TimeUnit.MILLISECONDS)
        .followRedirects(false)
        .followSslRedirects(false)
        .retryOnConnectionFailure(true)
        .build()

    private fun apiUrl(path: String): String {
        val base = sessionStore.getServerUrl().trimEnd('/')
        val cleanPath = if (path.startsWith("/")) path else "/$path"
        return "$base/ai/api$cleanPath"
    }

    private suspend fun requestJson(
        method: String,
        path: String,
        bodyObj: JSONObject? = null
    ): String = withContext(Dispatchers.IO) {
        val mediaType = "application/json; charset=utf-8".toMediaType()
        val reqBody = when {
            bodyObj != null -> bodyObj.toString().toRequestBody(mediaType)
            method in setOf("POST", "PUT") -> "{}".toRequestBody(mediaType)
            else -> null
        }
        val req = Request.Builder()
            .url(apiUrl(path))
            .method(method, reqBody)
            .build()

        httpClient.newCall(req).execute().use { resp ->
            val text = resp.body?.string() ?: ""
            if (!resp.isSuccessful) {
                val detail = try {
                    val errJson = JSONObject(text)
                    val d = errJson.opt("detail")
                    when (d) {
                        is String -> d
                        is JSONArray -> (0 until d.length()).joinToString("; ") {
                            d.optJSONObject(it)?.optString("msg") ?: d.optString(it)
                        }
                        else -> text.ifBlank { "HTTP ${resp.code}" }
                    }
                } catch (_: Exception) {
                    text.ifBlank { "HTTP ${resp.code}" }
                }
                throw ApiException(resp.code, detail)
            }
            text
        }
    }

    suspend fun login(username: String, password: String): String {
        val payload = JSONObject()
            .put("username", username.trim())
            .put("password", password)
        val raw = requestJson("POST", "/login", payload)
        val json = JSONObject(raw)
        return json.optString("username", username.trim())
    }

    suspend fun mobileAttention(offset: Int = 0): JSONObject = JSONObject(requestJson("GET", "/mobile/attention?offset=$offset"))
    suspend fun answerWorkbench(taskId: String, requestId: String, result: JSONObject) {
        requestJson("POST", "/tasks/$taskId/workbench-requests/$requestId/answer", JSONObject().put("result", result))
    }
    suspend fun answerReceipt(taskId: String, requestId: String): JSONObject =
        JSONObject(requestJson("GET", "/mobile/tasks/$taskId/answers/$requestId"))
    suspend fun testPush() { requestJson("POST", "/mobile/push/test") }
    suspend fun pushStatus(): JSONObject = JSONObject(requestJson("GET", "/mobile/push/status"))

    suspend fun registerPush(token: String) {
        val response = JSONObject(requestJson("POST", "/mobile/push", JSONObject().put("token", token).put("installation_id", sessionStore.installationId())))
        sessionStore.setPushSubscription(response.getString("subscription_id"))
    }

    suspend fun logout() {
        try {
            requestJson("DELETE", "/mobile/push")
            requestJson("POST", "/logout")
        } finally {
            sessionStore.clearSession()
        }
    }

    suspend fun checkMe(): Boolean {
        return try {
            val raw = requestJson("GET", "/me")
            val json = JSONObject(raw)
            val user = json.optString("username", "yh")
            val cookie = sessionStore.getSessionCookie()
            if (!cookie.isNullOrBlank()) {
                sessionStore.saveSession(cookie, user)
            }
            true
        } catch (_: Exception) {
            false
        }
    }

    suspend fun listTasks(): List<TaskItem> {
        val raw = requestJson("GET", "/tasks")
        return JSONArray(raw).toList(TaskItem::fromJson)
    }

    suspend fun getTask(taskId: String): TaskItem {
        val raw = requestJson("GET", "/tasks/$taskId")
        return TaskItem.fromJson(JSONObject(raw))
    }

    suspend fun getTaskEvents(taskId: String, after: Long = 0L): List<TaskEvent> {
        val raw = requestJson("GET", "/tasks/$taskId/events?after=$after")
        return JSONArray(raw).toList(TaskEvent::fromJson)
    }

    suspend fun createTaskFromPreset(
        prompt: String,
        cwd: String,
        title: String? = null,
        presetId: String? = null,
        codexMode: String = "direct",
        interactive: Boolean? = null
    ): TaskItem {
        val body = JSONObject()
            .put("prompt", prompt)
            .put("cwd", cwd)
            .put("codex_mode", codexMode)
        if (!title.isNullOrBlank()) body.put("title", title.trim())
        if (!presetId.isNullOrBlank()) body.put("preset_id", presetId)
        if (interactive != null) body.put("interactive", interactive)
        val raw = requestJson("POST", "/tasks/from-preset", body)
        return TaskItem.fromJson(JSONObject(raw))
    }

    suspend fun createCustomTask(
        prompt: String,
        machine: String,
        cwd: String,
        provider: String = "codex",
        title: String? = null,
        codexMode: String = "direct",
        codexModel: String? = null,
        codexEffort: String? = null,
        agyModel: String? = null,
        agyEffort: String? = null,
        review: Boolean = false,
        backup: Boolean = true,
        interactive: Boolean? = null
    ): TaskItem {
        val body = JSONObject()
            .put("prompt", prompt)
            .put("machine", machine)
            .put("cwd", cwd)
            .put("provider", provider)
            .put("codex_mode", codexMode)
            .put("discussion", provider == "both")
            .put("review", review)
            .put("backup", backup)
        if (!title.isNullOrBlank()) body.put("title", title.trim())
        if (!codexModel.isNullOrBlank()) body.put("codex_model", codexModel)
        if (!codexEffort.isNullOrBlank()) body.put("codex_effort", codexEffort)
        if (!agyModel.isNullOrBlank()) body.put("agy_model", agyModel)
        if (!agyEffort.isNullOrBlank()) body.put("agy_effort", agyEffort)
        if (interactive != null) body.put("interactive", interactive)
        val raw = requestJson("POST", "/tasks", body)
        return TaskItem.fromJson(JSONObject(raw))
    }

    suspend fun approveTask(taskId: String): TaskItem {
        val raw = requestJson("POST", "/tasks/$taskId/approve")
        return TaskItem.fromJson(JSONObject(raw))
    }

    suspend fun cancelTask(taskId: String) {
        requestJson("POST", "/tasks/$taskId/cancel")
    }

    suspend fun resumeTask(taskId: String) {
        requestJson("POST", "/tasks/$taskId/resume")
    }

    suspend fun postTaskComment(taskId: String, message: String) {
        val body = JSONObject().put("message", message)
        requestJson("POST", "/tasks/$taskId/comments", body)
    }

    suspend fun getConversation(taskId: String): ConversationSnapshot {
        val raw = requestJson("GET", "/tasks/$taskId/conversation")
        return ConversationSnapshot.fromJson(taskId, JSONObject(raw))
    }

    suspend fun sendConversationMessage(
        taskId: String,
        text: String,
        clientId: String
    ): JSONObject {
        val body = JSONObject()
            .put("text", text)
            .put("client_id", clientId)
        val raw = requestJson("POST", "/tasks/$taskId/messages", body)
        return JSONObject(raw)
    }

    suspend fun sendSlashCommand(
        taskId: String,
        text: String,
        clientId: String,
        confirmed: Boolean = false
    ): JSONObject {
        val body = JSONObject()
            .put("text", text)
            .put("client_id", clientId)
            .put("confirmed", confirmed)
        val raw = requestJson("POST", "/tasks/$taskId/commands", body)
        return JSONObject(raw)
    }

    suspend fun updateConversationSettings(
        taskId: String,
        mode: String,
        model: String?,
        effort: String?,
        applyWhen: String = "next_turn"
    ): JSONObject {
        val body = JSONObject()
            .put("mode", mode)
            .put("apply_when", applyWhen)
        if (!model.isNullOrBlank()) body.put("model", model)
        if (!effort.isNullOrBlank()) body.put("effort", effort)
        val raw = requestJson("PUT", "/tasks/$taskId/conversation/settings", body)
        return JSONObject(raw)
    }

    suspend fun answerConversationRequest(
        taskId: String,
        requestId: String,
        resultObj: JSONObject,
        expectedVersion: String? = null
    ): ConversationRequestItem {
        val body = JSONObject().put("result", resultObj)
        if (expectedVersion != null) body.put("expected_version", expectedVersion)
        val raw = requestJson("POST", "/tasks/$taskId/conversation/requests/$requestId/answer", body)
        return ConversationRequestItem.fromJson(JSONObject(raw))
    }

    suspend fun controlConversation(taskId: String, action: String): JSONObject {
        val raw = requestJson("POST", "/tasks/$taskId/conversation/$action")
        return JSONObject(raw)
    }

    suspend fun listSlashCommands(taskId: String? = null): List<SlashCommandOption> {
        val q = if (!taskId.isNullOrBlank()) {
            "?context=conversation&task_id=${URLEncoder.encode(taskId, "UTF-8")}"
        } else {
            "?context=create"
        }
        val raw = requestJson("GET", "/commands$q")
        val obj = JSONObject(raw)
        return obj.optJSONArray("commands").toList(SlashCommandOption::fromJson)
    }

    suspend fun listCodexModels(): List<CodexModelOption> {
        val raw = requestJson("GET", "/codex/models")
        val obj = JSONObject(raw)
        return obj.optJSONArray("models").toList(CodexModelOption::fromJson)
    }

    suspend fun listDesktopJobs(taskId: String): List<DesktopJobItem> {
        val raw = requestJson("GET", "/tasks/$taskId/desktop-jobs")
        return JSONArray(raw).toList(DesktopJobItem::fromJson)
    }

    suspend fun listWorkspaces(machine: String = "vps"): List<WorkspaceOption> {
        val encoded = URLEncoder.encode(machine, "UTF-8")
        val raw = requestJson("GET", "/workspaces?machine=$encoded")
        return JSONArray(raw).toList(WorkspaceOption::fromJson)
    }

    suspend fun listPresets(): List<AiPresetItem> {
        val raw = requestJson("GET", "/presets")
        return JSONArray(raw).toList(AiPresetItem::fromJson)
    }

    suspend fun savePreset(
        presetId: String?,
        name: String,
        provider: String,
        machine: String,
        codexModel: String?,
        codexEffort: String?,
        review: Boolean,
        backup: Boolean,
        isDefault: Boolean
    ): AiPresetItem {
        val body = JSONObject()
            .put("name", name.trim())
            .put("provider", provider)
            .put("machine", machine)
            .put("review", review)
            .put("backup", backup)
            .put("is_default", isDefault)
        if (!codexModel.isNullOrBlank()) body.put("codex_model", codexModel)
        if (!codexEffort.isNullOrBlank()) body.put("codex_effort", codexEffort)
        val raw = if (presetId.isNullOrBlank()) {
            requestJson("POST", "/presets", body)
        } else {
            requestJson("PUT", "/presets/$presetId", body)
        }
        return AiPresetItem.fromJson(JSONObject(raw))
    }

    suspend fun deletePreset(presetId: String) {
        requestJson("DELETE", "/presets/$presetId")
    }

    suspend fun getUiPreferences(): String {
        val raw = requestJson("GET", "/preferences")
        return JSONObject(raw).optString("model_switch_default", "next_turn")
    }

    suspend fun saveUiPreferences(modelSwitchDefault: String): String {
        val body = JSONObject().put("model_switch_default", modelSwitchDefault)
        val raw = requestJson("PUT", "/preferences", body)
        return JSONObject(raw).optString("model_switch_default", modelSwitchDefault)
    }

    suspend fun listProjects(): List<ProjectItem> {
        val raw = requestJson("GET", "/projects")
        return JSONArray(raw).toList(ProjectItem::fromJson)
    }

    suspend fun createProjectDraft(title: String, idea: String): ProjectItem {
        val body = JSONObject()
            .put("title", title.trim())
            .put("idea", idea.trim())
        val raw = requestJson("POST", "/projects", body)
        return ProjectItem.fromJson(JSONObject(raw))
    }

    suspend fun updateProjectDraft(projectId: String, title: String, idea: String): ProjectItem {
        val body = JSONObject()
            .put("title", title.trim())
            .put("idea", idea.trim())
        val raw = requestJson("PUT", "/projects/$projectId", body)
        return ProjectItem.fromJson(JSONObject(raw))
    }

    suspend fun publishProject(
        projectId: String,
        machine: String,
        cwd: String,
        simplePresetId: String,
        difficultPresetId: String
    ): ProjectItem {
        val body = JSONObject()
            .put("machine", machine)
            .put("cwd", cwd)
            .put("simple_preset_id", simplePresetId)
            .put("difficult_preset_id", difficultPresetId)
        val raw = requestJson("POST", "/projects/$projectId/publish", body)
        return ProjectItem.fromJson(JSONObject(raw))
    }

    suspend fun approveProjectDirection(projectId: String): ProjectItem {
        val raw = requestJson("POST", "/projects/$projectId/approve-direction")
        return ProjectItem.fromJson(JSONObject(raw))
    }

    suspend fun reviseProjectDirection(projectId: String, note: String): ProjectItem {
        val body = JSONObject().put("note", note.trim())
        val raw = requestJson("POST", "/projects/$projectId/revise-direction", body)
        return ProjectItem.fromJson(JSONObject(raw))
    }

    suspend fun resolveProject(projectId: String, action: String, note: String): ProjectItem {
        val body = JSONObject()
            .put("action", action)
            .put("note", note.trim())
        val raw = requestJson("POST", "/projects/$projectId/resolve", body)
        return ProjectItem.fromJson(JSONObject(raw))
    }

    suspend fun listSchedules(): List<ScheduleItem> {
        val raw = requestJson("GET", "/schedules")
        return JSONArray(raw).toList(ScheduleItem::fromJson)
    }

    suspend fun createSchedule(
        title: String,
        prompt: String,
        cron: String,
        timezone: String,
        presetId: String,
        cwd: String
    ): ScheduleItem {
        val body = JSONObject()
            .put("title", title.trim())
            .put("prompt", prompt.trim())
            .put("cron", cron.trim())
            .put("timezone", timezone.trim())
            .put("preset_id", presetId)
            .put("cwd", cwd.trim())
        val raw = requestJson("POST", "/schedules", body)
        return ScheduleItem.fromJson(JSONObject(raw))
    }

    suspend fun disableSchedule(scheduleId: String) {
        requestJson("POST", "/schedules/$scheduleId/disable")
    }

    suspend fun listScheduleRuns(scheduleId: String): List<ScheduleRunItem> {
        val raw = requestJson("GET", "/schedules/$scheduleId/runs")
        return JSONArray(raw).toList(ScheduleRunItem::fromJson)
    }

    suspend fun listExternalRecords(): List<ExternalRecordItem> {
        val raw = requestJson("GET", "/external-records")
        return JSONArray(raw).toList(ExternalRecordItem::fromJson)
    }

    suspend fun listExternalEntries(recordId: String): List<ExternalEntryItem> {
        val raw = requestJson("GET", "/external-records/$recordId/entries?after_seq=0&limit=200")
        val obj = JSONObject(raw)
        return obj.optJSONArray("entries").toList(ExternalEntryItem::fromJson)
    }

    suspend fun listMachines(): List<MachineStatusItem> {
        val raw = requestJson("GET", "/machines")
        return JSONArray(raw).toList(MachineStatusItem::fromJson)
    }

    suspend fun enableDesktopMachine(name: String) {
        requestJson("POST", "/desktop/machines/$name/enable")
    }

    suspend fun disableMachine(name: String) {
        requestJson("POST", "/machines/$name/disable")
    }

    suspend fun approveCliDevice(code: String) {
        val clean = code.trim()
        requestJson("POST", "/device/$clean/approve")
    }

    suspend fun getToolsInventory(): Map<String, String> {
        val raw = requestJson("GET", "/tools")
        val arr = JSONArray(raw)
        val result = linkedMapOf<String, String>()
        for (i in 0 until arr.length()) {
            val item = arr.optJSONObject(i) ?: continue
            result[item.optString("machine", "unknown")] = item.optString("markdown", "")
        }
        return result
    }

    suspend fun getQuota(refresh: Boolean = false): QuotaSummary {
        val raw = requestJson("GET", if (refresh) "/quota" else "/quota/history")
        return if (refresh) {
            QuotaSummary.fromJson(JSONObject(raw))
        } else {
            val arr = JSONArray(raw)
            if (arr.length() > 0) {
                QuotaSummary.fromJson(arr.getJSONObject(0))
            } else {
                QuotaSummary(0L, null, "尚無額度紀錄，請點擊手動查詢", emptyList())
            }
        }
    }

    suspend fun getQuotaHistory(): List<QuotaSummary> {
        val raw = requestJson("GET", "/quota/history")
        return JSONArray(raw).toList(QuotaSummary::fromJson)
    }

    suspend fun getMobileRelease(): MobileReleaseInfo {
        return try {
            val raw = requestJson("GET", "/mobile/release")
            MobileReleaseInfo.fromJson(JSONObject(raw))
        } catch (_: Exception) {
            MobileReleaseInfo(false, null, null, 0L, null, null)
        }
    }

    fun artifactDownloadUrl(artifactId: String): String = apiUrl("/desktop/artifacts/$artifactId")

    fun mobileApkDownloadUrl(): String = apiUrl("/mobile/apk")
}
