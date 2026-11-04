package me.nex11.aimanager.ui.screens

import androidx.compose.foundation.horizontalScroll
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.items
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.material3.Button
import androidx.compose.material3.Card
import androidx.compose.material3.CardDefaults
import androidx.compose.material3.FilterChip
import androidx.compose.material3.FilledTonalButton
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.OutlinedButton
import androidx.compose.material3.OutlinedTextField
import androidx.compose.material3.Tab
import androidx.compose.material3.TabRow
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableIntStateOf
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.Modifier
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.unit.dp
import me.nex11.aimanager.data.AiPresetItem
import me.nex11.aimanager.data.ProjectItem
import me.nex11.aimanager.data.ScheduleItem
import me.nex11.aimanager.data.ScheduleRunItem
import me.nex11.aimanager.data.WorkspaceOption

@Composable
fun ProjectsAndSchedulesScreen(
    projects: List<ProjectItem>,
    schedules: List<ScheduleItem>,
    scheduleRuns: Map<String, List<ScheduleRunItem>>,
    presets: List<AiPresetItem>,
    workspaces: List<WorkspaceOption>,
    onCreateDraft: (title: String, idea: String) -> Unit,
    onPublishProject: (projectId: String, machine: String, cwd: String, simplePresetId: String, difficultPresetId: String) -> Unit,
    onApproveDirection: (projectId: String) -> Unit,
    onReviseDirection: (projectId: String, note: String) -> Unit,
    onCreateSchedule: (title: String, prompt: String, cron: String, timezone: String, presetId: String, cwd: String) -> Unit,
    onDisableSchedule: (scheduleId: String) -> Unit,
    onLoadScheduleRuns: (scheduleId: String) -> Unit,
    onOpenTask: (taskId: String) -> Unit
) {
    var tabIndex by remember { mutableIntStateOf(0) }

    // Draft Creation State
    var draftTitle by remember { mutableStateOf("") }
    var draftIdea by remember { mutableStateOf("") }

    // Schedule Creation State
    var schedTitle by remember { mutableStateOf("") }
    var schedPrompt by remember { mutableStateOf("") }
    var schedCron by remember { mutableStateOf("0 9 * * *") }
    var schedTimezone by remember { mutableStateOf("Asia/Taipei") }
    var schedCwd by remember(workspaces) {
        mutableStateOf(workspaces.firstOrNull()?.cwd ?: "/home/ubuntu/nex11/ai-manager")
    }
    var schedPresetId by remember(presets) {
        mutableStateOf(presets.firstOrNull { it.isDefault }?.id ?: presets.firstOrNull()?.id ?: "")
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
                text = "WORKFLOWS",
                style = MaterialTheme.typography.labelSmall,
                color = MaterialTheme.colorScheme.primary,
                fontWeight = FontWeight.Bold
            )
            Text(
                text = "完整專案與定期排程",
                style = MaterialTheme.typography.headlineSmall,
                fontWeight = FontWeight.Bold
            )
        }

        item {
            TabRow(selectedTabIndex = tabIndex) {
                Tab(
                    selected = tabIndex == 0,
                    onClick = { tabIndex = 0 },
                    text = { Text("完整專案 (${projects.size})") }
                )
                Tab(
                    selected = tabIndex == 1,
                    onClick = { tabIndex = 1 },
                    text = { Text("定期排程 (${schedules.size})") }
                )
            }
        }

        if (tabIndex == 0) {
            item {
                Card(
                    modifier = Modifier.fillMaxWidth(),
                    shape = RoundedCornerShape(14.dp),
                    colors = CardDefaults.cardColors(containerColor = MaterialTheme.colorScheme.surface)
                ) {
                    Column(
                        modifier = Modifier.padding(16.dp),
                        verticalArrangement = Arrangement.spacedBy(10.dp)
                    ) {
                        Text(
                            text = "新增專案草稿",
                            style = MaterialTheme.typography.titleMedium,
                            fontWeight = FontWeight.Bold
                        )
                        OutlinedTextField(
                            value = draftTitle,
                            onValueChange = { draftTitle = it },
                            label = { Text("專案名稱") },
                            singleLine = true,
                            modifier = Modifier.fillMaxWidth()
                        )
                        OutlinedTextField(
                            value = draftIdea,
                            onValueChange = { draftIdea = it },
                            label = { Text("專案目標與構想") },
                            minLines = 3,
                            modifier = Modifier.fillMaxWidth()
                        )
                        Button(
                            onClick = {
                                onCreateDraft(draftTitle, draftIdea)
                                draftTitle = ""
                                draftIdea = ""
                            },
                            enabled = draftTitle.isNotBlank() && draftIdea.isNotBlank(),
                            modifier = Modifier.fillMaxWidth()
                        ) {
                            Text("儲存專案草稿")
                        }
                    }
                }
            }

            items(projects, key = { it.id }) { proj ->
                var reviseNote by remember(proj.id) { mutableStateOf("") }
                var publishCwd by remember(proj.id, workspaces) {
                    mutableStateOf(proj.cwd ?: workspaces.firstOrNull()?.cwd ?: "/home/ubuntu/nex11/ai-manager")
                }
                val defaultPresetId = presets.firstOrNull { it.isDefault }?.id ?: presets.firstOrNull()?.id ?: ""

                Card(
                    modifier = Modifier.fillMaxWidth(),
                    shape = RoundedCornerShape(14.dp),
                    colors = CardDefaults.cardColors(containerColor = MaterialTheme.colorScheme.surface)
                ) {
                    Column(
                        modifier = Modifier.padding(16.dp),
                        verticalArrangement = Arrangement.spacedBy(8.dp)
                    ) {
                        Row(
                            modifier = Modifier.fillMaxWidth(),
                            horizontalArrangement = Arrangement.SpaceBetween
                        ) {
                            Text(
                                text = proj.title,
                                style = MaterialTheme.typography.titleMedium,
                                fontWeight = FontWeight.Bold
                            )
                            Text(
                                text = "${proj.status} · ${proj.phase}",
                                style = MaterialTheme.typography.labelSmall,
                                color = MaterialTheme.colorScheme.primary
                            )
                        }
                        Text(
                            text = proj.idea,
                            style = MaterialTheme.typography.bodyMedium
                        )
                        if (!proj.planText.isNullOrBlank()) {
                            Text(
                                text = "規劃摘要：\n${proj.planText.take(600)}",
                                style = MaterialTheme.typography.bodySmall,
                                color = MaterialTheme.colorScheme.onSurfaceVariant
                            )
                        }

                        if (proj.status == "draft" && defaultPresetId.isNotBlank()) {
                            OutlinedTextField(
                                value = publishCwd,
                                onValueChange = { publishCwd = it },
                                label = { Text("發布工作目錄 (cwd)") },
                                singleLine = true,
                                modifier = Modifier.fillMaxWidth()
                            )
                            Button(
                                onClick = {
                                    onPublishProject(proj.id, "vps", publishCwd, defaultPresetId, defaultPresetId)
                                },
                                modifier = Modifier.fillMaxWidth()
                            ) {
                                Text("發布並啟動專案規劃")
                            }
                        }

                        if (proj.status == "waiting_direction") {
                            Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                                Button(onClick = { onApproveDirection(proj.id) }) {
                                    Text("核准方向並執行")
                                }
                            }
                            OutlinedTextField(
                                value = reviseNote,
                                onValueChange = { reviseNote = it },
                                label = { Text("修正方向指示") },
                                modifier = Modifier.fillMaxWidth()
                            )
                            if (reviseNote.isNotBlank()) {
                                OutlinedButton(
                                    onClick = {
                                        onReviseDirection(proj.id, reviseNote)
                                        reviseNote = ""
                                    }
                                ) {
                                    Text("送出方向修正")
                                }
                            }
                        }
                    }
                }
            }
        } else {
            // Schedules Tab
            item {
                Card(
                    modifier = Modifier.fillMaxWidth(),
                    shape = RoundedCornerShape(14.dp),
                    colors = CardDefaults.cardColors(containerColor = MaterialTheme.colorScheme.surface)
                ) {
                    Column(
                        modifier = Modifier.padding(16.dp),
                        verticalArrangement = Arrangement.spacedBy(10.dp)
                    ) {
                        Text(
                            text = "新增定期排程",
                            style = MaterialTheme.typography.titleMedium,
                            fontWeight = FontWeight.Bold
                        )
                        OutlinedTextField(
                            value = schedTitle,
                            onValueChange = { schedTitle = it },
                            label = { Text("排程名稱") },
                            singleLine = true,
                            modifier = Modifier.fillMaxWidth()
                        )
                        Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                            OutlinedTextField(
                                value = schedCron,
                                onValueChange = { schedCron = it },
                                label = { Text("Cron 表達式 (5 欄)") },
                                singleLine = true,
                                modifier = Modifier.weight(1f)
                            )
                            OutlinedTextField(
                                value = schedTimezone,
                                onValueChange = { schedTimezone = it },
                                label = { Text("時區") },
                                singleLine = true,
                                modifier = Modifier.weight(1f)
                            )
                        }
                        if (presets.isNotEmpty()) {
                            Row(
                                modifier = Modifier.horizontalScroll(rememberScrollState()),
                                horizontalArrangement = Arrangement.spacedBy(6.dp)
                            ) {
                                presets.forEach { p ->
                                    FilterChip(
                                        selected = schedPresetId == p.id,
                                        onClick = { schedPresetId = p.id },
                                        label = { Text(p.name) }
                                    )
                                }
                            }
                        }
                        OutlinedTextField(
                            value = schedCwd,
                            onValueChange = { schedCwd = it },
                            label = { Text("工作目錄 (cwd)") },
                            singleLine = true,
                            modifier = Modifier.fillMaxWidth()
                        )
                        OutlinedTextField(
                            value = schedPrompt,
                            onValueChange = { schedPrompt = it },
                            label = { Text("排程執行提示詞") },
                            minLines = 3,
                            modifier = Modifier.fillMaxWidth()
                        )
                        Button(
                            onClick = {
                                onCreateSchedule(schedTitle, schedPrompt, schedCron, schedTimezone, schedPresetId, schedCwd)
                                schedTitle = ""
                                schedPrompt = ""
                            },
                            enabled = schedTitle.isNotBlank() && schedPrompt.isNotBlank() && schedPresetId.isNotBlank(),
                            modifier = Modifier.fillMaxWidth()
                        ) {
                            Text("建立定期排程")
                        }
                    }
                }
            }

            items(schedules, key = { it.id }) { sched ->
                val runs = scheduleRuns[sched.id].orEmpty()
                Card(
                    modifier = Modifier.fillMaxWidth(),
                    shape = RoundedCornerShape(14.dp),
                    colors = CardDefaults.cardColors(containerColor = MaterialTheme.colorScheme.surface)
                ) {
                    Column(
                        modifier = Modifier.padding(16.dp),
                        verticalArrangement = Arrangement.spacedBy(8.dp)
                    ) {
                        Row(
                            modifier = Modifier.fillMaxWidth(),
                            horizontalArrangement = Arrangement.SpaceBetween
                        ) {
                            Text(
                                text = sched.title,
                                style = MaterialTheme.typography.titleMedium,
                                fontWeight = FontWeight.Bold
                            )
                            Text(
                                text = if (sched.enabled) "啟用中" else "已停用",
                                style = MaterialTheme.typography.labelSmall,
                                color = if (sched.enabled) MaterialTheme.colorScheme.primary else MaterialTheme.colorScheme.error
                            )
                        }
                        Text(
                            text = "Cron: ${sched.cron} (${sched.timezone}) · ${sched.cwd}",
                            style = MaterialTheme.typography.bodySmall,
                            color = MaterialTheme.colorScheme.onSurfaceVariant
                        )
                        Text(text = sched.prompt, style = MaterialTheme.typography.bodySmall)
                        Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                            FilledTonalButton(onClick = { onLoadScheduleRuns(sched.id) }) {
                                Text("查看執行紀錄")
                            }
                            if (sched.enabled) {
                                OutlinedButton(onClick = { onDisableSchedule(sched.id) }) {
                                    Text("停用排程")
                                }
                            }
                        }
                        runs.take(5).forEach { run ->
                            Row(
                                modifier = Modifier.fillMaxWidth(),
                                horizontalArrangement = Arrangement.SpaceBetween
                            ) {
                                Text(
                                    text = "${run.title} [${run.status}]",
                                    style = MaterialTheme.typography.bodySmall
                                )
                                OutlinedButton(onClick = { onOpenTask(run.taskId) }) {
                                    Text("查看任務")
                                }
                            }
                        }
                    }
                }
            }
        }

        item { Spacer(modifier = Modifier.height(24.dp)) }
    }
}
