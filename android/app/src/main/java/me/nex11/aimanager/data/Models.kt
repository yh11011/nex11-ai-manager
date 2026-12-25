package me.nex11.aimanager.data

import org.json.JSONArray
import org.json.JSONObject

data class TaskItem(
    val id: String,
    val title: String,
    val displayTitle: String,
    val prompt: String,
    val status: String,
    val phase: String,
    val machine: String,
    val provider: String,
    val cwd: String,
    val codexMode: String,
    val codexModel: String?,
    val codexEffort: String?,
    val agyModel: String?,
    val agyEffort: String?,
    val interactive: Boolean,
    val planOnly: Boolean,
    val discussion: Boolean,
    val review: Boolean,
    val backup: Boolean,
    val humanApproved: Boolean,
    val approvedAt: Long?,
    val pendingInput: Boolean,
    val pendingRequestCount: Int,
    val uncertainRequestCount: Int,
    val output: String?,
    val error: String?,
    val githubUrl: String?,
    val attachCommand: String?,
    val tmuxSession: String?,
    val projectId: String?,
    val version: Int,
    val createdAt: Long,
    val updatedAt: Long,
    val finishedAt: Long?,
    val workbenchRequests: List<ConversationRequestItem> = emptyList()
) {
    val effectiveTitle: String
        get() = displayTitle.ifBlank { title.ifBlank { id } }

    val needsAttention: Boolean
        get() = pendingRequestCount > 0 || uncertainRequestCount > 0 ||
            (status in setOf("waiting_review", "delivered", "waiting_input") && !humanApproved) ||
            status == "failed"

    companion object {
        fun fromJson(obj: JSONObject): TaskItem {
            val title = obj.optString("title", "")
            val display = obj.optString("display_title", "").ifBlank { title }
            return TaskItem(
                id = obj.optString("id", ""),
                title = title,
                displayTitle = display,
                prompt = obj.optString("prompt", ""),
                status = obj.optString("status", "queued"),
                phase = obj.optString("phase", ""),
                machine = obj.optString("machine", "vps"),
                provider = obj.optString("provider", "codex"),
                cwd = obj.optString("cwd", ""),
                codexMode = obj.optString("codex_mode", "direct").ifBlank { "direct" },
                codexModel = obj.optStringOrNull("codex_model"),
                codexEffort = obj.optStringOrNull("codex_effort"),
                agyModel = obj.optStringOrNull("agy_model"),
                agyEffort = obj.optStringOrNull("agy_effort"),
                interactive = obj.optInt("interactive", 0) != 0 || obj.optBoolean("interactive", false),
                planOnly = obj.optInt("plan_only", 0) != 0 || obj.optBoolean("plan_only", false),
                discussion = obj.optInt("discussion", 0) != 0 || obj.optBoolean("discussion", false),
                review = obj.optInt("review", 0) != 0 || obj.optBoolean("review", false),
                backup = obj.optInt("backup", 1) != 0 || obj.optBoolean("backup", true),
                humanApproved = obj.optInt("human_approved", 0) != 0 || obj.optBoolean("human_approved", false),
                approvedAt = obj.optLongOrNull("approved_at"),
                pendingInput = obj.optBoolean("pending_input", false),
                pendingRequestCount = obj.optInt("pending_request_count", 0),
                uncertainRequestCount = obj.optInt("uncertain_request_count", 0),
                output = obj.optStringOrNull("output"),
                error = obj.optStringOrNull("error"),
                githubUrl = obj.optStringOrNull("github_url"),
                attachCommand = obj.optStringOrNull("attach_command"),
                tmuxSession = obj.optStringOrNull("tmux_session"),
                projectId = obj.optStringOrNull("project_id"),
                version = obj.optInt("version", 1),
                createdAt = obj.optLong("created_at", 0L),
                updatedAt = obj.optLong("updated_at", 0L),
                finishedAt = obj.optLongOrNull("finished_at"),
                workbenchRequests = obj.optJSONObject("workbench")?.optJSONArray("requests").toList(ConversationRequestItem::fromJson)
            )
        }
    }
}

