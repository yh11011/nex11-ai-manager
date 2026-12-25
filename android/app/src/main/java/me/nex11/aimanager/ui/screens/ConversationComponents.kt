package me.nex11.aimanager.ui.screens

import android.content.ClipData
import android.content.ClipboardManager
import android.content.Context
import androidx.compose.foundation.background
import androidx.compose.foundation.clickable
import androidx.compose.foundation.horizontalScroll
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.ExperimentalLayoutApi
import androidx.compose.foundation.layout.FlowRow
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.foundation.text.selection.SelectionContainer
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.filled.ContentCopy
import androidx.compose.material.icons.filled.ExpandLess
import androidx.compose.material.icons.filled.ExpandMore
import androidx.compose.material.icons.filled.Terminal
import androidx.compose.material3.Button
import androidx.compose.material3.Card
import androidx.compose.material3.CardDefaults
import androidx.compose.material3.FilledTonalButton
import androidx.compose.material3.Icon
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.OutlinedButton
import androidx.compose.material3.OutlinedTextField
import androidx.compose.material3.RadioButton
import androidx.compose.material3.Surface
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.runtime.Composable
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateMapOf
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.text.font.FontFamily
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.input.PasswordVisualTransformation
import androidx.compose.ui.text.input.VisualTransformation
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.dp
import me.nex11.aimanager.data.ConversationEntryItem
import me.nex11.aimanager.data.ConversationRequestItem
import me.nex11.aimanager.data.ConversationUserMessage

@Composable
fun UserMessageCard(
    message: ConversationUserMessage,
    onCopy: (String) -> Unit
) {
    Column(
        modifier = Modifier.fillMaxWidth(),
        horizontalAlignment = Alignment.End
    ) {
        Surface(
            shape = RoundedCornerShape(16.dp, 16.dp, 4.dp, 16.dp),
            color = MaterialTheme.colorScheme.primaryContainer,
            modifier = Modifier.fillMaxWidth(0.88f)
        ) {
            Column(modifier = Modifier.padding(12.dp)) {
                SelectionContainer {
                    Text(
                        text = message.text,
                        style = MaterialTheme.typography.bodyMedium,
                        color = MaterialTheme.colorScheme.onPrimaryContainer
                    )
                }
                Spacer(modifier = Modifier.height(6.dp))
                Row(
                    modifier = Modifier.fillMaxWidth(),
                    horizontalArrangement = Arrangement.SpaceBetween,
                    verticalAlignment = Alignment.CenterVertically
                ) {
                    Text(
                        text = message.deliveryBadgeText,
                        style = MaterialTheme.typography.labelSmall,
                        color = if (message.state in setOf("failed", "uncertain")) {
                            MaterialTheme.colorScheme.error
                        } else {
                            MaterialTheme.colorScheme.onPrimaryContainer.copy(alpha = 0.75f)
                        }
                    )
                    Text(
                        text = "複製",
                        style = MaterialTheme.typography.labelSmall,
                        color = MaterialTheme.colorScheme.primary,
                        modifier = Modifier.clickable { onCopy(message.text) }
                    )
                }
            }
        }
    }
}

