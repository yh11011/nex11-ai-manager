package me.nex11.aimanager.ui.screens

import android.content.Intent
import android.net.Uri
import androidx.compose.foundation.clickable
import androidx.compose.foundation.horizontalScroll
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.ExperimentalLayoutApi
import androidx.compose.foundation.layout.FlowRow
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.items
import androidx.compose.foundation.lazy.rememberLazyListState
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.foundation.text.selection.SelectionContainer
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.automirrored.filled.ArrowBack
import androidx.compose.material.icons.automirrored.filled.Send
import androidx.compose.material.icons.filled.ArrowDownward
import androidx.compose.material.icons.filled.CheckCircle
import androidx.compose.material.icons.filled.Download
import androidx.compose.material.icons.filled.Info
import androidx.compose.material.icons.filled.PlayArrow
import androidx.compose.material.icons.filled.Settings
import androidx.compose.material.icons.filled.Stop
import androidx.compose.material3.Button
import androidx.compose.material3.Card
import androidx.compose.material3.CardDefaults
import androidx.compose.material3.DropdownMenu
import androidx.compose.material3.DropdownMenuItem
import androidx.compose.material3.ExperimentalMaterial3Api
import androidx.compose.material3.FilterChip
import androidx.compose.material3.FilledTonalButton
import androidx.compose.material3.FloatingActionButton
import androidx.compose.material3.Icon
import androidx.compose.material3.IconButton
import androidx.compose.material3.LinearProgressIndicator
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.ModalBottomSheet
import androidx.compose.material3.OutlinedButton
import androidx.compose.material3.OutlinedTextField
import androidx.compose.material3.Surface
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.derivedStateOf
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.rememberCoroutineScope
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.text.font.FontFamily
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.dp
import kotlinx.coroutines.launch
import me.nex11.aimanager.data.CodexModelOption
import me.nex11.aimanager.data.ConversationSnapshot
import me.nex11.aimanager.data.DesktopArtifactItem
import me.nex11.aimanager.data.DesktopJobItem
import me.nex11.aimanager.data.SlashCommandOption
import me.nex11.aimanager.data.TaskEvent
import me.nex11.aimanager.data.TaskItem
import me.nex11.aimanager.ui.theme.statusBadgeColors
import me.nex11.aimanager.ui.theme.statusLabel