data class TaskEvent(
    val id: Long,
    val kind: String,
    val message: String,
    val createdAt: Long
) {
    companion object {
        fun fromJson(obj: JSONObject) = TaskEvent(
            id = obj.optLong("id", 0L),
            kind = obj.optString("kind", "info"),
            message = obj.optString("message", ""),
            createdAt = obj.optLong("created_at", 0L)
        )
    }
}

data class ConversationSettingsState(
    val mode: String = "direct",
    val model: String? = null,
    val effort: String? = null,
    val applyWhen: String? = null
) {
    companion object {
        fun fromJson(obj: JSONObject?): ConversationSettingsState? {
            if (obj == null) return null
            return ConversationSettingsState(
                mode = obj.optString("mode", "direct").ifBlank { "direct" },
                model = obj.optStringOrNull("model"),
                effort = obj.optStringOrNull("effort"),
                applyWhen = obj.optStringOrNull("apply_when")
            )
        }
    }
}

data class SkillEvidenceItem(
    val name: String,
    val path: String,
    val turnId: String?,
    val createdAt: Long
) {
    companion object {
        fun fromJson(obj: JSONObject) = SkillEvidenceItem(
            name = obj.optString("name", ""),
            path = obj.optString("path", ""),
            turnId = obj.optStringOrNull("turn_id"),
            createdAt = obj.optLong("created_at", 0L)
        )
    }
}

data class ConversationEntryItem(
    val id: Long,
    val itemId: String,
    val turnId: String?,
    val kind: String,
    val status: String,
    val payload: JSONObject,
    val createdAt: Long,
    val updatedAt: Long
) {
    val type: String
        get() = payload.optString("type", kind)

    val text: String
        get() = payload.optString("text", "")

    val command: String
        get() = payload.optString("command", "")

    val aggregatedOutput: String
        get() = payload.optString("aggregatedOutput", "")

    val exitCode: Int?
        get() = if (payload.has("exitCode") && !payload.isNull("exitCode")) payload.optInt("exitCode") else null

    companion object {
        fun fromJson(obj: JSONObject): ConversationEntryItem {
            val itemObj = obj.optJSONObject("item") ?: JSONObject()
            return ConversationEntryItem(
                id = obj.optLong("id", 0L),
                itemId = obj.optString("item_id", itemObj.optString("id", "")),
                turnId = obj.optStringOrNull("turn_id"),
                kind = obj.optString("kind", itemObj.optString("type", "")),
                status = obj.optString("status", itemObj.optString("status", "completed")),
                payload = itemObj,
                createdAt = obj.optLong("created_at", 0L),
                updatedAt = obj.optLong("updated_at", 0L)
            )
        }
    }
}

data class ConversationUserMessage(
    val id: Long,
    val clientId: String,
    val text: String,
    val state: String,
    val delivery: String?,
    val command: String?,
    val error: String?,
    val createdAt: Long,
    val sentAt: Long?
) {
    val deliveryBadgeText: String
        get() = when (state) {
            "queued" -> "Manager 已收到 · 等待送入 Codex"
            "sending" -> "正在送交 Codex…"
            "sent" -> when (delivery) {
                "steered" -> "Codex 已接受 · 已加入當前回合"
                "started_turn" -> "Codex 已接受 · 已啟動新回合"
                else -> "Codex 已接受"
            }
            "uncertain" -> "送達結果待確認（請檢查再重送）"
            "failed" -> "傳送失敗${if (!error.isNullOrBlank()) "：$error" else ""}"
            "canceled" -> "已取消傳送"
            else -> state
        }

    companion object {
        fun fromJson(obj: JSONObject) = ConversationUserMessage(
            id = obj.optLong("id", 0L),
            clientId = obj.optString("client_id", ""),
            text = obj.optString("text", ""),
            state = obj.optString("state", "queued"),
            delivery = obj.optStringOrNull("delivery"),
            command = obj.optStringOrNull("command"),
            error = obj.optStringOrNull("error"),
            createdAt = obj.optLong("created_at", 0L),
            sentAt = obj.optLongOrNull("sent_at")
        )
    }
}

