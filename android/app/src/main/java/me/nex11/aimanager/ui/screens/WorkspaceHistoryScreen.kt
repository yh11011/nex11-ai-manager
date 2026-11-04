package me.nex11.aimanager.ui.screens

import androidx.compose.foundation.clickable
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
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.filled.Folder
import androidx.compose.material.icons.filled.Search
import androidx.compose.material3.Card
import androidx.compose.material3.CardDefaults
import androidx.compose.material3.FilterChip
import androidx.compose.material3.Icon
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.OutlinedTextField
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.dp
import me.nex11.aimanager.data.TaskItem

data class WorkspaceGroup(
    val key: String,
    val machine: String,
    val cwd: String,
    val name: String,
    val tasks: List<TaskItem>
)

@Composable
fun WorkspaceHistoryScreen(
    tasks: List<TaskItem>,
    onOpenTask: (String) -> Unit,
    onApproveTask: (String) -> Unit
) {
    var searchQuery by remember { mutableStateOf("") }
    var statusFilter by remember { mutableStateOf("all") }
    var selectedWorkspaceKey by remember { mutableStateOf<String?>(null) }

    val groups = remember(tasks) {
        tasks.groupBy { "${it.machine}::${it.cwd.trimEnd('/', '\\')}" }
            .map { (key, list) ->
                val sample = list.first()
                val shortName = sample.cwd.trimEnd('/', '\\')
                    .substringAfterLast('/')
                    .substringAfterLast('\\')
                    .ifBlank { sample.cwd }
                WorkspaceGroup(
                    key = key,
                    machine = sample.machine,
                    cwd = sample.cwd,
                    name = shortName,
                    tasks = list
                )
            }
            .sortedByDescending { it.tasks.maxOfOrNull { t -> t.updatedAt } ?: 0L }
    }

    val filteredTasks = remember(tasks, searchQuery, statusFilter, selectedWorkspaceKey) {
        tasks.filter { task ->
            val groupMatch = selectedWorkspaceKey == null ||
                "${task.machine}::${task.cwd.trimEnd('/', '\\')}" == selectedWorkspaceKey

            val statusMatch = when (statusFilter) {
                "attention" -> task.needsAttention
                "running" -> task.status in setOf("queued", "claimed", "running", "waiting_input")
                "review" -> task.status in setOf("waiting_review", "delivered") && !task.humanApproved
                "approved" -> task.humanApproved
                "failed" -> task.status == "failed"
                else -> true
            }

            val q = searchQuery.trim().lowercase()
            val queryMatch = q.isEmpty() ||
                task.displayTitle.lowercase().contains(q) ||
                task.title.lowercase().contains(q) ||
                task.prompt.lowercase().contains(q) ||
                task.cwd.lowercase().contains(q)

            groupMatch && statusMatch && queryMatch
        }
    }

    LazyColumn(
        modifier = Modifier
            .fillMaxSize()
            .padding(horizontal = 16.dp),
        verticalArrangement = Arrangement.spacedBy(12.dp)
    ) {
        item {
            Spacer(modifier = Modifier.height(6.dp))
            Text(
                text = "WORKSPACES & HISTORY",
                style = MaterialTheme.typography.labelSmall,
                color = MaterialTheme.colorScheme.primary,
                fontWeight = FontWeight.Bold
            )
            Text(
                text = "專案工作夾與歷史任務",
                style = MaterialTheme.typography.headlineSmall,
                fontWeight = FontWeight.Bold
            )
        }

        item {
            OutlinedTextField(
                value = searchQuery,
                onValueChange = { searchQuery = it },
                placeholder = { Text("搜尋顯示標題、完整標題或任務內容…") },
                leadingIcon = { Icon(Icons.Default.Search, contentDescription = null) },
                singleLine = true,
                modifier = Modifier.fillMaxWidth(),
                shape = RoundedCornerShape(12.dp)
            )
        }

        // Workspace selector row
        item {
            Row(
                modifier = Modifier
                    .fillMaxWidth()
                    .horizontalScroll(rememberScrollState()),
                horizontalArrangement = Arrangement.spacedBy(8.dp)
            ) {
                FilterChip(
                    selected = selectedWorkspaceKey == null,
                    onClick = { selectedWorkspaceKey = null },
                    label = { Text("全部專案 (${tasks.size})") }
                )
                groups.forEach { group ->
                    FilterChip(
                        selected = selectedWorkspaceKey == group.key,
                        onClick = {
                            selectedWorkspaceKey = if (selectedWorkspaceKey == group.key) null else group.key
                        },
                        leadingIcon = {
                            Icon(Icons.Default.Folder, contentDescription = null)
                        },
                        label = {
                            Text(
                                text = "${group.name} · ${group.machine} (${group.tasks.size})",
                                maxLines = 1,
                                overflow = TextOverflow.Ellipsis
                            )
                        }
                    )
                }
            }
        }

        // Status filter row
        item {
            Row(
                modifier = Modifier
                    .fillMaxWidth()
                    .horizontalScroll(rememberScrollState()),
                horizontalArrangement = Arrangement.spacedBy(8.dp)
            ) {
                val filters = listOf(
                    "all" to "全部狀態",
                    "attention" to "待處理",
                    "running" to "執行中",
                    "review" to "待驗收",
                    "approved" to "已驗收",
                    "failed" to "失敗"
                )
                filters.forEach { (key, label) ->
                    FilterChip(
                        selected = statusFilter == key,
                        onClick = { statusFilter = key },
                        label = { Text(label) }
                    )
                }
            }
        }

        if (filteredTasks.isEmpty()) {
            item {
                Card(
                    modifier = Modifier.fillMaxWidth(),
                    shape = RoundedCornerShape(12.dp),
                    colors = CardDefaults.cardColors(containerColor = MaterialTheme.colorScheme.surface)
                ) {
                    Column(
                        modifier = Modifier.padding(24.dp),
                        horizontalAlignment = Alignment.CenterHorizontally
                    ) {
                        Text(
                            text = "沒有符合篩選條件的任務",
                            style = MaterialTheme.typography.bodyMedium,
                            color = MaterialTheme.colorScheme.onSurfaceVariant
                        )
                    }
                }
            }
        } else {
            items(filteredTasks, key = { it.id }) { task ->
                TaskQuickCard(
                    task = task,
                    onClick = { onOpenTask(task.id) },
                    onApprove = if (task.status in setOf("waiting_review", "delivered") && !task.humanApproved) {
                        { onApproveTask(task.id) }
                    } else null
                )
            }
        }

        item { Spacer(modifier = Modifier.height(24.dp)) }
    }
}