@OptIn(ExperimentalMaterial3Api::class, ExperimentalLayoutApi::class)
@Composable
fun TaskDetailScreen(
    task: TaskItem?,
    initialRequestId: String? = null,
    onNextPending: () -> Unit,
    conversation: ConversationSnapshot?,
    events: List<TaskEvent>,
    desktopJobs: List<DesktopJobItem>,
    codexModels: List<CodexModelOption>,
    slashCommands: List<SlashCommandOption>,
    sseConnected: Boolean,
    defaultApplyWhen: String,
    downloadProgress: Float?,
    initialDraft: String,
    onDraftChange: (String) -> Unit,
    onBack: () -> Unit,
    onApproveTask: (String) -> Unit,
    onCancelTask: (String) -> Unit,
    onResumeTask: (String) -> Unit,
    onControlConversation: (String, String) -> Unit,
    onApplySettings: (mode: String, model: String?, effort: String?, applyWhen: String) -> Unit,
    onSendMessage: (text: String, mode: String?, model: String?, effort: String?, applyWhen: String, onCleared: () -> Unit) -> Unit,
    onSubmitUserInput: (requestId: String, Map<String, List<String>>) -> Unit,
    onSubmitApproval: (requestId: String, decision: String) -> Unit,
    onSubmitMcp: (requestId: String, action: String) -> Unit,
    onSubmitExternal: (String, org.json.JSONObject, Boolean) -> Unit,
    onDownloadArtifact: (DesktopArtifactItem) -> Unit,
    onShowToast: (String) -> Unit
) {
    val context = LocalContext.current
    val scope = rememberCoroutineScope()
    val listState = rememberLazyListState()

    if (task == null) {
        Box(modifier = Modifier.fillMaxSize(), contentAlignment = Alignment.Center) {
            Text("載入任務資料中…")
        }
        return
    }

    var inputText by remember(task.id) { mutableStateOf(initialDraft) }
    var showFullTitle by remember(task.id) { mutableStateOf(false) }
    var showSettingsBar by remember(task.id) { mutableStateOf(false) }
    var showInfoSheet by remember(task.id) { mutableStateOf(false) }

    val effectiveMode = conversation?.pendingSettings?.mode ?: conversation?.mode ?: task.codexMode
    val effectiveModel = conversation?.pendingSettings?.model ?: conversation?.model ?: task.codexModel
    val effectiveEffort = conversation?.pendingSettings?.effort ?: conversation?.effort ?: task.codexEffort

    var selectedMode by remember(task.id, effectiveMode) { mutableStateOf(effectiveMode) }
    var selectedModel by remember(task.id, effectiveModel) { mutableStateOf(effectiveModel ?: "gpt-5.4") }
    var selectedEffort by remember(task.id, effectiveEffort) { mutableStateOf(effectiveEffort ?: "high") }
    var applyWhen by remember(task.id, defaultApplyWhen) { mutableStateOf(defaultApplyWhen) }

    val pendingRequests = remember(conversation, initialRequestId) {
        conversation?.requests?.filter { it.isPending }.orEmpty().sortedBy { it.id != initialRequestId }
    }

    val totalScrollItems = (conversation?.items?.size ?: 0) +
        (conversation?.messages?.size ?: 0) +
        pendingRequests.size

    val isAtBottom by remember {
        derivedStateOf {
            val layoutInfo = listState.layoutInfo
            val lastVisible = layoutInfo.visibleItemsInfo.lastOrNull()?.index ?: 0
            lastVisible >= (layoutInfo.totalItemsCount - 2).coerceAtLeast(0)
        }
    }

    LaunchedEffect(totalScrollItems) {
        if (pendingRequests.isEmpty() && isAtBottom && totalScrollItems > 0) {
            listState.animateScrollToItem(totalScrollItems)
        }
    }

    val (badgeBg, badgeFg) = statusBadgeColors(task.status, task.humanApproved)

    Column(modifier = Modifier.fillMaxSize()) {
        // Top Header Bar
        Surface(
            color = MaterialTheme.colorScheme.surface,
            tonalElevation = 2.dp,
            modifier = Modifier.fillMaxWidth()
        ) {
            Column(modifier = Modifier.padding(horizontal = 12.dp, vertical = 10.dp)) {
                Row(
                    modifier = Modifier.fillMaxWidth(),
                    verticalAlignment = Alignment.CenterVertically
                ) {
                    IconButton(onClick = onBack) {
                        Icon(Icons.AutoMirrored.Filled.ArrowBack, contentDescription = "返回")
                    }
                    Column(
                        modifier = Modifier
                            .weight(1f)
                            .clickable { showFullTitle = !showFullTitle }
                    ) {
                        Row(
                            verticalAlignment = Alignment.CenterVertically,
                            horizontalArrangement = Arrangement.spacedBy(6.dp)
                        ) {
                            Surface(shape = RoundedCornerShape(6.dp), color = badgeBg) {
                                Text(
                                    text = statusLabel(task.status, task.humanApproved),
                                    color = badgeFg,
                                    style = MaterialTheme.typography.labelSmall,
                                    fontWeight = FontWeight.Bold,
                                    modifier = Modifier.padding(horizontal = 7.dp, vertical = 2.dp)
                                )
                            }
                            if (task.interactive) {
                                Text(
                                    text = if (sseConnected) "● 即時串流" else "○ 同步中",
                                    style = MaterialTheme.typography.labelSmall,
                                    color = if (sseConnected) MaterialTheme.colorScheme.primary else MaterialTheme.colorScheme.onSurfaceVariant
                                )
                            }
                            Text(
                                text = "${task.machine} · ${task.cwd.substringAfterLast('/')}",
                                style = MaterialTheme.typography.labelSmall,
                                color = MaterialTheme.colorScheme.onSurfaceVariant,
                                maxLines = 1,
                                overflow = TextOverflow.Ellipsis
                            )
                        }
                        Text(
                            text = if (showFullTitle) task.title else task.effectiveTitle,
                            style = MaterialTheme.typography.titleMedium,
                            fontWeight = FontWeight.Bold,
                            maxLines = if (showFullTitle) 5 else 1,
                            overflow = TextOverflow.Ellipsis
                        )
                    }

                    IconButton(onClick = { showInfoSheet = true }) {
                        Icon(Icons.Default.Info, contentDescription = "任務資訊與成品")
                    }
                }

                // Quick Action Row (Approve, Interrupt, Resume, Artifacts count)
                FlowRow(
                    modifier = Modifier.fillMaxWidth(),
                    horizontalArrangement = Arrangement.spacedBy(8.dp),
                    verticalArrangement = Arrangement.spacedBy(6.dp)
                ) {
                    if (task.status in setOf("waiting_review", "delivered") && !task.humanApproved) {
                        Button(onClick = { onApproveTask(task.id) }) {
                            Icon(Icons.Default.CheckCircle, contentDescription = null, modifier = Modifier.size(16.dp))
                            Spacer(modifier = Modifier.width(4.dp))
                            Text("本人驗收確認")
                        }
                    }

                    if (conversation?.state == "running") {
                        OutlinedButton(onClick = { onControlConversation(task.id, "interrupt") }) {
                            Icon(Icons.Default.Stop, contentDescription = null, modifier = Modifier.size(16.dp))
                            Spacer(modifier = Modifier.width(4.dp))
                            Text("停止當前回合")
                        }
                    }

                    if (task.status in setOf("failed", "paused") || conversation?.state in setOf("failed", "closed")) {
                        FilledTonalButton(onClick = { onResumeTask(task.id) }) {
                            Icon(Icons.Default.PlayArrow, contentDescription = null, modifier = Modifier.size(16.dp))
                            Spacer(modifier = Modifier.width(4.dp))
                            Text("接續執行")
                        }
                    }

                    val artifactCount = desktopJobs.sumOf { it.artifacts.size }
                    if (artifactCount > 0) {
                        FilledTonalButton(onClick = { showInfoSheet = true }) {
                            Icon(Icons.Default.Download, contentDescription = null, modifier = Modifier.size(16.dp))
                            Spacer(modifier = Modifier.width(4.dp))
                            Text("下載成品 ($artifactCount)")
                        }
                    }
                }

                if (downloadProgress != null) {
                    Spacer(modifier = Modifier.height(6.dp))
                    LinearProgressIndicator(
                        progress = { downloadProgress },
                        modifier = Modifier.fillMaxWidth()
                    )
                }
            }
        }

        // Main Stream / Output Area
        Box(
            modifier = Modifier
                .weight(1f)
                .fillMaxWidth()
        ) {
            LazyColumn(
                state = listState,
                modifier = Modifier
                    .fillMaxSize()
                    .padding(horizontal = 14.dp),
                verticalArrangement = Arrangement.spacedBy(10.dp)
            ) {
                item { Spacer(modifier = Modifier.height(6.dp)) }

                // Initial Prompt Card
                item {
                    Card(
                        modifier = Modifier.fillMaxWidth(),
                        shape = RoundedCornerShape(12.dp),
                        colors = CardDefaults.cardColors(
                            containerColor = MaterialTheme.colorScheme.surfaceVariant.copy(alpha = 0.55f)
                        )
                    ) {
                        Column(modifier = Modifier.padding(12.dp)) {
                            Text(
                                text = "任務初始目標",
                                style = MaterialTheme.typography.labelSmall,
                                color = MaterialTheme.colorScheme.primary,
                                fontWeight = FontWeight.Bold
                            )
                            SelectionContainer {
                                Text(
                                    text = task.prompt,
                                    style = MaterialTheme.typography.bodyMedium
                                )
                            }
                        }
                    }
                }

                // Conversation Items
                item {
                    if (initialRequestId != null && conversation != null &&
                        pendingRequests.none { it.id == initialRequestId } && task.workbenchRequests.none { it.id == initialRequestId && it.isPending }) {
                        Text("通知中的問題已處理或失效，以下顯示最新狀態。", color = MaterialTheme.colorScheme.onSurfaceVariant)
                    }
                    TextButton(onClick = onNextPending) { Text("處理下一個任務") }
                    MobileReadinessCard(task.id)
                }
                items(task.workbenchRequests.filter { it.isPending }, key = { "workbench_${it.id}" }) { request ->
                    Card(Modifier.fillMaxWidth()) {
                        Column(Modifier.padding(12.dp)) {
                            Text("工作台需要你決定", style = MaterialTheme.typography.titleMedium)
                            ExternalDecisionCard(request) { onSubmitExternal(request.id, it, true) }
                        }
                    }
                }
                if (conversation != null) {
                    // Pending AI Requests (Questions / Permissions / MCP)
                    items(
                        items = pendingRequests,
                        key = { "req_${it.id}" }
                    ) { req ->
                        RequestInteractionCard(
                            request = req,
                            onSubmitUserInput = { answers -> onSubmitUserInput(req.id, answers) },
                            onSubmitApproval = { decision -> onSubmitApproval(req.id, decision) },
                            onSubmitMcpAction = { action -> onSubmitMcp(req.id, action) },
                            onSubmitForm = { result -> onSubmitExternal(req.id, result, false) }
                        )
                    }
                    items(
                        items = conversation.items.filter { it.type != "userMessage" },
                        key = { "item_${it.itemId}_${it.id}" }
                    ) { entry ->
                        ConversationItemCard(
                            entry = entry,
                            onCopy = { copied ->
                                copyTextToClipboard(context, "AI Manager", copied)
                                onShowToast("已複製到剪貼簿")
                            }
                        )
                    }

                    // User follow-up messages with delivery status badges
                    items(
                        items = conversation.messages.drop(1),
                        key = { "msg_${it.id}_${it.clientId}" }
                    ) { msg ->
                        UserMessageCard(
                            message = msg,
                            onCopy = { copied ->
                                copyTextToClipboard(context, "AI Manager", copied)
                                onShowToast("已複製訊息")
                            }
                        )
                    }


                } else {
                    // Non-interactive task output & error
                    if (!task.output.isNullOrBlank()) {
                        item {
                            Card(
                                modifier = Modifier.fillMaxWidth(),
                                shape = RoundedCornerShape(14.dp),
                                colors = CardDefaults.cardColors(containerColor = MaterialTheme.colorScheme.surface)
                            ) {
                                Column(modifier = Modifier.padding(14.dp)) {
                                    Text(
                                        text = "執行結果輸出",
                                        style = MaterialTheme.typography.labelSmall,
                                        color = MaterialTheme.colorScheme.primary,
                                        fontWeight = FontWeight.Bold
                                    )
                                    Spacer(modifier = Modifier.height(6.dp))
                                    FormattedMessageBody(
                                        text = task.output,
                                        onCopy = { copied ->
                                            copyTextToClipboard(context, "AI Manager", copied)
                                            onShowToast("已複製到剪貼簿")
                                        }
                                    )
                                }
                            }
                        }
                    }

                    if (!task.error.isNullOrBlank()) {
                        item {
                            Card(
                                modifier = Modifier.fillMaxWidth(),
                                shape = RoundedCornerShape(14.dp),
                                colors = CardDefaults.cardColors(containerColor = Color(0xFFF8D7DA))
                            ) {
                                Column(modifier = Modifier.padding(14.dp)) {
                                    Text(
                                        text = "錯誤訊息",
                                        style = MaterialTheme.typography.labelSmall,
                                        color = Color(0xFF721C24),
                                        fontWeight = FontWeight.Bold
                                    )
                                    SelectionContainer {
                                        Text(
                                            text = task.error,
                                            style = MaterialTheme.typography.bodySmall,
                                            color = Color(0xFF721C24)
                                        )
                                    }
                                }
                            }
                        }
                    }
                }

                item { Spacer(modifier = Modifier.height(16.dp)) }
            }

            if (!isAtBottom && totalScrollItems > 2) {
                FloatingActionButton(
                    onClick = {
                        scope.launch {
                            listState.animateScrollToItem(totalScrollItems)
                        }
                    },
                    modifier = Modifier
                        .align(Alignment.BottomEnd)
                        .padding(16.dp),
                    containerColor = MaterialTheme.colorScheme.primaryContainer
                ) {
                    Icon(Icons.Default.ArrowDownward, contentDescription = "回到最新訊息")
                }
            }
        }

        // Bottom Composer & Settings Bar
        Surface(
            color = MaterialTheme.colorScheme.surface,
            tonalElevation = 4.dp,
            modifier = Modifier.fillMaxWidth()
        ) {
            Column(modifier = Modifier.padding(horizontal = 12.dp, vertical = 8.dp)) {
                // Slash command suggestions when input starts with '/'
                val matchingSlash = remember(inputText, slashCommands) {
                    val trimmed = inputText.trimStart()
                    if (trimmed.startsWith("/") && !trimmed.contains(" ")) {
                        slashCommands.filter { it.command.startsWith(trimmed, ignoreCase = true) }
                    } else emptyList()
                }

                if (matchingSlash.isNotEmpty()) {
                    Card(
                        modifier = Modifier
                            .fillMaxWidth()
                            .padding(bottom = 8.dp),
                        shape = RoundedCornerShape(10.dp),
                        colors = CardDefaults.cardColors(containerColor = MaterialTheme.colorScheme.surfaceVariant)
                    ) {
                        Column(modifier = Modifier.padding(8.dp)) {
                            matchingSlash.forEach { cmd ->
                                Row(
                                    modifier = Modifier
                                        .fillMaxWidth()
                                        .clickable {
                                            inputText = "${cmd.command} "
                                            onDraftChange(inputText)
                                        }
                                        .padding(vertical = 6.dp, horizontal = 6.dp),
                                    horizontalArrangement = Arrangement.SpaceBetween
                                ) {
                                    Text(
                                        text = cmd.command,
                                        fontWeight = FontWeight.Bold,
                                        color = MaterialTheme.colorScheme.primary,
                                        fontFamily = FontFamily.Monospace
                                    )
                                    Text(
                                        text = cmd.description,
                                        style = MaterialTheme.typography.bodySmall,
                                        color = MaterialTheme.colorScheme.onSurfaceVariant,
                                        maxLines = 1,
                                        overflow = TextOverflow.Ellipsis
                                    )
                                }
                            }
                        }
                    }
                }

                // Mode & Model Capsule Row
                if (task.interactive) {
                    Row(
                        modifier = Modifier
                            .fillMaxWidth()
                            .horizontalScroll(rememberScrollState()),
                        horizontalArrangement = Arrangement.spacedBy(6.dp),
                        verticalAlignment = Alignment.CenterVertically
                    ) {
                        listOf("direct" to "Direct", "plan" to "Plan", "goal" to "Goal").forEach { (mKey, mLabel) ->
                            FilterChip(
                                selected = selectedMode == mKey,
                                onClick = {
                                    selectedMode = mKey
                                    onApplySettings(selectedMode, selectedModel, selectedEffort, applyWhen)
                                },
                                label = { Text(mLabel) }
                            )
                        }

                        FilterChip(
                            selected = showSettingsBar,
                            onClick = { showSettingsBar = !showSettingsBar },
                            leadingIcon = { Icon(Icons.Default.Settings, contentDescription = null, modifier = Modifier.size(16.dp)) },
                            label = { Text("${selectedModel ?: "預設模型"} · $selectedEffort") }
                        )
                    }
                }

                if (showSettingsBar && task.interactive) {
                    var modelDropdown by remember { mutableStateOf(false) }
                    val currentModelSpec = codexModels.firstOrNull { it.id == selectedModel }
                    val availableEfforts = currentModelSpec?.efforts ?: listOf("low", "medium", "high", "xhigh")

                    Column(
                        modifier = Modifier
                            .fillMaxWidth()
                            .padding(vertical = 6.dp),
                        verticalArrangement = Arrangement.spacedBy(6.dp)
                    ) {
                        Row(
                            horizontalArrangement = Arrangement.spacedBy(8.dp),
                            verticalAlignment = Alignment.CenterVertically
                        ) {
                            Box {
                                OutlinedButton(onClick = { modelDropdown = true }) {
                                    Text("模型：${currentModelSpec?.name ?: selectedModel}")
                                }
                                DropdownMenu(
                                    expanded = modelDropdown,
                                    onDismissRequest = { modelDropdown = false }
                                ) {
                                    codexModels.forEach { m ->
                                        DropdownMenuItem(
                                            text = { Text("${m.name} (${m.id})") },
                                            onClick = {
                                                selectedModel = m.id
                                                if (selectedEffort !in m.efforts) {
                                                    selectedEffort = m.defaultEffort ?: m.efforts.firstOrNull() ?: "high"
                                                }
                                                modelDropdown = false
                                                onApplySettings(selectedMode, selectedModel, selectedEffort, applyWhen)
                                            }
                                        )
                                    }
                                }
                            }

                            Row(horizontalArrangement = Arrangement.spacedBy(4.dp)) {
                                availableEfforts.forEach { eff ->
                                    FilterChip(
                                        selected = selectedEffort == eff,
                                        onClick = {
                                            selectedEffort = eff
                                            onApplySettings(selectedMode, selectedModel, selectedEffort, applyWhen)
                                        },
                                        label = { Text(eff) }
                                    )
                                }
                            }
                        }

                        Row(
                            horizontalArrangement = Arrangement.spacedBy(8.dp),
                            verticalAlignment = Alignment.CenterVertically
                        ) {
                            Text("套用時機：", style = MaterialTheme.typography.labelSmall)
                            FilterChip(
                                selected = applyWhen == "next_turn",
                                onClick = { applyWhen = "next_turn" },
                                label = { Text("下回合套用") }
                            )
                            FilterChip(
                                selected = applyWhen == "immediate",
                                onClick = { applyWhen = "immediate" },
                                label = { Text("立即接續") }
                            )
                        }
                    }
                }

                // Message Input & Send Row
                Row(
                    modifier = Modifier.fillMaxWidth(),
                    verticalAlignment = Alignment.Bottom,
                    horizontalArrangement = Arrangement.spacedBy(8.dp)
                ) {
                    OutlinedTextField(
                        value = inputText,
                        onValueChange = {
                            inputText = it
                            onDraftChange(it)
                        },
                        placeholder = {
                            Text(
                                if (task.interactive) "輸入後續指示或 / 呼叫指令…"
                                else "新增任務補充留言…"
                            )
                        },
                        maxLines = 5,
                        modifier = Modifier.weight(1f),
                        shape = RoundedCornerShape(14.dp)
                    )

                    Button(
                        onClick = {
                            val toSend = inputText
                            onSendMessage(
                                toSend,
                                if (task.interactive) selectedMode else null,
                                if (task.interactive) selectedModel else null,
                                if (task.interactive) selectedEffort else null,
                                applyWhen
                            ) {
                                inputText = ""
                            }
                        },
                        enabled = inputText.isNotBlank(),
                        shape = RoundedCornerShape(14.dp),
                        modifier = Modifier.height(52.dp)
                    ) {
                        Icon(Icons.AutoMirrored.Filled.Send, contentDescription = "傳送")
                    }
                }
            }
        }
    }

    // Bottom Sheet: Task Info, Desktop Artifacts, Skills Evidence, SSH/tmux & Timeline
    if (showInfoSheet) {
        ModalBottomSheet(
            onDismissRequest = { showInfoSheet = false }
        ) {
            LazyColumn(
                modifier = Modifier
                    .fillMaxWidth()
                    .padding(horizontal = 16.dp, vertical = 8.dp),
                verticalArrangement = Arrangement.spacedBy(14.dp)
            ) {
                item {
                    Text(
                        text = "任務詳情與成品下載",
                        style = MaterialTheme.typography.titleLarge,
                        fontWeight = FontWeight.Bold
                    )
                }

                // Desktop Jobs & Artifacts Section
                if (desktopJobs.isNotEmpty()) {
                    item {
                        Card(
                            modifier = Modifier.fillMaxWidth(),
                            shape = RoundedCornerShape(12.dp),
                            colors = CardDefaults.cardColors(containerColor = MaterialTheme.colorScheme.surfaceVariant)
                        ) {
                            Column(
                                modifier = Modifier.padding(14.dp),
                                verticalArrangement = Arrangement.spacedBy(8.dp)
                            ) {
                                Text(
                                    text = "跨機器桌面步驟與成品 (${desktopJobs.size})",
                                    style = MaterialTheme.typography.titleSmall,
                                    fontWeight = FontWeight.Bold
                                )
                                desktopJobs.forEach { job ->
                                    Text(
                                        text = "• ${job.machine} [${job.status}]：${job.reason}",
                                        style = MaterialTheme.typography.bodySmall,
                                        fontWeight = FontWeight.SemiBold
                                    )
                                    job.artifacts.forEach { art ->
                                        Row(
                                            modifier = Modifier.fillMaxWidth(),
                                            horizontalArrangement = Arrangement.SpaceBetween,
                                            verticalAlignment = Alignment.CenterVertically
                                        ) {
                                            Column(modifier = Modifier.weight(1f)) {
                                                Text(
                                                    text = art.filename,
                                                    style = MaterialTheme.typography.bodyMedium,
                                                    fontWeight = FontWeight.Medium
                                                )
                                                Text(
                                                    text = "${art.size / 1024} KB · SHA-256 ${art.sha256.take(10)}…",
                                                    style = MaterialTheme.typography.labelSmall,
                                                    color = MaterialTheme.colorScheme.onSurfaceVariant
                                                )
                                            }
                                            Button(onClick = { onDownloadArtifact(art) }) {
                                                Icon(Icons.Default.Download, contentDescription = null, modifier = Modifier.size(16.dp))
                                                Spacer(modifier = Modifier.width(4.dp))
                                                Text(if (art.filename.endsWith(".apk", true)) "下載安裝" else "下載")
                                            }
                                        }
                                    }
                                }
                            }
                        }
                    }
                }

                // Skills Evidence Section
                val skills = conversation?.skills.orEmpty()
                if (skills.isNotEmpty()) {
                    item {
                        Card(
                            modifier = Modifier.fillMaxWidth(),
                            shape = RoundedCornerShape(12.dp)
                        ) {
                            Column(
                                modifier = Modifier.padding(14.dp),
                                verticalArrangement = Arrangement.spacedBy(6.dp)
                            ) {
                                Text(
                                    text = "Skills 讀取證據 (${skills.size})",
                                    style = MaterialTheme.typography.titleSmall,
                                    fontWeight = FontWeight.Bold
                                )
                                skills.forEach { sk ->
                                    Text(
                                        text = "✓ ${sk.name} (${sk.path})",
                                        style = MaterialTheme.typography.bodySmall,
                                        fontFamily = FontFamily.Monospace
                                    )
                                }
                            }
                        }
                    }
                }

                // tmux / SSH & GitHub Backup Links
                item {
                    Card(
                        modifier = Modifier.fillMaxWidth(),
                        shape = RoundedCornerShape(12.dp)
                    ) {
                        Column(
                            modifier = Modifier.padding(14.dp),
                            verticalArrangement = Arrangement.spacedBy(8.dp)
                        ) {
                            Text(
                                text = "環境與接手工具",
                                style = MaterialTheme.typography.titleSmall,
                                fontWeight = FontWeight.Bold
                            )
                            Text("機器：${task.machine} | 路徑：${task.cwd}", style = MaterialTheme.typography.bodySmall)
                            val attachCmd = conversation?.attachCommand ?: task.attachCommand
                            if (!attachCmd.isNullOrBlank()) {
                                OutlinedButton(
                                    onClick = {
                                        copyTextToClipboard(context, "tmux attach", attachCmd)
                                        onShowToast("已複製 tmux 接手指令")
                                    },
                                    modifier = Modifier.fillMaxWidth()
                                ) {
                                    Text("複製 SSH / tmux 接手指令")
                                }
                            }
                            if (!task.githubUrl.isNullOrBlank()) {
                                OutlinedButton(
                                    onClick = {
                                        context.startActivity(Intent(Intent.ACTION_VIEW, Uri.parse(task.githubUrl)))
                                    },
                                    modifier = Modifier.fillMaxWidth()
                                ) {
                                    Text("開啟私人 GitHub 備份儲存庫")
                                }
                            }
                            if (task.status !in setOf("delivered", "failed", "canceled")) {
                                TextButton(
                                    onClick = {
                                        onCancelTask(task.id)
                                        showInfoSheet = false
                                    }
                                ) {
                                    Text("取消此任務", color = MaterialTheme.colorScheme.error)
                                }
                            }
                        }
                    }
                }

                // Event Timeline
                if (events.isNotEmpty()) {
                    item {
                        Text(
                            text = "事件紀錄 Timeline (${events.size})",
                            style = MaterialTheme.typography.titleSmall,
                            fontWeight = FontWeight.Bold
                        )
                    }
                    items(events.reversed().take(40), key = { it.id }) { ev ->
                        Row(
                            modifier = Modifier
                                .fillMaxWidth()
                                .padding(vertical = 2.dp),
                            horizontalArrangement = Arrangement.spacedBy(8.dp)
                        ) {
                            Text(
                                text = "[${ev.kind}]",
                                style = MaterialTheme.typography.labelSmall,
                                color = MaterialTheme.colorScheme.primary,
                                fontFamily = FontFamily.Monospace
                            )
                            Text(
                                text = ev.message,
                                style = MaterialTheme.typography.bodySmall
                            )
                        }
                    }
                }

                item { Spacer(modifier = Modifier.height(32.dp)) }
            }
        }
    }
}
