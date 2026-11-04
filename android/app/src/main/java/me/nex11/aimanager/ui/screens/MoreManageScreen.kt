package me.nex11.aimanager.ui.screens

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
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.foundation.text.selection.SelectionContainer
import androidx.compose.material3.Button
import androidx.compose.material3.Card
import androidx.compose.material3.CardDefaults
import androidx.compose.material3.Checkbox
import androidx.compose.material3.FilterChip
import androidx.compose.material3.FilledTonalButton
import androidx.compose.material3.LinearProgressIndicator
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.OutlinedButton
import androidx.compose.material3.OutlinedTextField
import androidx.compose.material3.Switch
import androidx.compose.material3.Tab
import androidx.compose.material3.TabRow
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableIntStateOf
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.text.font.FontFamily
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.unit.dp
import me.nex11.aimanager.data.AiPresetItem
import me.nex11.aimanager.data.ExternalEntryItem
import me.nex11.aimanager.data.ExternalRecordItem
import me.nex11.aimanager.data.MachineStatusItem
import me.nex11.aimanager.data.MobileReleaseInfo
import me.nex11.aimanager.data.QuotaSummary

@Composable
fun MoreManageScreen(
    externalRecords: List<ExternalRecordItem>,
    externalEntries: Map<String, List<ExternalEntryItem>>,
    quota: QuotaSummary?,
    quotaHistory: List<QuotaSummary>,
    presets: List<AiPresetItem>,
    modelSwitchDefault: String,
    machines: List<MachineStatusItem>,
    toolsInventory: Map<String, String>,
    mobileRelease: MobileReleaseInfo?,
    darkTheme: Boolean,
    onToggleDarkTheme: (Boolean) -> Unit,
    onLoadExternalEntries: (String) -> Unit,
    onRefreshQuotaLive: () -> Unit,
    onSavePreset: (
        presetId: String?,
        name: String,
        provider: String,
        machine: String,
        codexModel: String?,
        codexEffort: String?,
        review: Boolean,
        backup: Boolean,
        isDefault: Boolean
    ) -> Unit,
    onDeletePreset: (String) -> Unit,
    onSaveModelSwitchDefault: (String) -> Unit,
    onApproveCliCode: (String) -> Unit,
    onLoadToolsInventory: () -> Unit,
    onDownloadMobileApk: () -> Unit,
    onShowToast: (String) -> Unit,
    onLogout: () -> Unit
) {
    val context = LocalContext.current
    var tabIndex by remember { mutableIntStateOf(0) }

    // Preset Editor State
    var presetName by remember { mutableStateOf("") }
    var presetMachine by remember { mutableStateOf("vps") }
    var presetProvider by remember { mutableStateOf("codex") }
    var presetModel by remember { mutableStateOf("gpt-5.4") }
    var presetEffort by remember { mutableStateOf("high") }
    var presetReview by remember { mutableStateOf(false) }
    var presetBackup by remember { mutableStateOf(true) }
    var presetDefault by remember { mutableStateOf(false) }

    // CLI Approval State
    var cliCode by remember { mutableStateOf("") }

    LazyColumn(
        modifier = Modifier
            .fillMaxSize()
            .padding(horizontal = 16.dp),
        verticalArrangement = Arrangement.spacedBy(14.dp)
    ) {
        item {
            Spacer(modifier = Modifier.height(6.dp))
            Text(
                text = "MANAGEMENT & TOOLS",
                style = MaterialTheme.typography.labelSmall,
                color = MaterialTheme.colorScheme.primary,
                fontWeight = FontWeight.Bold
            )
            Text(
                text = "外部紀錄、額度與裝置管理",
                style = MaterialTheme.typography.headlineSmall,
                fontWeight = FontWeight.Bold
            )
        }

        item {
            TabRow(selectedTabIndex = tabIndex) {
                Tab(selected = tabIndex == 0, onClick = { tabIndex = 0 }, text = { Text("外部紀錄") })
                Tab(selected = tabIndex == 1, onClick = { tabIndex = 1 }, text = { Text("用量額度") })
                Tab(selected = tabIndex == 2, onClick = { tabIndex = 2 }, text = { Text("設定組合") })
                Tab(selected = tabIndex == 3, onClick = { tabIndex = 3 }, text = { Text("裝置與更新") })
            }
        }

        when (tabIndex) {
            0 -> {
                item {
                    Text(
                        text = "直接 tmux 外部工作紀錄（唯讀收錄，不派工）",
                        style = MaterialTheme.typography.bodySmall,
                        color = MaterialTheme.colorScheme.onSurfaceVariant
                    )
                }
                if (externalRecords.isEmpty()) {
                    item {
                        Card(
                            modifier = Modifier.fillMaxWidth(),
                            shape = RoundedCornerShape(12.dp)
                        ) {
                            Text(
                                text = "目前尚無外部 tmux 工作紀錄",
                                modifier = Modifier.padding(20.dp),
                                style = MaterialTheme.typography.bodyMedium
                            )
                        }
                    }
                } else {
                    items(externalRecords, key = { it.id }) { rec ->
                        val entries = externalEntries[rec.id].orEmpty()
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
                                    horizontalArrangement = Arrangement.SpaceBetween
                                ) {
                                    Text(
                                        text = rec.title,
                                        style = MaterialTheme.typography.titleMedium,
                                        fontWeight = FontWeight.Bold
                                    )
                                    Text(
                                        text = rec.state,
                                        style = MaterialTheme.typography.labelSmall,
                                        color = MaterialTheme.colorScheme.primary
                                    )
                                }
                                Text(
                                    text = "${rec.cwd} · ${rec.entryCount} 筆分段",
                                    style = MaterialTheme.typography.bodySmall,
                                    color = MaterialTheme.colorScheme.onSurfaceVariant
                                )
                                if (!rec.lastPreview.isNullOrBlank()) {
                                    Text(
                                        text = rec.lastPreview,
                                        style = MaterialTheme.typography.bodySmall
                                    )
                                }
                                Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                                    FilledTonalButton(onClick = { onLoadExternalEntries(rec.id) }) {
                                        Text("展開紀錄內容")
                                    }
                                    OutlinedButton(
                                        onClick = {
                                            copyTextToClipboard(context, "tmux attach", rec.attachCommand)
                                            onShowToast("已複製 tmux 接手指令")
                                        }
                                    ) {
                                        Text("複製接手指令")
                                    }
                                }
                                if (entries.isNotEmpty()) {
                                    entries.takeLast(15).forEach { en ->
                                        SelectionContainer {
                                            Text(
                                                text = "[${en.kind}] ${en.text}",
                                                style = MaterialTheme.typography.bodySmall,
                                                fontFamily = FontFamily.Monospace
                                            )
                                        }
                                    }
                                }
                            }
                        }
                    }
                }
            }

            1 -> {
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
                            Row(
                                modifier = Modifier.fillMaxWidth(),
                                horizontalArrangement = Arrangement.SpaceBetween,
                                verticalAlignment = Alignment.CenterVertically
                            ) {
                                Text(
                                    text = "Codex 即時額度查詢",
                                    style = MaterialTheme.typography.titleMedium,
                                    fontWeight = FontWeight.Bold
                                )
                                Button(onClick = onRefreshQuotaLive) {
                                    Text("立即查詢並記錄")
                                }
                            }
                            if (quota != null) {
                                Text(
                                    text = quota.summary.ifBlank { "方案：${quota.planType ?: "Codex"}" },
                                    style = MaterialTheme.typography.bodyMedium
                                )
                                quota.windows.forEach { w ->
                                    Column(verticalArrangement = Arrangement.spacedBy(4.dp)) {
                                        Row(
                                            modifier = Modifier.fillMaxWidth(),
                                            horizontalArrangement = Arrangement.SpaceBetween
                                        ) {
                                            Text(w.name, style = MaterialTheme.typography.labelMedium)
                                            Text(
                                                "已用 ${w.usedPercent}% / 剩餘 ${w.remainingPercent}%",
                                                style = MaterialTheme.typography.labelMedium
                                            )
                                        }
                                        LinearProgressIndicator(
                                            progress = { (w.usedPercent / 100f).coerceIn(0f, 1f) },
                                            modifier = Modifier.fillMaxWidth()
                                        )
                                    }
                                }
                            }
                        }
                    }
                }

                items(quotaHistory.take(15)) { item ->
                    Card(
                        modifier = Modifier.fillMaxWidth(),
                        shape = RoundedCornerShape(12.dp)
                    ) {
                        Column(modifier = Modifier.padding(12.dp)) {
                            Text(text = item.summary, style = MaterialTheme.typography.bodySmall)
                        }
                    }
                }
            }

            2 -> {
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
                                text = "對話模型切換預設時機",
                                style = MaterialTheme.typography.titleMedium,
                                fontWeight = FontWeight.Bold
                            )
                            Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                                FilterChip(
                                    selected = modelSwitchDefault == "next_turn",
                                    onClick = { onSaveModelSwitchDefault("next_turn") },
                                    label = { Text("下回合套用 (next_turn)") }
                                )
                                FilterChip(
                                    selected = modelSwitchDefault == "immediate",
                                    onClick = { onSaveModelSwitchDefault("immediate") },
                                    label = { Text("立即重開回合套用 (immediate)") }
                                )
                            }
                        }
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
                            verticalArrangement = Arrangement.spacedBy(10.dp)
                        ) {
                            Text(
                                text = "新增 AI 設定組合",
                                style = MaterialTheme.typography.titleMedium,
                                fontWeight = FontWeight.Bold
                            )
                            OutlinedTextField(
                                value = presetName,
                                onValueChange = { presetName = it },
                                label = { Text("組合名稱") },
                                singleLine = true,
                                modifier = Modifier.fillMaxWidth()
                            )
                            Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                                OutlinedTextField(
                                    value = presetMachine,
                                    onValueChange = { presetMachine = it },
                                    label = { Text("機器 (vps/桌面)") },
                                    singleLine = true,
                                    modifier = Modifier.weight(1f)
                                )
                                OutlinedTextField(
                                    value = presetModel,
                                    onValueChange = { presetModel = it },
                                    label = { Text("Codex 模型") },
                                    singleLine = true,
                                    modifier = Modifier.weight(1f)
                                )
                            }
                            Row(verticalAlignment = Alignment.CenterVertically) {
                                Checkbox(checked = presetReview, onCheckedChange = { presetReview = it })
                                Text("Codex 審查")
                                Spacer(modifier = Modifier.weight(1f))
                                Checkbox(checked = presetBackup, onCheckedChange = { presetBackup = it })
                                Text("GitHub 備份")
                            }
                            Row(verticalAlignment = Alignment.CenterVertically) {
                                Checkbox(checked = presetDefault, onCheckedChange = { presetDefault = it })
                                Text("設為預設快速發布組合")
                            }
                            Button(
                                onClick = {
                                    onSavePreset(
                                        null,
                                        presetName,
                                        presetProvider,
                                        presetMachine,
                                        presetModel,
                                        presetEffort,
                                        presetReview,
                                        presetBackup,
                                        presetDefault
                                    )
                                    presetName = ""
                                },
                                enabled = presetName.isNotBlank(),
                                modifier = Modifier.fillMaxWidth()
                            ) {
                                Text("儲存組合")
                            }
                        }
                    }
                }

                items(presets, key = { it.id }) { p ->
                    Card(
                        modifier = Modifier.fillMaxWidth(),
                        shape = RoundedCornerShape(12.dp)
                    ) {
                        Row(
                            modifier = Modifier
                                .fillMaxWidth()
                                .padding(14.dp),
                            horizontalArrangement = Arrangement.SpaceBetween,
                            verticalAlignment = Alignment.CenterVertically
                        ) {
                            Column(modifier = Modifier.weight(1f)) {
                                Text(
                                    text = "${p.name}${if (p.isDefault) " (預設)" else ""}",
                                    style = MaterialTheme.typography.titleSmall,
                                    fontWeight = FontWeight.Bold
                                )
                                Text(
                                    text = "${p.machine} · ${p.provider} · ${p.codexModel ?: "預設"} (${p.codexEffort ?: "預設"})",
                                    style = MaterialTheme.typography.bodySmall
                                )
                            }
                            OutlinedButton(onClick = { onDeletePreset(p.id) }) {
                                Text("刪除")
                            }
                        }
                    }
                }
            }

            3 -> {
                // Mobile APK Update & Appearance Card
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
                                text = "Android 手機版更新與外觀",
                                style = MaterialTheme.typography.titleMedium,
                                fontWeight = FontWeight.Bold
                            )
                            Row(
                                modifier = Modifier.fillMaxWidth(),
                                horizontalArrangement = Arrangement.SpaceBetween,
                                verticalAlignment = Alignment.CenterVertically
                            ) {
                                Text("深色主題模式")
                                Switch(checked = darkTheme, onCheckedChange = onToggleDarkTheme)
                            }
                            if (mobileRelease?.available == true) {
                                Text(
                                    text = "伺服器已發布最新 APK：版本 ${mobileRelease.versionName ?: "1.0.0"} (commit ${mobileRelease.commit?.take(8)})",
                                    style = MaterialTheme.typography.bodySmall,
                                    color = MaterialTheme.colorScheme.onSurfaceVariant
                                )
                                Button(
                                    onClick = onDownloadMobileApk,
                                    modifier = Modifier.fillMaxWidth()
                                ) {
                                    Text("下載並安裝最新 Android 手機版 APK")
                                }
                            } else {
                                Text(
                                    text = "你也可以在「任務詳情 → 成品下載」直接下載跨機器步驟建置出的 APK。",
                                    style = MaterialTheme.typography.bodySmall,
                                    color = MaterialTheme.colorScheme.onSurfaceVariant
                                )
                            }
                        }
                    }
                }

                // CLI Device Approval Card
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
                                text = "核准管理 CLI (taskctl login)",
                                style = MaterialTheme.typography.titleMedium,
                                fontWeight = FontWeight.Bold
                            )
                            OutlinedTextField(
                                value = cliCode,
                                onValueChange = { cliCode = it },
                                label = { Text("輸入 CLI 顯示的驗證碼") },
                                singleLine = true,
                                modifier = Modifier.fillMaxWidth()
                            )
                            Button(
                                onClick = {
                                    onApproveCliCode(cliCode)
                                    cliCode = ""
                                },
                                enabled = cliCode.isNotBlank(),
                                modifier = Modifier.fillMaxWidth()
                            ) {
                                Text("核准 CLI 登入")
                            }
                        }
                    }
                }

                // Tools Inventory Card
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
                            Row(
                                modifier = Modifier.fillMaxWidth(),
                                horizontalArrangement = Arrangement.SpaceBetween,
                                verticalAlignment = Alignment.CenterVertically
                            ) {
                                Text(
                                    text = "VPS 與桌面端工具清單 (TOOLS.md)",
                                    style = MaterialTheme.typography.titleMedium,
                                    fontWeight = FontWeight.Bold
                                )
                                FilledTonalButton(onClick = onLoadToolsInventory) {
                                    Text("載入清單")
                                }
                            }
                            toolsInventory.forEach { (machine, md) ->
                                Text(
                                    text = "[$machine]",
                                    style = MaterialTheme.typography.labelMedium,
                                    color = MaterialTheme.colorScheme.primary,
                                    fontWeight = FontWeight.Bold
                                )
                                SelectionContainer {
                                    Text(
                                        text = md.take(1500),
                                        style = MaterialTheme.typography.bodySmall,
                                        fontFamily = FontFamily.Monospace
                                    )
                                }
                            }
                        }
                    }
                }

                item {
                    OutlinedButton(
                        onClick = onLogout,
                        modifier = Modifier.fillMaxWidth()
                    ) {
                        Text("登出 AI Manager", color = MaterialTheme.colorScheme.error)
                    }
                }
            }
        }

        item { Spacer(modifier = Modifier.height(24.dp)) }
    }
}
