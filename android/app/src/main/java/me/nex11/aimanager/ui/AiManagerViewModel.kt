package me.nex11.aimanager.ui

import android.app.Application
import androidx.lifecycle.AndroidViewModel
import androidx.lifecycle.viewModelScope
import kotlinx.coroutines.delay
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.StateFlow
import kotlinx.coroutines.flow.asStateFlow
import kotlinx.coroutines.isActive
import kotlinx.coroutines.launch
import me.nex11.aimanager.data.AiManagerApi
import me.nex11.aimanager.data.AiPresetItem
import me.nex11.aimanager.data.AuthSessionStore
import me.nex11.aimanager.data.CodexModelOption
import me.nex11.aimanager.data.ConversationSnapshot
import me.nex11.aimanager.data.DesktopJobItem
import me.nex11.aimanager.data.ExternalEntryItem
import me.nex11.aimanager.data.ExternalRecordItem
import me.nex11.aimanager.data.MachineStatusItem
import me.nex11.aimanager.data.MobileReleaseInfo
import me.nex11.aimanager.data.ProjectItem
import me.nex11.aimanager.data.QuotaSummary
import me.nex11.aimanager.data.ScheduleItem
import me.nex11.aimanager.data.ScheduleRunItem
import me.nex11.aimanager.data.SlashCommandOption
import me.nex11.aimanager.data.SseConversationClient
import me.nex11.aimanager.data.TaskEvent
import me.nex11.aimanager.data.TaskItem
import me.nex11.aimanager.data.WorkspaceOption
import me.nex11.aimanager.notifications.NotificationHelper
import me.nex11.aimanager.util.ArtifactDownloader
import me.nex11.aimanager.util.DownloadedArtifact
import org.json.JSONArray
import org.json.JSONObject
import java.util.UUID

class AiManagerViewModel(application: Application) : AndroidViewModel(application) {
    val sessionStore = AuthSessionStore(application)
    val api = AiManagerApi(sessionStore)

    private val _tasks = MutableStateFlow<List<TaskItem>>(emptyList())
    val tasks: StateFlow<List<TaskItem>> = _tasks.asStateFlow()

    private val _machines = MutableStateFlow<List<MachineStatusItem>>(emptyList())
    val machines: StateFlow<List<MachineStatusItem>> = _machines.asStateFlow()

    private val _workspacesByMachine = MutableStateFlow<Map<String, List<WorkspaceOption>>>(emptyMap())
    val workspacesByMachine: StateFlow<Map<String, List<WorkspaceOption>>> = _workspacesByMachine.asStateFlow()

    private val _presets = MutableStateFlow<List<AiPresetItem>>(emptyList())
    val presets: StateFlow<List<AiPresetItem>> = _presets.asStateFlow()

    private val _codexModels = MutableStateFlow<List<CodexModelOption>>(emptyList())
    val codexModels: StateFlow<List<CodexModelOption>> = _codexModels.asStateFlow()

    private val _slashCommands = MutableStateFlow<List<SlashCommandOption>>(emptyList())
    val slashCommands: StateFlow<List<SlashCommandOption>> = _slashCommands.asStateFlow()

    private val _projects = MutableStateFlow<List<ProjectItem>>(emptyList())
    val projects: StateFlow<List<ProjectItem>> = _projects.asStateFlow()

    private val _schedules = MutableStateFlow<List<ScheduleItem>>(emptyList())
    val schedules: StateFlow<List<ScheduleItem>> = _schedules.asStateFlow()

    private val _scheduleRuns = MutableStateFlow<Map<String, List<ScheduleRunItem>>>(emptyMap())
    val scheduleRuns: StateFlow<Map<String, List<ScheduleRunItem>>> = _scheduleRuns.asStateFlow()

    private val _externalRecords = MutableStateFlow<List<ExternalRecordItem>>(emptyList())
    val externalRecords: StateFlow<List<ExternalRecordItem>> = _externalRecords.asStateFlow()

    private val _externalEntries = MutableStateFlow<Map<String, List<ExternalEntryItem>>>(emptyMap())
    val externalEntries: StateFlow<Map<String, List<ExternalEntryItem>>> = _externalEntries.asStateFlow()