@Composable
fun ConversationItemCard(
    entry: ConversationEntryItem,
    onCopy: (String) -> Unit
) {
    when (entry.type) {
        "userMessage" -> {
            // Runtime echo of user prompt (shown if no local message entry duplicates it)
            val contentArr = entry.payload.optJSONArray("content")
            val text = buildString {
                if (contentArr != null) {
                    for (i in 0 until contentArr.length()) {
                        val part = contentArr.optJSONObject(i)
                        if (part != null && part.optString("type") == "text") {
                            append(part.optString("text", ""))
                        }
                    }
                }
                if (isEmpty()) append(entry.text)
            }
            if (text.isNotBlank()) {
                Surface(
                    shape = RoundedCornerShape(14.dp),
                    color = MaterialTheme.colorScheme.secondaryContainer.copy(alpha = 0.6f),
                    modifier = Modifier.fillMaxWidth()
                ) {
                    Column(modifier = Modifier.padding(12.dp)) {
                        Text(
                            text = "指令輸入",
                            style = MaterialTheme.typography.labelSmall,
                            color = MaterialTheme.colorScheme.primary,
                            fontWeight = FontWeight.Bold
                        )
                        SelectionContainer {
                            Text(
                                text = text,
                                style = MaterialTheme.typography.bodyMedium
                            )
                        }
                    }
                }
            }
        }

        "agentMessage", "plan" -> {
            val isPlan = entry.type == "plan"
            Card(
                modifier = Modifier.fillMaxWidth(),
                shape = RoundedCornerShape(14.dp),
                colors = CardDefaults.cardColors(
                    containerColor = if (isPlan) {
                        MaterialTheme.colorScheme.secondaryContainer.copy(alpha = 0.45f)
                    } else {
                        MaterialTheme.colorScheme.surface
                    }
                )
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
                            text = if (isPlan) "CODEX 規劃方案 (Plan)" else "Codex 回覆",
                            style = MaterialTheme.typography.labelSmall,
                            color = MaterialTheme.colorScheme.primary,
                            fontWeight = FontWeight.Bold
                        )
                        if (entry.status == "inProgress") {
                            Text(
                                text = "串流輸出中…",
                                style = MaterialTheme.typography.labelSmall,
                                color = MaterialTheme.colorScheme.tertiary
                            )
                        }
                    }
                    FormattedMessageBody(text = entry.text, onCopy = onCopy)
                }
            }
        }

        "commandExecution" -> {
            var expanded by remember { mutableStateOf(entry.status == "inProgress") }
            val cmd = entry.command
            val output = entry.aggregatedOutput
            val exit = entry.exitCode

            Surface(
                shape = RoundedCornerShape(10.dp),
                color = MaterialTheme.colorScheme.surfaceVariant.copy(alpha = 0.7f),
                modifier = Modifier
                    .fillMaxWidth()
                    .clickable { expanded = !expanded }
            ) {
                Column(modifier = Modifier.padding(10.dp)) {
                    Row(
                        modifier = Modifier.fillMaxWidth(),
                        verticalAlignment = Alignment.CenterVertically,
                        horizontalArrangement = Arrangement.SpaceBetween
                    ) {
                        Row(
                            modifier = Modifier.weight(1f),
                            verticalAlignment = Alignment.CenterVertically
                        ) {
                            Icon(
                                Icons.Default.Terminal,
                                contentDescription = null,
                                modifier = Modifier.size(16.dp),
                                tint = MaterialTheme.colorScheme.primary
                            )
                            Spacer(modifier = Modifier.width(6.dp))
                            Text(
                                text = "$ $cmd",
                                style = MaterialTheme.typography.bodySmall,
                                fontFamily = FontFamily.Monospace,
                                maxLines = if (expanded) 4 else 1,
                                overflow = TextOverflow.Ellipsis
                            )
                        }
                        Row(verticalAlignment = Alignment.CenterVertically) {
                            if (exit != null) {
                                Text(
                                    text = "exit $exit",
                                    style = MaterialTheme.typography.labelSmall,
                                    color = if (exit == 0) MaterialTheme.colorScheme.primary else MaterialTheme.colorScheme.error,
                                    modifier = Modifier.padding(horizontal = 6.dp)
                                )
                            } else if (entry.status == "inProgress") {
                                Text(
                                    text = "執行中",
                                    style = MaterialTheme.typography.labelSmall,
                                    color = MaterialTheme.colorScheme.tertiary,
                                    modifier = Modifier.padding(horizontal = 6.dp)
                                )
                            }
                            Icon(
                                if (expanded) Icons.Default.ExpandLess else Icons.Default.ExpandMore,
                                contentDescription = null,
                                modifier = Modifier.size(18.dp)
                            )
                        }
                    }

                    if (expanded && output.isNotBlank()) {
                        Spacer(modifier = Modifier.height(8.dp))
                        Surface(
                            shape = RoundedCornerShape(8.dp),
                            color = Color(0xFF161B18),
                            modifier = Modifier.fillMaxWidth()
                        ) {
                            SelectionContainer {
                                Text(
                                    text = output.takeLast(4000),
                                    color = Color(0xFFD7E3DA),
                                    style = MaterialTheme.typography.bodySmall,
                                    fontFamily = FontFamily.Monospace,
                                    modifier = Modifier
                                        .padding(10.dp)
                                        .horizontalScroll(rememberScrollState())
                                )
                            }
                        }
                    }
                }
            }
        }

        "fileChange" -> {
            var expanded by remember { mutableStateOf(false) }
            val changesArr = entry.payload.optJSONArray("changes")
            val count = changesArr?.length() ?: 0

            Surface(
                shape = RoundedCornerShape(10.dp),
                color = MaterialTheme.colorScheme.surfaceVariant.copy(alpha = 0.7f),
                modifier = Modifier
                    .fillMaxWidth()
                    .clickable { expanded = !expanded }
            ) {
                Column(modifier = Modifier.padding(10.dp)) {
                    Row(
                        modifier = Modifier.fillMaxWidth(),
                        horizontalArrangement = Arrangement.SpaceBetween,
                        verticalAlignment = Alignment.CenterVertically
                    ) {
                        Text(
                            text = "檔案變更 ($count 個檔案)",
                            style = MaterialTheme.typography.labelMedium,
                            fontWeight = FontWeight.SemiBold
                        )
                        Icon(
                            if (expanded) Icons.Default.ExpandLess else Icons.Default.ExpandMore,
                            contentDescription = null,
                            modifier = Modifier.size(18.dp)
                        )
                    }
                    if (expanded && changesArr != null) {
                        Spacer(modifier = Modifier.height(6.dp))
                        for (i in 0 until changesArr.length()) {
                            val ch = changesArr.optJSONObject(i) ?: continue
                            val path = ch.optString("path", "")
                            val diff = ch.optString("diff", "")
                            Text(
                                text = "• $path",
                                style = MaterialTheme.typography.labelSmall,
                                fontFamily = FontFamily.Monospace,
                                fontWeight = FontWeight.Bold
                            )
                            if (diff.isNotBlank()) {
                                Surface(
                                    shape = RoundedCornerShape(6.dp),
                                    color = Color(0xFF161B18),
                                    modifier = Modifier
                                        .fillMaxWidth()
                                        .padding(vertical = 4.dp)
                                ) {
                                    Text(
                                        text = diff.take(2000),
                                        color = Color(0xFFD7E3DA),
                                        style = MaterialTheme.typography.bodySmall,
                                        fontFamily = FontFamily.Monospace,
                                        modifier = Modifier
                                            .padding(8.dp)
                                            .horizontalScroll(rememberScrollState())
                                    )
                                }
                            }
                        }
                    }
                }
            }
        }

        "turnPlan" -> {
            val stepsArr = entry.payload.optJSONArray("plan")
            if (stepsArr != null && stepsArr.length() > 0) {
                Surface(
                    shape = RoundedCornerShape(10.dp),
                    color = MaterialTheme.colorScheme.surfaceVariant,
                    modifier = Modifier.fillMaxWidth()
                ) {
                    Column(
                        modifier = Modifier.padding(12.dp),
                        verticalArrangement = Arrangement.spacedBy(4.dp)
                    ) {
                        Text(
                            text = "回合工作步驟",
                            style = MaterialTheme.typography.labelSmall,
                            fontWeight = FontWeight.Bold,
                            color = MaterialTheme.colorScheme.primary
                        )
                        for (i in 0 until stepsArr.length()) {
                            val st = stepsArr.optJSONObject(i) ?: continue
                            val status = st.optString("status", "pending")
                            val mark = when (status) {
                                "completed" -> "✓"
                                "inProgress" -> "◉"
                                else -> "○"
                            }
                            Text(
                                text = "$mark ${st.optString("step", "")}",
                                style = MaterialTheme.typography.bodySmall
                            )
                        }
                    }
                }
            }
        }
    }
}