data class QuestionOption(
    val label: String,
    val description: String
)

data class PromptQuestion(
    val id: String,
    val header: String,
    val question: String,
    val isSecret: Boolean,
    val isOther: Boolean,
    val options: List<QuestionOption>
)

data class ConversationRequestItem(
    val id: String,
    val turnId: String?,
    val itemId: String?,
    val method: String,
    val state: String,
    val params: JSONObject,
    val error: String?,
    val createdAt: Long,
    val answeredAt: Long?,
    val version: String? = null
) {
    val isPending: Boolean
        get() = state in setOf("pending", "answering", "uncertain")

    val questions: List<PromptQuestion>
        get() {
            val arr = params.optJSONArray("questions") ?: return emptyList()
            val list = mutableListOf<PromptQuestion>()
            for (i in 0 until arr.length()) {
                val q = arr.optJSONObject(i) ?: continue
                val optsArr = q.optJSONArray("options")
                val opts = mutableListOf<QuestionOption>()
                if (optsArr != null) {
                    for (j in 0 until optsArr.length()) {
                        val o = optsArr.optJSONObject(j) ?: continue
                        opts.add(
                            QuestionOption(
                                label = o.optString("label", ""),
                                description = o.optString("description", "")
                            )
                        )
                    }
                }
                list.add(
                    PromptQuestion(
                        id = q.optString("id", "q_$i"),
                        header = q.optString("header", ""),
                        question = q.optString("question", ""),
                        isSecret = q.optBoolean("isSecret", false),
                        isOther = q.optBoolean("isOther", false),
                        options = opts
                    )
                )
            }
            return list
        }

    companion object {
        fun fromJson(obj: JSONObject) = ConversationRequestItem(
            id = obj.optString("id", ""),
            turnId = obj.optStringOrNull("turn_id"),
            itemId = obj.optStringOrNull("item_id"),
            method = obj.optString("method", ""),
            state = obj.optString("state", "pending"),
            params = obj.optJSONObject("params") ?: JSONObject(),
            error = obj.optStringOrNull("error"),
            createdAt = obj.optLong("created_at", 0L),
            answeredAt = obj.optLongOrNull("answered_at"),
            version = obj.optStringOrNull("version")
        )
    }
}

data class ConversationSnapshot(
    val taskId: String,
    val state: String,
    val threadId: String?,
    val activeTurnId: String?,
    val mode: String,
    val model: String?,
    val effort: String?,
    val pendingSettings: ConversationSettingsState?,
    val appliedSettings: ConversationSettingsState?,
    val modelSwitchDefault: String,
    val statusNote: String?,
    val lastError: String?,
    val attachCommand: String?,
    val terminalAlive: Boolean,
    val stateVersion: Long,
    val cursor: Long,
    val items: List<ConversationEntryItem>,
    val messages: List<ConversationUserMessage>,
    val requests: List<ConversationRequestItem>,
    val skills: List<SkillEvidenceItem>
) {
    companion object {
        fun fromJson(taskId: String, obj: JSONObject): ConversationSnapshot {
            return ConversationSnapshot(
                taskId = obj.optString("task_id", taskId).ifBlank { taskId },
                state = obj.optString("state", "starting"),
                threadId = obj.optStringOrNull("thread_id"),
                activeTurnId = obj.optStringOrNull("active_turn_id"),
                mode = obj.optString("mode", "direct").ifBlank { "direct" },
                model = obj.optStringOrNull("model"),
                effort = obj.optStringOrNull("effort"),
                pendingSettings = ConversationSettingsState.fromJson(obj.optJSONObject("pending_settings")),
                appliedSettings = ConversationSettingsState.fromJson(obj.optJSONObject("applied_settings")),
                modelSwitchDefault = obj.optString("model_switch_default", "next_turn").ifBlank { "next_turn" },
                statusNote = obj.optStringOrNull("status_note"),
                lastError = obj.optStringOrNull("last_error"),
                attachCommand = obj.optStringOrNull("attach_command"),
                terminalAlive = obj.optBoolean("terminal_alive", false),
                stateVersion = obj.optLong("state_version", 0L),
                cursor = obj.optLong("cursor", 0L),
                items = obj.optJSONArray("items").toList(ConversationEntryItem::fromJson),
                messages = obj.optJSONArray("messages").toList(ConversationUserMessage::fromJson),
                requests = obj.optJSONArray("requests").toList(ConversationRequestItem::fromJson),
                skills = obj.optJSONArray("skills").toList(SkillEvidenceItem::fromJson)
            )
        }
    }
}

