package me.nex11.aimanager

import android.Manifest
import android.content.Intent
import android.content.pm.PackageManager
import android.os.Build
import android.os.Bundle
import androidx.activity.ComponentActivity
import androidx.activity.compose.BackHandler
import androidx.activity.compose.rememberLauncherForActivityResult
import androidx.activity.compose.setContent
import androidx.activity.result.contract.ActivityResultContracts
import androidx.activity.viewModels
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.padding
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.automirrored.filled.EventNote
import androidx.compose.material.icons.filled.AddCircle
import androidx.compose.material.icons.filled.Dashboard
import androidx.compose.material.icons.filled.FolderSpecial
import androidx.compose.material.icons.filled.Settings
import androidx.compose.material3.Badge
import androidx.compose.material3.BadgedBox
import androidx.compose.material3.Icon
import androidx.compose.material3.NavigationBar
import androidx.compose.material3.NavigationBarItem
import androidx.compose.material3.Scaffold
import androidx.compose.material3.SnackbarHost
import androidx.compose.material3.SnackbarHostState
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.collectAsState
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableIntStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.Modifier
import androidx.core.content.ContextCompat
import me.nex11.aimanager.notifications.NotificationHelper
import me.nex11.aimanager.notifications.TaskNotificationWorker
import me.nex11.aimanager.ui.AiManagerViewModel
import me.nex11.aimanager.ui.screens.CreateTaskScreen
import me.nex11.aimanager.ui.screens.DashboardScreen
import me.nex11.aimanager.ui.screens.LoginScreen
import me.nex11.aimanager.ui.screens.MoreManageScreen
import me.nex11.aimanager.ui.screens.ProjectsAndSchedulesScreen
import me.nex11.aimanager.ui.screens.TaskDetailScreen
import me.nex11.aimanager.ui.screens.WorkspaceHistoryScreen
import me.nex11.aimanager.ui.theme.AiManagerTheme

class MainActivity : ComponentActivity() {
    private val viewModel: AiManagerViewModel by viewModels()

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        NotificationHelper.ensureChannels(this)
        TaskNotificationWorker.schedule(this)
        handleNotificationIntent(intent)

        setContent {
            val darkTheme by viewModel.sessionStore.darkTheme.collectAsState()
            AiManagerTheme(darkTheme = darkTheme) {
                AiManagerRoot(viewModel = viewModel)
            }
        }
    }

    override fun onNewIntent(intent: Intent) {
        super.onNewIntent(intent)
        setIntent(intent)
        handleNotificationIntent(intent)
    }

    private fun handleNotificationIntent(intent: Intent?) {
        val taskId = intent?.getStringExtra(NotificationHelper.EXTRA_TASK_ID)
        if (!taskId.isNullOrBlank()) {
            viewModel.openTask(taskId, intent.getStringExtra("event_id")?.takeIf { it.startsWith("request:") }?.split(":")?.getOrNull(1))
            intent.removeExtra(NotificationHelper.EXTRA_TASK_ID)
        }
    }
}