@Composable
fun FormattedMessageBody(
    text: String,
    onCopy: (String) -> Unit
) {
    val segments = remember(text) { splitMarkdownCodeBlocks(text) }

    Column(verticalArrangement = Arrangement.spacedBy(8.dp)) {
        segments.forEach { seg ->
            if (seg.isCode) {
                Surface(
                    shape = RoundedCornerShape(8.dp),
                    color = Color(0xFF161B18),
                    modifier = Modifier.fillMaxWidth()
                ) {
                    Column(modifier = Modifier.padding(10.dp)) {
                        Row(
                            modifier = Modifier.fillMaxWidth(),
                            horizontalArrangement = Arrangement.SpaceBetween,
                            verticalAlignment = Alignment.CenterVertically
                        ) {
                            Text(
                                text = seg.language.ifBlank { "code" },
                                style = MaterialTheme.typography.labelSmall,
                                color = Color(0xFF9CD4B2)
                            )
                            Row(
                                modifier = Modifier.clickable { onCopy(seg.content) },
                                verticalAlignment = Alignment.CenterVertically
                            ) {
                                Icon(
                                    Icons.Default.ContentCopy,
                                    contentDescription = "複製",
                                    tint = Color(0xFF9CD4B2),
                                    modifier = Modifier.size(14.dp)
                                )
                                Spacer(modifier = Modifier.width(4.dp))
                                Text(
                                    text = "複製",
                                    style = MaterialTheme.typography.labelSmall,
                                    color = Color(0xFF9CD4B2)
                                )
                            }
                        }
                        Spacer(modifier = Modifier.height(4.dp))
                        SelectionContainer {
                            Text(
                                text = seg.content,
                                color = Color(0xFFE6EFE9),
                                style = MaterialTheme.typography.bodySmall,
                                fontFamily = FontFamily.Monospace,
                                modifier = Modifier.horizontalScroll(rememberScrollState())
                            )
                        }
                    }
                }
            } else if (seg.content.isNotBlank()) {
                SelectionContainer {
                    Text(
                        text = seg.content.trim(),
                        style = MaterialTheme.typography.bodyMedium
                    )
                }
            }
        }
    }
}

