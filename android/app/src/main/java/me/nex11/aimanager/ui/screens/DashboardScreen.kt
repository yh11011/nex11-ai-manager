package me.nex11.aimanager.ui.screens

import androidx.compose.foundation.background
import androidx.compose.foundation.clickable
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
import androidx.compose.foundation.shape.CircleShape
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.filled.Add
import androidx.compose.material.icons.filled.CheckCircle
import androidx.compose.material.icons.filled.NotificationsActive
import androidx.compose.material.icons.filled.Refresh
import androidx.compose.material3.Button
import androidx.compose.material3.ButtonDefaults
import androidx.compose.material3.Card
import androidx.compose.material3.CardDefaults
import androidx.compose.material3.FilledTonalButton
import androidx.compose.material3.Icon
import androidx.compose.material3.IconButton
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Surface
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.dp
import me.nex11.aimanager.data.MachineStatusItem
import me.nex11.aimanager.data.ProjectItem
import me.nex11.aimanager.data.QuotaSummary
import me.nex11.aimanager.data.TaskItem
import me.nex11.aimanager.ui.theme.statusBadgeColors
import me.nex11.aimanager.ui.theme.statusLabel

@OptIn(ExperimentalLayoutApi::class)
@Composable
fun DashboardScreen(
    tasks: List<TaskItem>,
    projects: List<ProjectItem>,
    machines: List<MachineStatusItem>,
    quota: QuotaSummary?,
    onOpenTask: (String) -> Unit,
    onApproveTask: (String) -> Unit,
    onCreateTaskClick: () -> Unit,
    onRefreshClick: () -> Unit
) {
    val attentionTasks = tasks.filter { it.pendingRequestCount > 0 || it.uncertainRequestCount > 0 }
    val runningTasks = tasks.filter { it.status in setOf("queued", "claimed", "running", "waiting_quota", "upload_pending") }
    val waitingReviewTasks = tasks.filter { it.status in setOf("waiting_review", "delivered", "waiting_input") && !it.humanApproved }
    val approvedTasks = tasks.filter { it.humanApproved }
    val draftProjects = projects.filter { it.status == "draft" }

    LazyColumn(
        modifier = Modifier
            .fillMaxSize()
            .padding(horizontal = 16.dp),
        verticalArrangement = Arrangement.spacedBy(14.dp)
    ) {
        item {
            Spacer(modifier = Modifier.height(6.dp))
            Row(
                modifier = Modifier.fillMaxWidth(),
                horizontalArrangement = Arrangement.SpaceBetween,
                verticalAlignment = Alignment.CenterVertically
            ) {
                Column(modifier = Modifier.weight(1f)) {
                    Text(
                        text = "OVERVIEW",
                        style = MaterialTheme.typography.labelSmall,
                        color = MaterialTheme.colorScheme.primary,
                        fontWeight = FontWeight.Bold
                    )
                    Text(
                        text = "待我處理",
                        style = MaterialTheme.typography.headlineSmall,
                        fontWeight = FontWeight.Bold
                    )
                }
                IconButton(onClick = onRefreshClick) {
                    Icon(Icons.Default.Refresh, contentDescription = "重新整理")
                }
                Button(
                    onClick = onCreateTaskClick,
                    shape = RoundedCornerShape(10.dp)
                ) {
                    Icon(Icons.Default.Add, contentDescription = null, modifier = Modifier.size(18.dp))
                    Spacer(modifier = Modifier.width(4.dp))
                    Text("新增任務")
                }
            }
        }

        item { MobileReadinessCard() }

        // Needs Attention Section (Questions, Waiting Review, Failed)
        if (attentionTasks.isNotEmpty()) {
            item {
                Card(
                    modifier = Modifier.fillMaxWidth(),
                    shape = RoundedCornerShape(14.dp),
                    colors = CardDefaults.cardColors(
                        containerColor = MaterialTheme.colorScheme.primaryContainer.copy(alpha = 0.55f)
                    )
                ) {
                    Column(
                        modifier = Modifier.padding(14.dp),
                        verticalArrangement = Arrangement.spacedBy(10.dp)
                    ) {
                        Row(verticalAlignment = Alignment.CenterVertically) {
                            Icon(
                                Icons.Default.NotificationsActive,
                                contentDescription = null,
                                tint = MaterialTheme.colorScheme.primary,
                                modifier = Modifier.size(20.dp)
                            )
                            Spacer(modifier = Modifier.width(8.dp))
                            Text(
                                text = "需要你處理的事項 (${attentionTasks.size})",
                                style = MaterialTheme.typography.titleMedium,
                                fontWeight = FontWeight.Bold
                            )
                        }

                        attentionTasks.forEach { task ->
                            TaskQuickCard(
                                task = task,
                                onClick = { onOpenTask(task.id) },
                                onApprove = if (task.status in setOf("waiting_review", "delivered", "waiting_input") && !task.humanApproved) {
                                    { onApproveTask(task.id) }
                                } else null
                            )
                        }
                    }
                }
            }
        }

        val blockedTasks = tasks.filter { it.status == "failed" || (it.status == "paused" && !it.error.isNullOrBlank()) }
        if (blockedTasks.isNotEmpty()) {
            item { Text("需要處理的異常 (${blockedTasks.size})", style = MaterialTheme.typography.titleMedium) }
            items(blockedTasks, key = { "blocked_${it.id}" }) { task ->
                TaskQuickCard(task = task, onClick = { onOpenTask(task.id) }, onApprove = null)
            }
        }

        // System Status & Machines Row
        item {
            Card(
                modifier = Modifier.fillMaxWidth(),
                shape = RoundedCornerShape(14.dp),
                colors = CardDefaults.cardColors(containerColor = MaterialTheme.colorScheme.surface)
            ) {
                Column(
                    modifier = Modifier.padding(14.dp),
                    verticalArrangement = Arrangement.spacedBy(8.dp)
                ) {
                    Row(
                        modifier = Modifier.fillMaxWidth(),
                        horizontalArrangement = Arrangement.SpaceBetween,
                        verticalAlignment = Alignment.CenterVertically
                    ) {
                        Text(
                            text = "連線機器與 Codex 額度",
                            style = MaterialTheme.typography.titleSmall,
                            fontWeight = FontWeight.SemiBold
                        )
                        if (quota != null && quota.planType != null) {
                            Text(
                                text = "方案：${quota.planType}",
                                style = MaterialTheme.typography.labelSmall,
                                color = MaterialTheme.colorScheme.primary
                            )
                        }
                    }

                    FlowRow(
                        horizontalArrangement = Arrangement.spacedBy(10.dp),
                        verticalArrangement = Arrangement.spacedBy(6.dp)
                    ) {
                        val effectiveMachines = if (machines.isEmpty()) {
                            listOf(MachineStatusItem("vps", "VPS 主機", "vps", System.currentTimeMillis() / 1000, false))
                        } else machines
                        effectiveMachines.forEach { m ->
                            val online = m.isOnline
                            Surface(
                                shape = RoundedCornerShape(20.dp),
                                color = MaterialTheme.colorScheme.surfaceVariant
                            ) {
                                Row(
                                    modifier = Modifier.padding(horizontal = 10.dp, vertical = 5.dp),
                                    verticalAlignment = Alignment.CenterVertically
                                ) {
                                    Box(
                                        modifier = Modifier
                                            .size(8.dp)
                                            .clip(CircleShape)
                                            .background(if (online) Color(0xFF2E7D32) else Color(0xFF9E9E9E))
                                    )
                                    Spacer(modifier = Modifier.width(6.dp))
                                    Text(
                                        text = "${m.label ?: m.name} (${if (online) "在線" else "離線"})",
                                        style = MaterialTheme.typography.labelMedium
                                    )
                                }
                            }
                        }
                    }

                    if (quota != null && quota.windows.isNotEmpty()) {
                        Row(
                            modifier = Modifier.fillMaxWidth(),
                            horizontalArrangement = Arrangement.spacedBy(12.dp)
                        ) {
                            quota.windows.take(2).forEach { w ->
                                Text(
                                    text = "${w.name}：已用 ${w.usedPercent}%（剩餘 ${w.remainingPercent}%）",
                                    style = MaterialTheme.typography.bodySmall,
                                    color = MaterialTheme.colorScheme.onSurfaceVariant
                                )
                            }
                        }
                    }
                }
            }
        }

        // 4-Stage Lifecycle Summary Grid
        item {
            Row(
                modifier = Modifier.fillMaxWidth(),
                horizontalArrangement = Arrangement.spacedBy(10.dp)
            ) {
                StageMetricCard(
                    modifier = Modifier.weight(1f),
                    step = "01",
                    title = "草稿",
                    count = draftProjects.size,
                    subtitle = "待發布專案"
                )
                StageMetricCard(
                    modifier = Modifier.weight(1f),
                    step = "02",
                    title = "正在執行",
                    count = runningTasks.size,
                    subtitle = "進行中／待回覆"
                )
            }
            Spacer(modifier = Modifier.height(10.dp))
            Row(
                modifier = Modifier.fillMaxWidth(),
                horizontalArrangement = Arrangement.spacedBy(10.dp)
            ) {
                StageMetricCard(
                    modifier = Modifier.weight(1f),
                    step = "03",
                    title = "待審查",
                    count = waitingReviewTasks.size,
                    subtitle = "等待驗收確認"
                )
                StageMetricCard(
                    modifier = Modifier.weight(1f),
                    step = "04",
                    title = "已驗收",
                    count = approvedTasks.size,
                    subtitle = "本人已確認"
                )
            }
        }

        // Running & Recent Tasks List
        item {
            Text(
                text = "最近任務動態",
                style = MaterialTheme.typography.titleMedium,
                fontWeight = FontWeight.Bold,
                modifier = Modifier.padding(top = 4.dp)
            )
        }

        items(tasks.take(25), key = { it.id }) { task ->
            TaskQuickCard(
                task = task,
                onClick = { onOpenTask(task.id) },
                onApprove = if (task.status in setOf("waiting_review", "delivered", "waiting_input") && !task.humanApproved) {
                    { onApproveTask(task.id) }
                } else null
            )
        }

        item { Spacer(modifier = Modifier.height(24.dp)) }
    }
}