@Composable
fun AiManagerRoot(viewModel: AiManagerViewModel) {
    val isLoggedIn by viewModel.sessionStore.isLoggedIn.collectAsState()
    val serverUrl by viewModel.sessionStore.serverUrl.collectAsState()
    val darkTheme by viewModel.sessionStore.darkTheme.collectAsState()
    val isLoading by viewModel.isLoading.collectAsState()
    val bannerMessage by viewModel.bannerMessage.collectAsState()

    val tasks by viewModel.tasks.collectAsState()
    val projects by viewModel.projects.collectAsState()
    val schedules by viewModel.schedules.collectAsState()
    val scheduleRuns by viewModel.scheduleRuns.collectAsState()
    val machines by viewModel.machines.collectAsState()
    val workspacesByMachine by viewModel.workspacesByMachine.collectAsState()
    val presets by viewModel.presets.collectAsState()
    val codexModels by viewModel.codexModels.collectAsState()
    val slashCommands by viewModel.slashCommands.collectAsState()
    val externalRecords by viewModel.externalRecords.collectAsState()
    val externalEntries by viewModel.externalEntries.collectAsState()
    val quota by viewModel.quota.collectAsState()
    val quotaHistory by viewModel.quotaHistory.collectAsState()
    val toolsInventory by viewModel.toolsInventory.collectAsState()
    val mobileRelease by viewModel.mobileRelease.collectAsState()
    val modelSwitchDefault by viewModel.modelSwitchDefault.collectAsState()

    val selectedTaskId by viewModel.selectedTaskId.collectAsState()
    val selectedRequestId by viewModel.selectedRequestId.collectAsState()
    val selectedTask by viewModel.selectedTask.collectAsState()
    val selectedTaskEvents by viewModel.selectedTaskEvents.collectAsState()
    val selectedDesktopJobs by viewModel.selectedDesktopJobs.collectAsState()
    val conversation by viewModel.conversation.collectAsState()
    val sseConnected by viewModel.sseConnected.collectAsState()
    val downloadProgress by viewModel.downloadProgress.collectAsState()

    var currentTab by remember { mutableIntStateOf(0) }
    val snackbarHostState = remember { SnackbarHostState() }

    // Request notification permission on Android 13+
    val permissionLauncher = rememberLauncherForActivityResult(
        contract = ActivityResultContracts.RequestPermission(),
        onResult = {}
    )
    LaunchedEffect(isLoggedIn) {
        if (isLoggedIn && Build.VERSION.SDK_INT >= Build.VERSION_CODES.TIRAMISU) {
            val granted = ContextCompat.checkSelfPermission(
                viewModel.getApplication(),
                Manifest.permission.POST_NOTIFICATIONS
            ) == PackageManager.PERMISSION_GRANTED
            if (!granted) {
                permissionLauncher.launch(Manifest.permission.POST_NOTIFICATIONS)
            }
        }
    }

    LaunchedEffect(bannerMessage) {
        val msg = bannerMessage
        if (!msg.isNullOrBlank()) {
            snackbarHostState.showSnackbar(msg)
            viewModel.showMessage(null)
        }
    }

    if (!isLoggedIn) {
        LoginScreen(
            initialServerUrl = serverUrl,
            isLoading = isLoading,
            errorMessage = bannerMessage,
            onLogin = { url, user, pass ->
                viewModel.login(url, user, pass) {}
            }
        )
        return
    }

    if (!selectedTaskId.isNullOrBlank()) {
        BackHandler {
            viewModel.closeTaskDetail()
        }
        Scaffold(
            snackbarHost = { SnackbarHost(snackbarHostState) }
        ) { innerPadding ->
            Box(
                modifier = Modifier
                    .fillMaxSize()
                    .padding(innerPadding)
            ) {
                TaskDetailScreen(
                    task = selectedTask,
                    initialRequestId = selectedRequestId,
                    onNextPending = {
                        val next = tasks.firstOrNull { it.id != selectedTaskId && (it.pendingRequestCount > 0 || it.uncertainRequestCount > 0) }
                        if (next == null) viewModel.closeTaskDetail() else viewModel.openTask(next.id)
                    },
                    conversation = conversation,
                    events = selectedTaskEvents,
                    desktopJobs = selectedDesktopJobs,
                    codexModels = codexModels,
                    slashCommands = slashCommands,
                    sseConnected = sseConnected,
                    defaultApplyWhen = modelSwitchDefault,
                    downloadProgress = downloadProgress,
                    initialDraft = viewModel.sessionStore.getDraft(selectedTaskId!!),
                    onDraftChange = { draft -> viewModel.sessionStore.saveDraft(selectedTaskId!!, draft) },
                    onBack = { viewModel.closeTaskDetail() },
                    onApproveTask = { viewModel.approveTask(it) },
                    onCancelTask = { viewModel.cancelTask(it) },
                    onResumeTask = { viewModel.resumeTask(it) },
                    onControlConversation = { id, act -> viewModel.controlConversation(id, act) },
                    onApplySettings = { mode, model, effort, applyWhen ->
                        viewModel.applyConversationSettingsNow(selectedTaskId!!, mode, model, effort, applyWhen)
                    },
                    onSendMessage = { text, mode, model, effort, applyWhen, onCleared ->
                        viewModel.sendMessageOrCommand(
                            taskId = selectedTaskId!!,
                            text = text,
                            desiredMode = mode,
                            desiredModel = model,
                            desiredEffort = effort,
                            applyWhen = applyWhen,
                            onSent = onCleared
                        )
                    },
                    onSubmitUserInput = { reqId, answers ->
                        viewModel.answerUserInputRequest(selectedTaskId!!, reqId, answers)
                    },
                    onSubmitApproval = { reqId, decision ->
                        viewModel.answerApprovalRequest(selectedTaskId!!, reqId, decision)
                    },
                    onSubmitExternal = { requestId, result, workbench -> viewModel.answerExternalRequest(selectedTaskId!!, requestId, result, workbench) },
                    onSubmitMcp = { reqId, action ->
                        viewModel.answerMcpElicitation(selectedTaskId!!, reqId, action)
                    },
                    onDownloadArtifact = { art ->
                        viewModel.downloadAndOpenArtifact(
                            url = viewModel.api.artifactDownloadUrl(art.id),
                            filename = art.filename,
                            expectedSha256 = art.sha256
                        )
                    },
                    onShowToast = { viewModel.showMessage(it) }
                )
            }
        }
        return
    }

    val attentionCount = tasks.count { it.needsAttention }

    Scaffold(
        snackbarHost = { SnackbarHost(snackbarHostState) },
        bottomBar = {
            NavigationBar {
                NavigationBarItem(
                    selected = currentTab == 0,
                    onClick = { currentTab = 0 },
                    icon = {
                        BadgedBox(
                            badge = {
                                if (attentionCount > 0) {
                                    Badge { Text(attentionCount.toString()) }
                                }
                            }
                        ) {
                            Icon(Icons.Default.Dashboard, contentDescription = null)
                        }
                    },
                    label = { Text("控制台") }
                )
                NavigationBarItem(
                    selected = currentTab == 1,
                    onClick = { currentTab = 1 },
                    icon = { Icon(Icons.Default.FolderSpecial, contentDescription = null) },
                    label = { Text("專案歷史") }
                )
                NavigationBarItem(
                    selected = currentTab == 2,
                    onClick = { currentTab = 2 },
                    icon = { Icon(Icons.Default.AddCircle, contentDescription = null) },
                    label = { Text("新增任務") }
                )
                NavigationBarItem(
                    selected = currentTab == 3,
                    onClick = { currentTab = 3 },
                    icon = { Icon(Icons.AutoMirrored.Filled.EventNote, contentDescription = null) },
                    label = { Text("專案排程") }
                )
                NavigationBarItem(
                    selected = currentTab == 4,
                    onClick = { currentTab = 4 },
                    icon = { Icon(Icons.Default.Settings, contentDescription = null) },
                    label = { Text("管理設定") }
                )
            }
        }
    ) { innerPadding ->
        Box(
            modifier = Modifier
                .fillMaxSize()
                .padding(innerPadding)
        ) {
            when (currentTab) {
                0 -> DashboardScreen(
                    tasks = tasks,
                    projects = projects,
                    machines = machines,
                    quota = quota,
                    onOpenTask = { viewModel.openTask(it) },
                    onApproveTask = { viewModel.approveTask(it) },
                    onCreateTaskClick = { currentTab = 2 },
                    onRefreshClick = { viewModel.refreshAll(isInitial = false) }
                )

                1 -> WorkspaceHistoryScreen(
                    tasks = tasks,
                    onOpenTask = { viewModel.openTask(it) },
                    onApproveTask = { viewModel.approveTask(it) }
                )

                2 -> CreateTaskScreen(
                    presets = presets,
                    machines = machines,
                    workspacesByMachine = workspacesByMachine,
                    codexModels = codexModels,
                    isLoading = isLoading,
                    onRequestWorkspaces = { viewModel.loadWorkspacesForMachine(it) },
                    onCreateQuickTask = { prompt, cwd, title, presetId, mode ->
                        viewModel.createQuickTask(prompt, cwd, title, presetId, mode) { created ->
                            viewModel.openTask(created.id)
                        }
                    },
                    onCreateCustomTask = { prompt, machine, cwd, provider, title, mode, model, effort, review, backup ->
                        viewModel.createCustomTask(prompt, machine, cwd, provider, title, mode, model, effort, review, backup) { created ->
                            viewModel.openTask(created.id)
                        }
                    }
                )

                3 -> ProjectsAndSchedulesScreen(
                    projects = projects,
                    schedules = schedules,
                    scheduleRuns = scheduleRuns,
                    presets = presets,
                    workspaces = workspacesByMachine["vps"].orEmpty(),
                    onCreateDraft = { title, idea -> viewModel.createProjectDraft(title, idea) },
                    onPublishProject = { id, machine, cwd, sPreset, dPreset ->
                        viewModel.publishProject(id, machine, cwd, sPreset, dPreset)
                    },
                    onApproveDirection = { viewModel.approveProjectDirection(it) },
                    onReviseDirection = { id, note -> viewModel.reviseProjectDirection(id, note) },
                    onCreateSchedule = { title, prompt, cron, tz, presetId, cwd ->
                        viewModel.createSchedule(title, prompt, cron, tz, presetId, cwd)
                    },
                    onDisableSchedule = { viewModel.disableSchedule(it) },
                    onLoadScheduleRuns = { viewModel.loadScheduleRuns(it) },
                    onOpenTask = { viewModel.openTask(it) }
                )

                4 -> MoreManageScreen(
                    externalRecords = externalRecords,
                    externalEntries = externalEntries,
                    quota = quota,
                    quotaHistory = quotaHistory,
                    presets = presets,
                    modelSwitchDefault = modelSwitchDefault,
                    machines = machines,
                    toolsInventory = toolsInventory,
                    mobileRelease = mobileRelease,
                    darkTheme = darkTheme,
                    onToggleDarkTheme = { viewModel.sessionStore.setDarkTheme(it) },
                    onLoadExternalEntries = { viewModel.loadExternalEntries(it) },
                    onRefreshQuotaLive = { viewModel.refreshQuotaLive() },
                    onSavePreset = { id, name, prov, mach, mod, eff, rev, bak, def ->
                        viewModel.savePreset(id, name, prov, mach, mod, eff, rev, bak, def)
                    },
                    onDeletePreset = { viewModel.deletePreset(it) },
                    onSaveModelSwitchDefault = { viewModel.saveModelSwitchPreference(it) },
                    onApproveCliCode = { viewModel.approveCliDevice(it) },
                    onLoadToolsInventory = { viewModel.loadToolsInventory() },
                    onDownloadMobileApk = {
                        viewModel.downloadAndOpenArtifact(
                            url = viewModel.api.mobileApkDownloadUrl(),
                            filename = "AI-Manager.apk",
                            expectedSha256 = mobileRelease?.sha256
                        )
                    },
                    onShowToast = { viewModel.showMessage(it) },
                    onLogout = { viewModel.logout() }
                )
            }
        }
    }
}