data class DesktopArtifactItem(
    val id: String,
    val jobId: String,
    val filename: String,
    val size: Long,
    val sha256: String,
    val createdAt: Long
) {
    companion object {
        fun fromJson(obj: JSONObject) = DesktopArtifactItem(
            id = obj.optString("id", ""),
            jobId = obj.optString("job_id", ""),
            filename = obj.optString("filename", ""),
            size = obj.optLong("size", 0L),
            sha256 = obj.optString("sha256", ""),
            createdAt = obj.optLong("created_at", 0L)
        )
    }
}

data class DesktopJobItem(
    val id: String,
    val taskId: String,
    val machine: String,
    val status: String,
    val reason: String,
    val instruction: String,
    val commitSha: String,
    val resultCommit: String?,
    val waitingReason: String,
    val output: String?,
    val error: String?,
    val artifacts: List<DesktopArtifactItem>,
    val updatedAt: Long
) {
    companion object {
        fun fromJson(obj: JSONObject) = DesktopJobItem(
            id = obj.optString("id", ""),
            taskId = obj.optString("task_id", ""),
            machine = obj.optString("machine", ""),
            status = obj.optString("status", "queued"),
            reason = obj.optString("reason", ""),
            instruction = obj.optString("instruction", ""),
            commitSha = obj.optString("commit_sha", ""),
            resultCommit = obj.optStringOrNull("result_commit"),
            waitingReason = obj.optString("waiting_reason", ""),
            output = obj.optStringOrNull("output"),
            error = obj.optStringOrNull("error"),
            artifacts = obj.optJSONArray("artifacts").toList(DesktopArtifactItem::fromJson),
            updatedAt = obj.optLong("updated_at", 0L)
        )
    }
}

data class WorkspaceOption(
    val name: String,
    val cwd: String
) {
    companion object {
        fun fromJson(obj: JSONObject) = WorkspaceOption(
            name = obj.optString("name", ""),
            cwd = obj.optString("cwd", "")
        )
    }
}

data class AiPresetItem(
    val id: String,
    val name: String,
    val provider: String,
    val machine: String,
    val codexModel: String?,
    val codexEffort: String?,
    val agyModel: String?,
    val agyEffort: String?,
    val review: Boolean,
    val backup: Boolean,
    val isDefault: Boolean
) {
    companion object {
        fun fromJson(obj: JSONObject) = AiPresetItem(
            id = obj.optString("id", ""),
            name = obj.optString("name", ""),
            provider = obj.optString("provider", "codex"),
            machine = obj.optString("machine", "vps"),
            codexModel = obj.optStringOrNull("codex_model"),
            codexEffort = obj.optStringOrNull("codex_effort"),
            agyModel = obj.optStringOrNull("agy_model"),
            agyEffort = obj.optStringOrNull("agy_effort"),
            review = obj.optInt("review", 0) != 0 || obj.optBoolean("review", false),
            backup = obj.optInt("backup", 1) != 0 || obj.optBoolean("backup", true),
            isDefault = obj.optInt("is_default", 0) != 0 || obj.optBoolean("is_default", false)
        )
    }
}

data class CodexModelOption(
    val id: String,
    val name: String,
    val efforts: List<String>,
    val defaultEffort: String?
) {
    companion object {
        fun fromJson(obj: JSONObject): CodexModelOption {
            val arr = obj.optJSONArray("efforts")
            val list = mutableListOf<String>()
            if (arr != null) {
                for (i in 0 until arr.length()) {
                    list.add(arr.optString(i))
                }
            }
            return CodexModelOption(
                id = obj.optString("id", ""),
                name = obj.optString("name", obj.optString("id", "")),
                efforts = list.ifEmpty { listOf("low", "medium", "high", "xhigh") },
                defaultEffort = obj.optStringOrNull("default_effort")
            )
        }
    }
}