    private val _quota = MutableStateFlow<QuotaSummary?>(null)
    val quota: StateFlow<QuotaSummary?> = _quota.asStateFlow()

    private val _quotaHistory = MutableStateFlow<List<QuotaSummary>>(emptyList())
    val quotaHistory: StateFlow<List<QuotaSummary>> = _quotaHistory.asStateFlow()

    private val _toolsInventory = MutableStateFlow<Map<String, String>>(emptyMap())
    val toolsInventory: StateFlow<Map<String, String>> = _toolsInventory.asStateFlow()

    private val _mobileRelease = MutableStateFlow<MobileReleaseInfo?>(null)
    val mobileRelease: StateFlow<MobileReleaseInfo?> = _mobileRelease.asStateFlow()

    private val _modelSwitchDefault = MutableStateFlow("next_turn")
    val modelSwitchDefault: StateFlow<String> = _modelSwitchDefault.asStateFlow()

    val selectedRequestId = MutableStateFlow<String?>(null)

    private val _selectedTaskId = MutableStateFlow<String?>(null)
    val selectedTaskId: StateFlow<String?> = _selectedTaskId.asStateFlow()

    private val _selectedTask = MutableStateFlow<TaskItem?>(null)
    val selectedTask: StateFlow<TaskItem?> = _selectedTask.asStateFlow()

    private val _selectedTaskEvents = MutableStateFlow<List<TaskEvent>>(emptyList())
    val selectedTaskEvents: StateFlow<List<TaskEvent>> = _selectedTaskEvents.asStateFlow()

    private val _selectedDesktopJobs = MutableStateFlow<List<DesktopJobItem>>(emptyList())
    val selectedDesktopJobs: StateFlow<List<DesktopJobItem>> = _selectedDesktopJobs.asStateFlow()

    private val _conversation = MutableStateFlow<ConversationSnapshot?>(null)
    val conversation: StateFlow<ConversationSnapshot?> = _conversation.asStateFlow()

    private val _sseConnected = MutableStateFlow(false)
    val sseConnected: StateFlow<Boolean> = _sseConnected.asStateFlow()

    private val _isLoading = MutableStateFlow(false)
    val isLoading: StateFlow<Boolean> = _isLoading.asStateFlow()

    private val _bannerMessage = MutableStateFlow<String?>(null)
    val bannerMessage: StateFlow<String?> = _bannerMessage.asStateFlow()

    private val _downloadProgress = MutableStateFlow<Float?>(null)
    val downloadProgress: StateFlow<Float?> = _downloadProgress.asStateFlow()


    private var hasCompletedInitialSync = false

    private val sseClient = SseConversationClient(
        api = api,
        scope = viewModelScope,
        onSnapshotUpdated = { snap -> if (_selectedTaskId.value == snap.taskId) _conversation.value = snap },
        onConnectionStateChanged = { connected -> _sseConnected.value = connected }
    )

    init {
        viewModelScope.launch {
            sessionStore.isLoggedIn.collect { loggedIn ->
                if (loggedIn) {
                    me.nex11.aimanager.notifications.PushRegistrationWorker.schedule(getApplication())
                    refreshAll(isInitial = !hasCompletedInitialSync)
                    hasCompletedInitialSync = true
                    _selectedTaskId.value?.let { openTask(it, selectedRequestId.value) }
                } else {
                    sseClient.stop()
                    _tasks.value = emptyList()
                    _conversation.value = null
                    _selectedTask.value = null
                }
            }
        }

        // Periodic 5-second foreground refresh
        viewModelScope.launch {
            while (isActive) {
                delay(5000)
                if (sessionStore.isLoggedIn.value) {
                    refreshTasksAndActiveDetail()
                }
            }
        }
    }

    fun showMessage(msg: String?) {
        _bannerMessage.value = msg
    }