private data class MarkdownSegment(
    val isCode: Boolean,
    val language: String,
    val content: String
)

private fun splitMarkdownCodeBlocks(raw: String): List<MarkdownSegment> {
    val regex = Regex("""```([A-Za-z0-9_-]*)\n([\s\S]*?)```""")
    val result = mutableListOf<MarkdownSegment>()
    var lastIndex = 0
    for (match in regex.findAll(raw)) {
        if (match.range.first > lastIndex) {
            result.add(MarkdownSegment(false, "", raw.substring(lastIndex, match.range.first)))
        }
        result.add(
            MarkdownSegment(
                isCode = true,
                language = match.groupValues[1],
                content = match.groupValues[2].trimEnd('\n')
            )
        )
        lastIndex = match.range.last + 1
    }
    if (lastIndex < raw.length) {
        result.add(MarkdownSegment(false, "", raw.substring(lastIndex)))
    }
    return if (result.isEmpty()) listOf(MarkdownSegment(false, "", raw)) else result
}

@OptIn(ExperimentalLayoutApi::class)
@Composable
fun RequestInteractionCard(
    request: ConversationRequestItem,
    onSubmitUserInput: (Map<String, List<String>>) -> Unit,
    onSubmitApproval: (String) -> Unit,
    onSubmitMcpAction: (String) -> Unit,
    onSubmitForm: (org.json.JSONObject) -> Unit
) {
    Card(
        modifier = Modifier.fillMaxWidth(),
        shape = RoundedCornerShape(14.dp),
        colors = CardDefaults.cardColors(
            containerColor = MaterialTheme.colorScheme.secondaryContainer
        ),
        elevation = CardDefaults.cardElevation(defaultElevation = 2.dp)
    ) {
        Column(
            modifier = Modifier.padding(14.dp),
            verticalArrangement = Arrangement.spacedBy(10.dp)
        ) {
            Row(
                modifier = Modifier.fillMaxWidth(),
                horizontalArrangement = Arrangement.SpaceBetween,
                verticalAlignment = Alignment.CenterVertically
            ) {
                Text(
                    text = when (request.method) {
                        "item/tool/requestUserInput" -> "AI 提問（等待你的回答）"
                        "item/commandExecution/requestApproval" -> "命令執行權限確認"
                        "item/fileChange/requestApproval" -> "檔案修改權限確認"
                        "item/permissions/requestApproval" -> "工具權限確認"
                        else -> "MCP 外部驗證／表單請求"
                    },
                    style = MaterialTheme.typography.titleSmall,
                    color = MaterialTheme.colorScheme.onSecondaryContainer,
                    fontWeight = FontWeight.Bold
                )
                Text(
                    text = when (request.state) {
                        "answering" -> "送交回答中…"
                        "uncertain" -> "送達結果待確認"
                        else -> "待處理"
                    },
                    style = MaterialTheme.typography.labelSmall,
                    color = MaterialTheme.colorScheme.onSecondaryContainer
                )
            }

            if (request.method == "item/tool/requestUserInput") {
                val questions = request.questions
                val context = LocalContext.current
                val session = remember { me.nex11.aimanager.data.AuthSessionStore(context) }
                val draftStore = remember { runCatching { me.nex11.aimanager.data.AnswerOutbox(context) }.getOrNull() }
                val draftKey = "draft_${request.id}"
                val storedDraft = remember(request.id) { draftStore?.all()?.get(draftKey)?.takeIf {
                    it.optString("server") == session.getServerUrl() && it.optString("user") == session.username.value &&
                    it.optString("version") == request.version
                } }
                val selectedOption = remember(request.id) { mutableStateMapOf<String, String>().apply {
                    val values = storedDraft?.optJSONObject("selected")
                    values?.keys()?.forEach { put(it, values.getString(it)) }
                } }
                val customInputs = remember(request.id) { mutableStateMapOf<String, String>().apply {
                    val values = storedDraft?.optJSONObject("custom")
                    values?.keys()?.forEach { put(it, values.getString(it)) }
                } }
                var draftFailed by remember(request.id) { mutableStateOf(false) }
                fun saveAnswers() {
                    val privateIds = questions.filter { it.isSecret }.map { it.id }.toSet()
                    draftFailed = runCatching { draftStore?.save(draftKey, org.json.JSONObject().put("state", "draft")
                        .put("server", session.getServerUrl()).put("user", session.username.value)
                        .put("version", request.version)
                        .put("selected", org.json.JSONObject(selectedOption.filterKeys { it !in privateIds }))
                        .put("custom", org.json.JSONObject(customInputs.filterKeys { it !in privateIds }))) }.isFailure
                }
                if (draftStore == null || draftFailed) Text("無法安全保存草稿，請保持此畫面開啟")

                questions.forEach { q ->
                    Column(verticalArrangement = Arrangement.spacedBy(6.dp)) {
                        if (q.header.isNotBlank()) {
                            Text(
                                text = q.header,
                                style = MaterialTheme.typography.labelMedium,
                                color = MaterialTheme.colorScheme.onSecondaryContainer,
                                fontWeight = FontWeight.Bold
                            )
                        }
                        Text(
                            text = q.question,
                            style = MaterialTheme.typography.bodyMedium,
                            color = MaterialTheme.colorScheme.onSurface,
                            fontWeight = FontWeight.Medium
                        )

                        q.options.forEach { opt ->
                            Row(
                                modifier = Modifier
                                    .fillMaxWidth()
                                    .clickable { selectedOption[q.id] = opt.label; customInputs.remove(q.id); saveAnswers() }
                                    .padding(vertical = 2.dp),
                                verticalAlignment = Alignment.CenterVertically
                            ) {
                                RadioButton(
                                    selected = selectedOption[q.id] == opt.label,
                                    onClick = { selectedOption[q.id] = opt.label; customInputs.remove(q.id); saveAnswers() }
                                )
                                Column {
                                    Text(
                                        text = opt.label,
                                        style = MaterialTheme.typography.bodyMedium,
                                        color = MaterialTheme.colorScheme.onSurface,
                                        fontWeight = FontWeight.SemiBold
                                    )
                                    if (opt.description.isNotBlank()) {
                                        Text(
                                            text = opt.description,
                                            style = MaterialTheme.typography.bodySmall,
                                            color = MaterialTheme.colorScheme.onSurfaceVariant
                                        )
                                    }
                                }
                            }
                        }

                        if (q.options.isEmpty() || q.isOther) {
                            OutlinedTextField(
                                value = customInputs[q.id] ?: "",
                                onValueChange = {
                                    customInputs[q.id] = it
                                    if (it.isNotBlank()) selectedOption.remove(q.id)
                                    saveAnswers()
                                },
                                label = { Text(if (q.isSecret) "輸入私密內容" else "自訂補充或直接輸入回答") },
                                visualTransformation = if (q.isSecret) PasswordVisualTransformation() else VisualTransformation.None,
                                modifier = Modifier.fillMaxWidth()
                            )
                        }
                    }
                }

                Button(
                    onClick = {
                        val map = linkedMapOf<String, List<String>>()
                        questions.forEach { q ->
                            val custom = customInputs[q.id]?.trim().orEmpty()
                            val chosen = selectedOption[q.id]?.trim().orEmpty()
                            val finalAns = if (custom.isNotBlank()) listOf(custom)
                            else if (chosen.isNotBlank()) listOf(chosen)
                            else emptyList()
                            map[q.id] = finalAns
                        }
                        onSubmitUserInput(map)
                    },
                    enabled = request.state == "pending" && questions.all { !selectedOption[it.id].isNullOrBlank() || !customInputs[it.id].isNullOrBlank() },
                    modifier = Modifier.fillMaxWidth()
                ) {
                    Text(if (request.state == "uncertain") "送達待確認，請更新狀態" else "送出回答")
                }
            } else if (request.method == "mcpServer/elicitation/request") {
                ExternalDecisionCard(request, onSubmitForm)
            } else {
                val cmd = request.params.optString("command", "")
                val reason = request.params.optString("reason", "")
                if (cmd.isNotBlank()) {
                    Surface(
                        shape = RoundedCornerShape(8.dp),
                        color = Color(0xFF161B18),
                        modifier = Modifier.fillMaxWidth()
                    ) {
                        Text(
                            text = "$ $cmd",
                            color = Color(0xFFE6EFE9),
                            fontFamily = FontFamily.Monospace,
                            style = MaterialTheme.typography.bodySmall,
                            modifier = Modifier.padding(10.dp)
                        )
                    }
                }
                if (reason.isNotBlank()) {
                    Text(text = reason, style = MaterialTheme.typography.bodySmall, color = MaterialTheme.colorScheme.onSurfaceVariant)
                }

                FlowRow(
                    horizontalArrangement = Arrangement.spacedBy(8.dp),
                    verticalArrangement = Arrangement.spacedBy(6.dp)
                ) {
                    Button(onClick = { onSubmitApproval("accept") }) {
                        Text("允許這次")
                    }
                    if (request.method != "item/permissions/requestApproval") FilledTonalButton(onClick = { onSubmitApproval("acceptForSession") }) {
                        Text("本次對話允許")
                    }
                    OutlinedButton(onClick = { onSubmitApproval("decline") }) {
                        Text("拒絕")
                    }
                    TextButton(onClick = { onSubmitApproval("cancel") }) {
                        Text("取消回合")
                    }
                }
            }
        }
    }
}

fun copyTextToClipboard(context: Context, label: String, text: String) {
    val cm = context.getSystemService(Context.CLIPBOARD_SERVICE) as ClipboardManager
    cm.setPrimaryClip(ClipData.newPlainText(label, text))
}