@Composable
private fun StageMetricCard(
    modifier: Modifier = Modifier,
    step: String,
    title: String,
    count: Int,
    subtitle: String
) {
    Card(
        modifier = modifier,
        shape = RoundedCornerShape(14.dp),
        colors = CardDefaults.cardColors(containerColor = MaterialTheme.colorScheme.surface)
    ) {
        Column(modifier = Modifier.padding(14.dp)) {
            Row(
                modifier = Modifier.fillMaxWidth(),
                horizontalArrangement = Arrangement.SpaceBetween
            ) {
                Text(
                    text = step,
                    style = MaterialTheme.typography.labelSmall,
                    color = MaterialTheme.colorScheme.primary,
                    fontWeight = FontWeight.Bold
                )
                Text(
                    text = count.toString(),
                    style = MaterialTheme.typography.titleLarge,
                    fontWeight = FontWeight.Bold,
                    color = MaterialTheme.colorScheme.primary
                )
            }
            Text(
                text = title,
                style = MaterialTheme.typography.titleSmall,
                fontWeight = FontWeight.SemiBold
            )
            Text(
                text = subtitle,
                style = MaterialTheme.typography.bodySmall,
                color = MaterialTheme.colorScheme.onSurfaceVariant
            )
        }
    }
}

@Composable
fun TaskQuickCard(
    task: TaskItem,
    onClick: () -> Unit,
    onApprove: (() -> Unit)? = null
) {
    val (badgeBg, badgeFg) = statusBadgeColors(task.status, task.humanApproved)
    val workspaceName = task.cwd.trimEnd('/', '\\').substringAfterLast('/').substringAfterLast('\\').ifBlank { task.cwd }

    Card(
        modifier = Modifier
            .fillMaxWidth()
            .clickable(onClick = onClick),
        shape = RoundedCornerShape(12.dp),
        colors = CardDefaults.cardColors(containerColor = MaterialTheme.colorScheme.surface),
        elevation = CardDefaults.cardElevation(defaultElevation = 1.dp)
    ) {
        Column(
            modifier = Modifier.padding(14.dp),
            verticalArrangement = Arrangement.spacedBy(6.dp)
        ) {
            Row(
                modifier = Modifier.fillMaxWidth(),
                horizontalArrangement = Arrangement.SpaceBetween,
                verticalAlignment = Alignment.CenterVertically
            ) {
                Surface(
                    shape = RoundedCornerShape(6.dp),
                    color = badgeBg
                ) {
                    Text(
                        text = statusLabel(task.status, task.humanApproved),
                        color = badgeFg,
                        style = MaterialTheme.typography.labelSmall,
                        fontWeight = FontWeight.Bold,
                        modifier = Modifier.padding(horizontal = 8.dp, vertical = 3.dp)
                    )
                }

                Row(
                    horizontalArrangement = Arrangement.spacedBy(6.dp),
                    verticalAlignment = Alignment.CenterVertically
                ) {
                    if (task.pendingRequestCount > 0) {
                        Surface(
                            shape = RoundedCornerShape(6.dp),
                            color = Color(0xFFFFF3CD)
                        ) {
                            Text(
                                text = "AI 提問 (${task.pendingRequestCount})",
                                color = Color(0xFF856404),
                                style = MaterialTheme.typography.labelSmall,
                                fontWeight = FontWeight.Bold,
                                modifier = Modifier.padding(horizontal = 8.dp, vertical = 3.dp)
                            )
                        }
                    }
                    if (task.codexMode != "direct") {
                        Surface(
                            shape = RoundedCornerShape(6.dp),
                            color = MaterialTheme.colorScheme.secondaryContainer
                        ) {
                            Text(
                                text = task.codexMode.uppercase(),
                                color = MaterialTheme.colorScheme.onSecondaryContainer,
                                style = MaterialTheme.typography.labelSmall,
                                modifier = Modifier.padding(horizontal = 6.dp, vertical = 2.dp)
                            )
                        }
                    }
                    Text(
                        text = "${task.machine} · $workspaceName",
                        style = MaterialTheme.typography.labelSmall,
                        color = MaterialTheme.colorScheme.onSurfaceVariant,
                        maxLines = 1,
                        overflow = TextOverflow.Ellipsis
                    )
                }
            }

            Text(
                text = task.effectiveTitle,
                style = MaterialTheme.typography.titleMedium,
                fontWeight = FontWeight.SemiBold,
                maxLines = 2,
                overflow = TextOverflow.Ellipsis
            )

            if (task.phase.isNotBlank()) {
                Text(
                    text = task.phase,
                    style = MaterialTheme.typography.bodySmall,
                    color = MaterialTheme.colorScheme.onSurfaceVariant,
                    maxLines = 1,
                    overflow = TextOverflow.Ellipsis
                )
            }

            if (onApprove != null) {
                Row(
                    modifier = Modifier.fillMaxWidth(),
                    horizontalArrangement = Arrangement.End
                ) {
                    FilledTonalButton(
                        onClick = onApprove,
                        contentPadding = ButtonDefaults.TextButtonContentPadding
                    ) {
                        Icon(Icons.Default.CheckCircle, contentDescription = null, modifier = Modifier.size(16.dp))
                        Spacer(modifier = Modifier.width(4.dp))
                        Text("本人驗收確認", style = MaterialTheme.typography.labelMedium)
                    }
                }
            }
        }
    }
}