    fun login(serverUrl: String, username: String, password: String, onSuccess: () -> Unit) {
        viewModelScope.launch {
            _isLoading.value = true
            _bannerMessage.value = null
            try {
                if (AuthSessionStore.normalizeServerUrl(serverUrl) != sessionStore.getServerUrl() ||
                    username != sessionStore.username.value) {
                    me.nex11.aimanager.data.AnswerOutbox(getApplication()).clear()
                }
                sessionStore.setServerUrl(serverUrl)
                api.login(username, password)
                onSuccess()
            } catch (e: Exception) {
                _bannerMessage.value = "登入失敗：${e.message ?: "請檢查帳號密碼與網址"}"
            } finally {
                _isLoading.value = false
            }
        }
    }

    fun logout() {
        viewModelScope.launch {
            sseClient.stop()
            me.nex11.aimanager.data.AnswerOutbox(getApplication()).clear()
            api.logout()
        }
    }

    fun refreshAll(isInitial: Boolean = false) {
        viewModelScope.launch {
            _isLoading.value = true
            try {
                val taskList = withAttentionTasks(api.listTasks())
                _tasks.value = taskList
                NotificationHelper.syncAttention(getApplication(), sessionStore)

                launch { runCatching { _machines.value = api.listMachines() } }
                launch { runCatching { _presets.value = api.listPresets() } }
                launch { runCatching { _codexModels.value = api.listCodexModels() } }
                launch { runCatching { _slashCommands.value = api.listSlashCommands() } }
                launch { runCatching { _projects.value = api.listProjects() } }
                launch { runCatching { _schedules.value = api.listSchedules() } }
                launch { runCatching { _externalRecords.value = api.listExternalRecords() } }
                launch { runCatching { _quota.value = api.getQuota(refresh = false) } }
                launch { runCatching { _mobileRelease.value = api.getMobileRelease() } }
                launch { runCatching { _modelSwitchDefault.value = api.getUiPreferences() } }
                loadWorkspacesForMachine("vps")
            } catch (e: Exception) {
                if (isInitial) {
                    _bannerMessage.value = "同步資料失敗：${e.message}"
                }
            } finally {
                _isLoading.value = false
            }
        }
    }

    private suspend fun withAttentionTasks(recent: List<TaskItem>): List<TaskItem> {
        val tasks = recent.associateBy { it.id }.toMutableMap()
        var offset = 0
        do {
            val page = api.mobileAttention(offset)
            val items = page.getJSONArray("items")
            for (i in 0 until items.length()) {
                val taskId = items.getJSONObject(i).getString("task_id")
                if (taskId !in tasks) tasks[taskId] = api.getTask(taskId)
            }
            offset += items.length()
        } while (offset < page.getInt("total"))
        return tasks.values.toList()
    }

    private suspend fun refreshTasksAndActiveDetail() {
        try {
            val taskList = withAttentionTasks(api.listTasks())
            _tasks.value = taskList
            NotificationHelper.syncAttention(getApplication(), sessionStore)
            val activeId = _selectedTaskId.value
            if (!activeId.isNullOrBlank()) {
                val detail = api.getTask(activeId)
                _selectedTask.value = detail
                _selectedTaskEvents.value = api.getTaskEvents(activeId)
                _selectedDesktopJobs.value = api.listDesktopJobs(activeId)
                if (detail.interactive && !_sseConnected.value) {
                    runCatching {
                        val snap = api.getConversation(activeId)
                        sseClient.setSnapshot(snap)
                    }
                }
            }
        } catch (_: Exception) {
        }
    }

    fun loadWorkspacesForMachine(machine: String) {
        viewModelScope.launch {
            runCatching {
                val list = api.listWorkspaces(machine)
                _workspacesByMachine.value = _workspacesByMachine.value + (machine to list)
            }
        }
    }