data class SlashCommandOption(
    val command: String,
    val title: String,
    val description: String,
    val argumentHint: String?
) {
    companion object {
        fun fromJson(obj: JSONObject) = SlashCommandOption(
            command = obj.optString("command", ""),
            title = obj.optString("title", ""),
            description = obj.optString("description", ""),
            argumentHint = obj.optStringOrNull("argument_hint")
        )
    }
}

data class ProjectItem(
    val id: String,
    val title: String,
    val idea: String,
    val status: String,
    val phase: String,
    val machine: String?,
    val cwd: String?,
    val planText: String?,
    val summary: String?,
    val error: String?,
    val updatedAt: Long
) {
    companion object {
        fun fromJson(obj: JSONObject) = ProjectItem(
            id = obj.optString("id", ""),
            title = obj.optString("title", ""),
            idea = obj.optString("idea", ""),
            status = obj.optString("status", "draft"),
            phase = obj.optString("phase", ""),
            machine = obj.optStringOrNull("machine"),
            cwd = obj.optStringOrNull("cwd"),
            planText = obj.optStringOrNull("plan_text"),
            summary = obj.optStringOrNull("summary"),
            error = obj.optStringOrNull("error"),
            updatedAt = obj.optLong("updated_at", 0L)
        )
    }
}

data class ScheduleItem(
    val id: String,
    val title: String,
    val prompt: String,
    val cron: String,
    val timezone: String,
    val presetId: String,
    val cwd: String,
    val nextRunAt: Long,
    val lastRunAt: Long?,
    val enabled: Boolean
) {
    companion object {
        fun fromJson(obj: JSONObject) = ScheduleItem(
            id = obj.optString("id", ""),
            title = obj.optString("title", ""),
            prompt = obj.optString("prompt", ""),
            cron = obj.optString("cron", ""),
            timezone = obj.optString("timezone", "Asia/Taipei"),
            presetId = obj.optString("preset_id", ""),
            cwd = obj.optString("cwd", ""),
            nextRunAt = obj.optLong("next_run_at", 0L),
            lastRunAt = obj.optLongOrNull("last_run_at"),
            enabled = obj.optInt("enabled", 1) != 0 || obj.optBoolean("enabled", true)
        )
    }
}

data class ScheduleRunItem(
    val dueAt: Long,
    val taskId: String,
    val title: String,
    val status: String,
    val output: String?,
    val error: String?
) {
    companion object {
        fun fromJson(obj: JSONObject) = ScheduleRunItem(
            dueAt = obj.optLong("due_at", 0L),
            taskId = obj.optString("id", ""),
            title = obj.optString("title", ""),
            status = obj.optString("status", ""),
            output = obj.optStringOrNull("output"),
            error = obj.optStringOrNull("error")
        )
    }
}

data class ExternalRecordItem(
    val id: String,
    val title: String,
    val cwd: String,
    val state: String,
    val session: String,
    val window: String,
    val pane: String,
    val launchCommand: String,
    val entryCount: Int,
    val lastPreview: String?,
    val updatedAt: Long
) {
    val attachCommand: String
        get() = "tmux attach -t $session \\; select-window -t $window \\; select-pane -t $pane"

    companion object {
        fun fromJson(obj: JSONObject) = ExternalRecordItem(
            id = obj.optString("id", ""),
            title = obj.optString("title", ""),
            cwd = obj.optString("cwd", ""),
            state = obj.optString("state", "unknown"),
            session = obj.optString("session", ""),
            window = obj.optString("window", "0"),
            pane = obj.optString("pane", "%0"),
            launchCommand = obj.optString("launch_command", ""),
            entryCount = obj.optInt("entry_count", 0),
            lastPreview = obj.optStringOrNull("last_preview"),
            updatedAt = obj.optLong("updated_at", 0L)
        )
    }
}

