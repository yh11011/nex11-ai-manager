package me.nex11.aimanager.ui.screens

import androidx.compose.foundation.horizontalScroll
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.ExperimentalLayoutApi
import androidx.compose.foundation.layout.FlowRow
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.material3.Button
import androidx.compose.material3.Card
import androidx.compose.material3.CardDefaults
import androidx.compose.material3.Checkbox
import androidx.compose.material3.FilterChip
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.OutlinedTextField
import androidx.compose.material3.Tab
import androidx.compose.material3.TabRow
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableIntStateOf
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.unit.dp
import me.nex11.aimanager.data.AiPresetItem
import me.nex11.aimanager.data.CodexModelOption
import me.nex11.aimanager.data.MachineStatusItem
import me.nex11.aimanager.data.WorkspaceOption

@OptIn(ExperimentalLayoutApi::class)
@Composable
fun CreateTaskScreen(
    presets: List<AiPresetItem>,
    machines: List<MachineStatusItem>,
    workspacesByMachine: Map<String, List<WorkspaceOption>>,
    codexModels: List<CodexModelOption>,
    isLoading: Boolean,
    onRequestWorkspaces: (String) -> Unit,
    onCreateQuickTask: (prompt: String, cwd: String, title: String?, presetId: String?, codexMode: String) -> Unit,
    onCreateCustomTask: (
        prompt: String,
        machine: String,
        cwd: String,
        provider: String,
        title: String?,
        codexMode: String,
        codexModel: String?,
        codexEffort: String?,
        review: Boolean,
        backup: Boolean
    ) -> Unit
) {
    var tabIndex by remember { mutableIntStateOf(0) }
    var title by remember { mutableStateOf("") }
    var prompt by remember { mutableStateOf("") }
    var codexMode by remember { mutableStateOf("direct") }

    val defaultPreset = remember(presets) {
        presets.firstOrNull { it.isDefault } ?: presets.firstOrNull()
    }
    var selectedPresetId by remember(defaultPreset) { mutableStateOf(defaultPreset?.id) }
    val activePreset = presets.firstOrNull { it.id == selectedPresetId } ?: defaultPreset

    var customMachine by remember { mutableStateOf("vps") }
    var customProvider by remember { mutableStateOf("codex") }
    var customModel by remember { mutableStateOf("gpt-5.4") }
    var customEffort by remember { mutableStateOf("high") }
    var customReview by remember { mutableStateOf(false) }
    var customBackup by remember { mutableStateOf(true) }

    val targetMachine = if (tabIndex == 0) (activePreset?.machine ?: "vps") else customMachine
    val workspaces = workspacesByMachine[targetMachine].orEmpty()
    var cwd by remember(targetMachine, workspaces) {
        mutableStateOf(workspaces.firstOrNull()?.cwd ?: "/home/ubuntu/nex11/ai-manager")
    }

    LaunchedEffect(targetMachine) {
        onRequestWorkspaces(targetMachine)
    }

    LazyColumn(
        modifier = Modifier
            .fillMaxSize()
            .padding(horizontal = 16.dp),
        verticalArrangement = Arrangement.spacedBy(14.dp)
    ) {
        item {
            Spacer(modifier = Modifier.height(6.dp))
            Text(
                text = "CREATE TASK",
                style = MaterialTheme.typography.labelSmall,
                color = MaterialTheme.colorScheme.primary,
                fontWeight = FontWeight.Bold
            )
            Text(
                text = "發布新 AI 任務",
                style = MaterialTheme.typography.headlineSmall,
                fontWeight = FontWeight.Bold
            )
        }

        item {
            TabRow(selectedTabIndex = tabIndex) {
                Tab(
                    selected = tabIndex == 0,
                    onClick = { tabIndex = 0 },
                    text = { Text("快速發布 (預設組合)") }
                )
                Tab(
                    selected = tabIndex == 1,
                    onClick = { tabIndex = 1 },
                    text = { Text("自訂設定發布") }
                )
            }
        }

        item {
            Card(
                modifier = Modifier.fillMaxWidth(),
                shape = RoundedCornerShape(14.dp),
                colors = CardDefaults.cardColors(containerColor = MaterialTheme.colorScheme.surface)
            ) {
                Column(
                    modifier = Modifier.padding(16.dp),
                    verticalArrangement = Arrangement.spacedBy(12.dp)
                ) {
                    if (tabIndex == 0) {
                        Text(
                            text = "選擇 AI 設定組合",
                            style = MaterialTheme.typography.labelMedium,
                            fontWeight = FontWeight.SemiBold
                        )
                        FlowRow(
                            horizontalArrangement = Arrangement.spacedBy(8.dp),
                            verticalArrangement = Arrangement.spacedBy(6.dp)
                        ) {
                            presets.forEach { preset ->
                                FilterChip(
                                    selected = activePreset?.id == preset.id,
                                    onClick = { selectedPresetId = preset.id },
                                    label = {
                                        Text("${preset.name} (${preset.machine} · ${preset.provider})")
                                    }
                                )
                            }
                        }
                    } else {
                        Text(
                            text = "執行機器",
                            style = MaterialTheme.typography.labelMedium,
                            fontWeight = FontWeight.SemiBold
                        )
                        val machineOptions = remember(machines) {
                            val names = machines.filter { !it.disabled }.map { it.name }.toMutableSet()
                            names.add("vps")
                            names.toList()
                        }
                        Row(
                            modifier = Modifier.horizontalScroll(rememberScrollState()),
                            horizontalArrangement = Arrangement.spacedBy(8.dp)
                        ) {
                            machineOptions.forEach { m ->
                                FilterChip(
                                    selected = customMachine == m,
                                    onClick = { customMachine = m },
                                    label = { Text(m) }
                                )
                            }
                        }

                        Text(
                            text = "執行 AI",
                            style = MaterialTheme.typography.labelMedium,
                            fontWeight = FontWeight.SemiBold
                        )
                        Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                            listOf("codex" to "Codex", "agy" to "Antigravity", "both" to "兩個 AI 討論").forEach { (k, label) ->
                                FilterChip(
                                    selected = customProvider == k,
                                    onClick = { customProvider = k },
                                    label = { Text(label) }
                                )
                            }
                        }

                        if (customProvider != "agy") {
                            Text(
                                text = "Codex 模型與推理強度",
                                style = MaterialTheme.typography.labelMedium,
                                fontWeight = FontWeight.SemiBold
                            )
                            FlowRow(
                                horizontalArrangement = Arrangement.spacedBy(6.dp),
                                verticalArrangement = Arrangement.spacedBy(4.dp)
                            ) {
                                val models = codexModels.ifEmpty {
                                    listOf(
                                        CodexModelOption("gpt-5.4", "GPT-5.4", listOf("low", "medium", "high", "xhigh"), "high")
                                    )
                                }
                                models.forEach { m ->
                                    FilterChip(
                                        selected = customModel == m.id,
                                        onClick = { customModel = m.id },
                                        label = { Text(m.name) }
                                    )
                                }
                            }
                            Row(horizontalArrangement = Arrangement.spacedBy(6.dp)) {
                                listOf("low", "medium", "high", "xhigh").forEach { eff ->
                                    FilterChip(
                                        selected = customEffort == eff,
                                        onClick = { customEffort = eff },
                                        label = { Text(eff) }
                                    )
                                }
                            }
                        }
                    }

                    // Workspace Picker
                    Text(
                        text = "工作專案目錄 ($targetMachine)",
                        style = MaterialTheme.typography.labelMedium,
                        fontWeight = FontWeight.SemiBold
                    )
                    if (workspaces.isNotEmpty()) {
                        Row(
                            modifier = Modifier
                                .fillMaxWidth()
                                .horizontalScroll(rememberScrollState()),
                            horizontalArrangement = Arrangement.spacedBy(8.dp)
                        ) {
                            workspaces.forEach { ws ->
                                FilterChip(
                                    selected = cwd == ws.cwd,
                                    onClick = { cwd = ws.cwd },
                                    label = { Text(ws.name) }
                                )
                            }
                        }
                    }

                    OutlinedTextField(
                        value = cwd,
                        onValueChange = { cwd = it },
                        label = { Text("專案路徑 (cwd)") },
                        singleLine = true,
                        modifier = Modifier.fillMaxWidth()
                    )

                    // Native Mode (Direct / Plan / Goal)
                    Text(
                        text = "Codex 執行模式",
                        style = MaterialTheme.typography.labelMedium,
                        fontWeight = FontWeight.SemiBold
                    )
                    Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                        listOf(
                            "direct" to "Direct (直接實作)",
                            "plan" to "Plan (先規劃)",
                            "goal" to "Goal (自主推進)"
                        ).forEach { (key, label) ->
                            FilterChip(
                                selected = codexMode == key,
                                onClick = { codexMode = key },
                                label = { Text(label) }
                            )
                        }
                    }

                    OutlinedTextField(
                        value = title,
                        onValueChange = { title = it },
                        label = { Text("任務標題（選填，留空自動依內容產生）") },
                        singleLine = true,
                        modifier = Modifier.fillMaxWidth()
                    )

                    OutlinedTextField(
                        value = prompt,
                        onValueChange = { prompt = it },
                        label = { Text("工作內容與驗收要求") },
                        minLines = 5,
                        maxLines = 12,
                        modifier = Modifier.fillMaxWidth()
                    )

                    if (tabIndex == 1) {
                        Row(verticalAlignment = Alignment.CenterVertically) {
                            Checkbox(checked = customReview, onCheckedChange = { customReview = it })
                            Text("完成後交 Codex 審查")
                        }
                        Row(verticalAlignment = Alignment.CenterVertically) {
                            Checkbox(checked = customBackup, onCheckedChange = { customBackup = it })
                            Text("工作前後備份到私人 GitHub 儲存庫")
                        }
                    }

                    Button(
                        onClick = {
                            if (tabIndex == 0) {
                                onCreateQuickTask(
                                    prompt,
                                    cwd,
                                    title.ifBlank { null },
                                    activePreset?.id,
                                    codexMode
                                )
                            } else {
                                onCreateCustomTask(
                                    prompt,
                                    customMachine,
                                    cwd,
                                    customProvider,
                                    title.ifBlank { null },
                                    codexMode,
                                    customModel,
                                    customEffort,
                                    customReview,
                                    customBackup
                                )
                            }
                        },
                        enabled = !isLoading && prompt.isNotBlank() && cwd.isNotBlank(),
                        modifier = Modifier
                            .fillMaxWidth()
                            .height(48.dp),
                        shape = RoundedCornerShape(12.dp)
                    ) {
                        Text("立即發布任務", fontWeight = FontWeight.Bold)
                    }
                }
            }
        }

        item { Spacer(modifier = Modifier.height(24.dp)) }
    }
}