    fun openTask(taskId: String, requestId: String? = null) {
        selectedRequestId.value = requestId
        _selectedTaskId.value = taskId
        val cached = _tasks.value.firstOrNull { it.id == taskId }
        _selectedTask.value = cached
        _conversation.value = null
        _selectedTaskEvents.value = emptyList()
        _selectedDesktopJobs.value = emptyList()

        if (!sessionStore.isLoggedIn.value) return
        viewModelScope.launch {
            try {
                val detail = api.getTask(taskId)
                if (_selectedTaskId.value != taskId) return@launch
                _selectedTask.value = detail
                launch { runCatching { _selectedTaskEvents.value = api.getTaskEvents(taskId) } }
                launch { runCatching { _selectedDesktopJobs.value = api.listDesktopJobs(taskId) } }
                launch { runCatching { _slashCommands.value = api.listSlashCommands(taskId) } }

                if (detail.interactive) {
                    val snap = api.getConversation(taskId)
                    sseClient.setSnapshot(snap)
                    sseClient.start(taskId, snap)
                } else {
                    sseClient.stop()
                }
            } catch (e: Exception) {
                _bannerMessage.value = "載入任務失敗：${e.message}"
            }
        }
    }

    fun closeTaskDetail() {
        sseClient.stop()
        _selectedTaskId.value = null
        _selectedTask.value = null
        _conversation.value = null
    }

    fun sendMessageOrCommand(
        taskId: String,
        text: String,
        desiredMode: String?,
        desiredModel: String?,
        desiredEffort: String?,
        applyWhen: String,
        onSent: () -> Unit
    ) {
        val clean = text.trim()
        if (clean.isBlank()) return
        val clientId = sessionStore.messageClientId(taskId, clean)

        viewModelScope.launch {
            try {
                // Step 1: Confirm conversation settings if changed before sending message
                val snap = _conversation.value
                if (snap != null && desiredMode != null) {
                    val currentEffectiveMode = snap.pendingSettings?.mode ?: snap.mode
                    val currentEffectiveModel = snap.pendingSettings?.model ?: snap.model
                    val currentEffectiveEffort = snap.pendingSettings?.effort ?: snap.effort
                    if (desiredMode != currentEffectiveMode ||
                        (!desiredModel.isNullOrBlank() && desiredModel != currentEffectiveModel) ||
                        (!desiredEffort.isNullOrBlank() && desiredEffort != currentEffectiveEffort)
                    ) {
                        api.updateConversationSettings(
                            taskId = taskId,
                            mode = desiredMode,
                            model = desiredModel,
                            effort = desiredEffort,
                            applyWhen = applyWhen
                        )
                    }
                }

                // Step 2: Send slash command or conversation message
                val task = _selectedTask.value
                if (task != null && !task.interactive) {
                    api.postTaskComment(taskId, clean)
                } else if (clean.startsWith("/")) {
                    api.sendSlashCommand(taskId, clean, clientId)
                } else {
                    api.sendConversationMessage(taskId, clean, clientId)
                }

                sessionStore.clearMessageClientId(clientId)
                sessionStore.saveDraft(taskId, "")
                onSent()
                refreshTasksAndActiveDetail()
            } catch (e: Exception) {
                _bannerMessage.value = "傳送失敗（草稿已保留）：${e.message}"
            }
        }
    }

    fun applyConversationSettingsNow(
        taskId: String,
        mode: String,
        model: String?,
        effort: String?,
        applyWhen: String
    ) {
        viewModelScope.launch {
            try {
                api.updateConversationSettings(taskId, mode, model, effort, applyWhen)
                val snap = api.getConversation(taskId)
                sseClient.setSnapshot(snap)
                _bannerMessage.value = if (applyWhen == "immediate") {
                    "已排入立即切換設定"
                } else {
                    "已設定於下一回合生效"
                }
            } catch (e: Exception) {
                _bannerMessage.value = "設定儲存失敗：${e.message}"
            }
        }
    }