data class ExternalEntryItem(
    val seq: Int,
    val messageId: String,
    val kind: String,
    val part: Int,
    val final: Boolean,
    val text: String,
    val at: String,
    val state: String?
) {
    companion object {
        fun fromJson(obj: JSONObject) = ExternalEntryItem(
            seq = obj.optInt("seq", 0),
            messageId = obj.optString("message_id", ""),
            kind = obj.optString("kind", "event"),
            part = obj.optInt("part", 0),
            final = obj.optInt("final", 1) != 0 || obj.optBoolean("final", true),
            text = obj.optString("text", ""),
            at = obj.optString("at", ""),
            state = obj.optStringOrNull("state")
        )
    }
}

data class MachineStatusItem(
    val name: String,
    val label: String?,
    val kind: String?,
    val lastSeen: Long?,
    val disabled: Boolean
) {
    val isOnline: Boolean
        get() = name == "vps" || (!disabled && lastSeen != null && (System.currentTimeMillis() / 1000 - lastSeen) < 90)

    companion object {
        fun fromJson(obj: JSONObject) = MachineStatusItem(
            name = obj.optString("name", ""),
            label = obj.optStringOrNull("label"),
            kind = obj.optStringOrNull("kind"),
            lastSeen = obj.optLongOrNull("last_seen"),
            disabled = obj.optInt("disabled", 0) != 0 || obj.optBoolean("disabled", false)
        )
    }
}

data class QuotaWindowItem(
    val name: String,
    val usedPercent: Int,
    val remainingPercent: Int,
    val resetsAt: Long?
)

data class QuotaSummary(
    val checkedAt: Long,
    val planType: String?,
    val summary: String,
    val windows: List<QuotaWindowItem>
) {
    companion object {
        fun fromJson(obj: JSONObject): QuotaSummary {
            val winArr = obj.optJSONArray("windows")
            val wins = mutableListOf<QuotaWindowItem>()
            if (winArr != null) {
                for (i in 0 until winArr.length()) {
                    val w = winArr.optJSONObject(i) ?: continue
                    wins.add(
                        QuotaWindowItem(
                            name = w.optString("label", w.optString("name", "")),
                            usedPercent = w.optInt("used_percent", 0),
                            remainingPercent = w.optInt("remaining_percent", 100 - w.optInt("used_percent", 0)),
                            resetsAt = w.optLongOrNull("resets_at")
                        )
                    )
                }
            }
            return QuotaSummary(
                checkedAt = obj.optLong("checked_at", 0L),
                planType = obj.optStringOrNull("plan_type"),
                summary = obj.optString("summary", ""),
                windows = wins
            )
        }
    }
}

data class MobileReleaseInfo(
    val available: Boolean,
    val commit: String?,
    val sha256: String?,
    val size: Long,
    val versionName: String?,
    val updatedAt: Long?
) {
    companion object {
        fun fromJson(obj: JSONObject) = MobileReleaseInfo(
            available = obj.optBoolean("available", false),
            commit = obj.optStringOrNull("commit"),
            sha256 = obj.optStringOrNull("sha256"),
            size = obj.optLong("size", 0L),
            versionName = obj.optStringOrNull("version_name"),
            updatedAt = obj.optLongOrNull("updated_at")
        )
    }
}

fun JSONObject.optStringOrNull(key: String): String? {
    if (!has(key) || isNull(key)) return null
    val v = optString(key, "")
    return v.ifBlank { null }
}

fun JSONObject.optLongOrNull(key: String): Long? {
    if (!has(key) || isNull(key)) return null
    val v = optLong(key, -1L)
    return if (v <= 0L) null else v
}

fun <T> JSONArray?.toList(mapper: (JSONObject) -> T): List<T> {
    if (this == null) return emptyList()
    val result = ArrayList<T>(length())
    for (i in 0 until length()) {
        val obj = optJSONObject(i) ?: continue
        result.add(mapper(obj))
    }
    return result
}