    fun answerUserInputRequest(
        taskId: String,
        requestId: String,
        answersByQuestionId: Map<String, List<String>>
    ) {
        viewModelScope.launch {
            try {
                val answersObj = JSONObject()
                for ((qId, list) in answersByQuestionId) {
                    val arr = JSONArray()
                    list.filter { it.isNotBlank() }.forEach { arr.put(it) }
                    answersObj.put(qId, JSONObject().put("answers", arr))
                }
                val resultObj = JSONObject().put("answers", answersObj)
                val request = _conversation.value?.requests?.firstOrNull { it.id == requestId }
                    ?: throw IllegalStateException("問題已變更，請重新整理")
                if (request.state != "pending") throw IllegalStateException("請先確認目前送達狀態")
                if (request.questions.any { it.isSecret }) {
                    api.answerConversationRequest(taskId, requestId, resultObj)
                    _bannerMessage.value = "回答已送達伺服器，等待 AI 接收"
                } else {
                    val entry = JSONObject().put("task", taskId).put("request", requestId)
                        .put("params", request.params.toString()).put("version", request.version).put("result", resultObj)
                        .put("server", sessionStore.getServerUrl()).put("user", sessionStore.username.value)
                        .put("state", "queued")
                    if (!me.nex11.aimanager.data.AnswerOutbox(getApplication()).enqueue("answer_$requestId", entry)) {
                        throw IllegalStateException("這個回答已保存，請查看送達狀態或先取消排隊")
                    }
                    me.nex11.aimanager.notifications.AnswerDeliveryWorker.schedule(getApplication())
                    _bannerMessage.value = "回答已保存，連線後確認問題有效再送出"
                }
                refreshTasksAndActiveDetail()
            } catch (e: Exception) {
                _bannerMessage.value = "送出回答失敗：${e.message}"
            }
        }
    }

    private fun recordAnswerReceipt(taskId: String, requestId: String) {
        runCatching {
            me.nex11.aimanager.data.AnswerOutbox(getApplication()).save("answer_$requestId", JSONObject()
                .put("task", taskId).put("request", requestId).put("state", "server_received")
                .put("server", sessionStore.getServerUrl()).put("user", sessionStore.username.value))
        }
    }

    fun answerApprovalRequest(taskId: String, requestId: String, decision: String) {
        viewModelScope.launch {
            try {
                val resultObj = JSONObject().put("decision", decision)
                api.answerConversationRequest(taskId, requestId, resultObj)
                recordAnswerReceipt(taskId, requestId)
                _bannerMessage.value = "回答已送達伺服器，正在確認 AI 接續狀態"
                refreshTasksAndActiveDetail()
            } catch (e: Exception) {
                _bannerMessage.value = "送出核准決定失敗：${e.message}"
            }
        }
    }

    fun answerExternalRequest(taskId: String, requestId: String, result: JSONObject, workbench: Boolean) {
        viewModelScope.launch {
            try {
                if (workbench) api.answerWorkbench(taskId, requestId, result)
                else api.answerConversationRequest(taskId, requestId, result)
                recordAnswerReceipt(taskId, requestId)
                _bannerMessage.value = "回答已送達伺服器，等待 AI 接續"
                refreshTasksAndActiveDetail()
            } catch (e: Exception) { _bannerMessage.value = "送出失敗，請重新確認問題：${e.message}" }
        }
    }

    fun answerMcpElicitation(taskId: String, requestId: String, action: String) {
        viewModelScope.launch {
            try {
                val resultObj = JSONObject().put("action", action)
                api.answerConversationRequest(taskId, requestId, resultObj)
                recordAnswerReceipt(taskId, requestId)
                _bannerMessage.value = "回答已送達伺服器，正在確認 AI 接續狀態"
                refreshTasksAndActiveDetail()
            } catch (e: Exception) {
                _bannerMessage.value = "回應 MCP 請求失敗：${e.message}"
            }
        }
    }

    fun approveTask(taskId: String) {
        viewModelScope.launch {
            try {
                val updated = api.approveTask(taskId)
                if (_selectedTask.value?.id == taskId) {
                    _selectedTask.value = updated
                }
                refreshTasksAndActiveDetail()
                _bannerMessage.value = "已完成本人驗收確認"
            } catch (e: Exception) {
                _bannerMessage.value = "驗收失敗：${e.message}"
            }
        }
    }

    fun controlConversation(taskId: String, action: String) {
        viewModelScope.launch {
            try {
                api.controlConversation(taskId, action)
                refreshTasksAndActiveDetail()
            } catch (e: Exception) {
                _bannerMessage.value = "操作失敗：${e.message}"
            }
        }
    }

    fun cancelTask(taskId: String) {
        viewModelScope.launch {
            try {
                api.cancelTask(taskId)
                refreshTasksAndActiveDetail()
                _bannerMessage.value = "已取消任務"
            } catch (e: Exception) {
                _bannerMessage.value = "取消失敗：${e.message}"
            }
        }
    }

    fun resumeTask(taskId: String) {
        viewModelScope.launch {
            try {
                api.resumeTask(taskId)
                refreshTasksAndActiveDetail()
                _bannerMessage.value = "已要求接續任務"
            } catch (e: Exception) {
                _bannerMessage.value = "接續失敗：${e.message}"
            }
        }
    }

    fun createQuickTask(
        prompt: String,
        cwd: String,
        title: String?,
        presetId: String?,
        codexMode: String,
        onCreated: (TaskItem) -> Unit
    ) {
        viewModelScope.launch {
            _isLoading.value = true
            try {
                val created = api.createTaskFromPreset(
                    prompt = prompt,
                    cwd = cwd,
                    title = title,
                    presetId = presetId,
                    codexMode = codexMode
                )
                refreshTasksAndActiveDetail()
                onCreated(created)
            } catch (e: Exception) {
                _bannerMessage.value = "建立任務失敗：${e.message}"
            } finally {
                _isLoading.value = false
            }
        }
    }

    fun createCustomTask(
        prompt: String,
        machine: String,
        cwd: String,
        provider: String,
        title: String?,
        codexMode: String,
        codexModel: String?,
        codexEffort: String?,
        review: Boolean,
        backup: Boolean,
        onCreated: (TaskItem) -> Unit
    ) {
        viewModelScope.launch {
            _isLoading.value = true
            try {
                val created = api.createCustomTask(
                    prompt = prompt,
                    machine = machine,
                    cwd = cwd,
                    provider = provider,
                    title = title,
                    codexMode = codexMode,
                    codexModel = codexModel,
                    codexEffort = codexEffort,
                    review = review,
                    backup = backup
                )
                refreshTasksAndActiveDetail()
                onCreated(created)
            } catch (e: Exception) {
                _bannerMessage.value = "建立自訂任務失敗：${e.message}"
            } finally {
                _isLoading.value = false
            }
        }
    }

    fun downloadAndOpenArtifact(
        url: String,
        filename: String,
        expectedSha256: String? = null,
        onComplete: ((DownloadedArtifact) -> Unit)? = null
    ) {
        viewModelScope.launch {
            _downloadProgress.value = 0.01f
            try {
                val downloaded = ArtifactDownloader.downloadFile(
                    context = getApplication(),
                    api = api,
                    url = url,
                    filename = filename,
                    expectedSha256 = expectedSha256,
                    onProgress = { p -> _downloadProgress.value = p }
                )
                _downloadProgress.value = null
                _bannerMessage.value = "已下載 ${downloaded.filename}（SHA-256 驗證通過）"
                if (onComplete != null) {
                    onComplete(downloaded)
                } else {
                    ArtifactDownloader.openOrInstallArtifact(getApplication(), downloaded)
                }
            } catch (e: Exception) {
                _downloadProgress.value = null
                _bannerMessage.value = "下載失敗：${e.message}"
            }
        }
    }

    // Projects & Schedules & Manage operations
    fun createProjectDraft(title: String, idea: String) {
        viewModelScope.launch {
            try {
                api.createProjectDraft(title, idea)
                _projects.value = api.listProjects()
                _bannerMessage.value = "已儲存專案草稿"
            } catch (e: Exception) {
                _bannerMessage.value = "儲存專案失敗：${e.message}"
            }
        }
    }

    fun publishProject(
        projectId: String,
        machine: String,
        cwd: String,
        simplePresetId: String,
        difficultPresetId: String
    ) {
        viewModelScope.launch {
            try {
                api.publishProject(projectId, machine, cwd, simplePresetId, difficultPresetId)
                _projects.value = api.listProjects()
                _bannerMessage.value = "專案已發布執行"
            } catch (e: Exception) {
                _bannerMessage.value = "發布專案失敗：${e.message}"
            }
        }
    }

    fun approveProjectDirection(projectId: String) {
        viewModelScope.launch {
            try {
                api.approveProjectDirection(projectId)
                _projects.value = api.listProjects()
                _bannerMessage.value = "已核准專案方向"
            } catch (e: Exception) {
                _bannerMessage.value = "操作失敗：${e.message}"
            }
        }
    }

    fun reviseProjectDirection(projectId: String, note: String) {
        viewModelScope.launch {
            try {
                api.reviseProjectDirection(projectId, note)
                _projects.value = api.listProjects()
                _bannerMessage.value = "已送出方向修正指示"
            } catch (e: Exception) {
                _bannerMessage.value = "操作失敗：${e.message}"
            }
        }
    }

    fun createSchedule(
        title: String,
        prompt: String,
        cron: String,
        timezone: String,
        presetId: String,
        cwd: String
    ) {
        viewModelScope.launch {
            try {
                api.createSchedule(title, prompt, cron, timezone, presetId, cwd)
                _schedules.value = api.listSchedules()
                _bannerMessage.value = "已新增定期排程"
            } catch (e: Exception) {
                _bannerMessage.value = "新增排程失敗：${e.message}"
            }
        }
    }

    fun disableSchedule(scheduleId: String) {
        viewModelScope.launch {
            try {
                api.disableSchedule(scheduleId)
                _schedules.value = api.listSchedules()
                _bannerMessage.value = "已停用定期排程"
            } catch (e: Exception) {
                _bannerMessage.value = "停用失敗：${e.message}"
            }
        }
    }

    fun loadScheduleRuns(scheduleId: String) {
        viewModelScope.launch {
            runCatching {
                val runs = api.listScheduleRuns(scheduleId)
                _scheduleRuns.value = _scheduleRuns.value + (scheduleId to runs)
            }
        }
    }

    fun loadExternalEntries(recordId: String) {
        viewModelScope.launch {
            runCatching {
                val entries = api.listExternalEntries(recordId)
                _externalEntries.value = _externalEntries.value + (recordId to entries)
            }
        }
    }

    fun refreshQuotaLive() {
        viewModelScope.launch {
            _isLoading.value = true
            try {
                _quota.value = api.getQuota(refresh = true)
                _quotaHistory.value = api.getQuotaHistory()
                _bannerMessage.value = "已更新最新 Codex 額度"
            } catch (e: Exception) {
                _bannerMessage.value = "查詢額度失敗：${e.message}"
            } finally {
                _isLoading.value = false
            }
        }
    }

    fun savePreset(
        presetId: String?,
        name: String,
        provider: String,
        machine: String,
        codexModel: String?,
        codexEffort: String?,
        review: Boolean,
        backup: Boolean,
        isDefault: Boolean
    ) {
        viewModelScope.launch {
            try {
                api.savePreset(presetId, name, provider, machine, codexModel, codexEffort, review, backup, isDefault)
                _presets.value = api.listPresets()
                _bannerMessage.value = "已儲存 AI 設定組合"
            } catch (e: Exception) {
                _bannerMessage.value = "儲存組合失敗：${e.message}"
            }
        }
    }

    fun deletePreset(presetId: String) {
        viewModelScope.launch {
            try {
                api.deletePreset(presetId)
                _presets.value = api.listPresets()
                _bannerMessage.value = "已刪除設定組合"
            } catch (e: Exception) {
                _bannerMessage.value = "刪除失敗：${e.message}"
            }
        }
    }

    fun saveModelSwitchPreference(mode: String) {
        viewModelScope.launch {
            try {
                _modelSwitchDefault.value = api.saveUiPreferences(mode)
                _bannerMessage.value = "已更新模型切換預設時機"
            } catch (e: Exception) {
                _bannerMessage.value = "儲存設定失敗：${e.message}"
            }
        }
    }

    fun approveCliDevice(code: String) {
        viewModelScope.launch {
            try {
                api.approveCliDevice(code)
                _bannerMessage.value = "已核准 CLI 裝置驗證碼"
            } catch (e: Exception) {
                _bannerMessage.value = "核准失敗：${e.message}"
            }
        }
    }

    fun loadToolsInventory() {
        viewModelScope.launch {
            runCatching {
                _toolsInventory.value = api.getToolsInventory()
            }
        }
    }

    override fun onCleared() {
        super.onCleared()
        sseClient.stop()
    }
}
