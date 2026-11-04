package me.nex11.aimanager.data

import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.Job
import kotlinx.coroutines.delay
import kotlinx.coroutines.isActive
import kotlinx.coroutines.launch
import okhttp3.Request
import org.json.JSONObject

class SseConversationClient(
    private val api: AiManagerApi,
    private val scope: CoroutineScope,
    private val onSnapshotUpdated: (ConversationSnapshot) -> Unit,
    private val onConnectionStateChanged: (Boolean) -> Unit
) {
    private var streamJob: Job? = null
    private var currentTaskId: String? = null
    private var latestSnapshot: ConversationSnapshot? = null

    fun setSnapshot(snapshot: ConversationSnapshot) {
        val existing = latestSnapshot
        if (existing == null ||
            existing.taskId != snapshot.taskId ||
            snapshot.cursor >= existing.cursor ||
            snapshot.stateVersion >= existing.stateVersion
        ) {
            latestSnapshot = snapshot
            onSnapshotUpdated(snapshot)
        }
    }

    fun start(taskId: String, initialSnapshot: ConversationSnapshot? = null) {
        if (currentTaskId == taskId && streamJob?.isActive == true) return
        stop()
        currentTaskId = taskId
        if (initialSnapshot != null) {
            latestSnapshot = initialSnapshot
        }

        streamJob = scope.launch(Dispatchers.IO) {
            while (isActive && currentTaskId == taskId) {
                val afterCursor = latestSnapshot?.takeIf { it.taskId == taskId }?.cursor ?: 0L
                val url = "${api.sessionStore.getServerUrl().trimEnd('/')}/ai/api/tasks/$taskId/conversation/stream?after=$afterCursor"
                val request = Request.Builder()
                    .url(url)
                    .header("Accept", "text/event-stream")
                    .header("Cache-Control", "no-cache")
                    .build()

                try {
                    api.streamClient.newCall(request).execute().use { response ->
                        if (response.code == 401) {
                            api.sessionStore.clearSession()
                            onConnectionStateChanged(false)
                            return@launch
                        }
                        if (!response.isSuccessful) {
                            onConnectionStateChanged(false)
                            delay(2500)
                            return@use
                        }
                        onConnectionStateChanged(true)
                        val source = response.body?.source() ?: return@use
                        var eventType = "message"
                        var eventId: Long? = null
                        val dataBuilder = StringBuilder()

                        while (isActive && !source.exhausted()) {
                            val line = source.readUtf8Line() ?: break
                            if (line.isEmpty()) {
                                if (dataBuilder.isNotEmpty()) {
                                    val rawData = dataBuilder.toString().trimEnd('\n')
                                    handleSseEvent(taskId, eventType, eventId, rawData)
                                }
                                eventType = "message"
                                eventId = null
                                dataBuilder.clear()
                                continue
                            }
                            when {
                                line.startsWith("id:") -> {
                                    eventId = line.substring(3).trim().toLongOrNull()
                                }
                                line.startsWith("event:") -> {
                                    eventType = line.substring(6).trim()
                                }
                                line.startsWith("data:") -> {
                                    if (dataBuilder.isNotEmpty()) dataBuilder.append('\n')
                                    dataBuilder.append(line.substring(5).trimStart())
                                }
                            }
                        }
                    }
                } catch (_: Exception) {
                    onConnectionStateChanged(false)
                }
                if (isActive && currentTaskId == taskId) {
                    delay(2000)
                }
            }
        }
    }

    fun stop() {
        streamJob?.cancel()
        streamJob = null
        currentTaskId = null
        onConnectionStateChanged(false)
    }

    internal fun handleSseEvent(taskId: String, eventType: String, eventId: Long?, rawData: String) {
        when (eventType) {
            "auth-expired" -> {
                api.sessionStore.clearSession()
                onConnectionStateChanged(false)
            }
            "snapshot" -> {
                val obj = JSONObject(rawData)
                val snap = ConversationSnapshot.fromJson(taskId, obj)
                latestSnapshot = snap
                onSnapshotUpdated(snap)
            }
            "update" -> {
                val current = latestSnapshot ?: return
                val updated = applyUpdateEvent(current, eventId, JSONObject(rawData))
                latestSnapshot = updated
                onSnapshotUpdated(updated)
            }
        }
    }

    companion object {
        fun applyUpdateEvent(
            snapshot: ConversationSnapshot,
            eventId: Long?,
            payload: JSONObject
        ): ConversationSnapshot {
            val nextCursor = maxOf(snapshot.cursor, eventId ?: 0L, payload.optLong("cursor", 0L))
            val type = payload.optString("type", "")

            return when (type) {
                "item" -> {
                    val itemObj = payload.optJSONObject("item") ?: return snapshot.copy(cursor = nextCursor)
                    val itemId = itemObj.optString("id", payload.optString("item_id", ""))
                    if (itemId.isBlank()) return snapshot.copy(cursor = nextCursor)
                    val newEntry = ConversationEntryItem(
                        id = eventId ?: (snapshot.items.size + 1L),
                        itemId = itemId,
                        turnId = payload.optStringOrNull("turn_id"),
                        kind = itemObj.optString("type", ""),
                        status = itemObj.optString("status", "inProgress"),
                        payload = itemObj,
                        createdAt = payload.optLong("created_at", System.currentTimeMillis() / 1000),
                        updatedAt = System.currentTimeMillis() / 1000
                    )
                    val items = snapshot.items.toMutableList()
                    val idx = items.indexOfFirst { it.itemId == itemId }
                    if (idx >= 0) {
                        items[idx] = newEntry.copy(id = items[idx].id, createdAt = items[idx].createdAt)
                    } else {
                        items.add(newEntry)
                    }
                    snapshot.copy(cursor = nextCursor, items = items)
                }

                "delta" -> {
                    val itemId = payload.optString("item_id", "")
                    val delta = payload.optString("delta", "")
                    val kind = payload.optString("kind", "agentMessage")
                    if (itemId.isBlank() || delta.isEmpty()) return snapshot.copy(cursor = nextCursor)

                    val items = snapshot.items.toMutableList()
                    val idx = items.indexOfFirst { it.itemId == itemId }
                    if (idx >= 0) {
                        val existing = items[idx]
                        val copyJson = JSONObject(existing.payload.toString())
                        if (kind == "commandExecution") {
                            copyJson.put("aggregatedOutput", copyJson.optString("aggregatedOutput", "") + delta)
                        } else {
                            copyJson.put("text", copyJson.optString("text", "") + delta)
                        }
                        items[idx] = existing.copy(payload = copyJson)
                    } else {
                        val newJson = JSONObject()
                            .put("id", itemId)
                            .put("type", kind)
                            .put("status", "inProgress")
                        if (kind == "commandExecution") {
                            newJson.put("aggregatedOutput", delta)
                        } else {
                            newJson.put("text", delta)
                        }
                        items.add(
                            ConversationEntryItem(
                                id = eventId ?: (items.size + 1L),
                                itemId = itemId,
                                turnId = payload.optStringOrNull("turn_id"),
                                kind = kind,
                                status = "inProgress",
                                payload = newJson,
                                createdAt = System.currentTimeMillis() / 1000,
                                updatedAt = System.currentTimeMillis() / 1000
                            )
                        )
                    }
                    snapshot.copy(cursor = nextCursor, items = items)
                }

                "message" -> {
                    val msgObj = payload.optJSONObject("message") ?: return snapshot.copy(cursor = nextCursor)
                    val msg = ConversationUserMessage.fromJson(msgObj)
                    val msgs = snapshot.messages.toMutableList()
                    val idx = msgs.indexOfFirst { it.id == msg.id || (it.clientId.isNotBlank() && it.clientId == msg.clientId) }
                    if (idx >= 0) msgs[idx] = msg else msgs.add(msg)
                    snapshot.copy(cursor = nextCursor, messages = msgs)
                }

                "request" -> {
                    val reqObj = payload.optJSONObject("request") ?: return snapshot.copy(cursor = nextCursor)
                    val req = ConversationRequestItem.fromJson(reqObj)
                    val reqs = snapshot.requests.toMutableList()
                    val idx = reqs.indexOfFirst { it.id == req.id }
                    if (idx >= 0) reqs[idx] = req else reqs.add(req)
                    snapshot.copy(cursor = nextCursor, requests = reqs)
                }

                "skill_usage" -> {
                    val skillObj = payload.optJSONObject("skill") ?: return snapshot.copy(cursor = nextCursor)
                    val skill = SkillEvidenceItem.fromJson(skillObj)
                    val skills = snapshot.skills.toMutableList()
                    if (skills.none { it.path == skill.path && it.turnId == skill.turnId }) {
                        skills.add(skill)
                    }
                    snapshot.copy(cursor = nextCursor, skills = skills)
                }

                "settings", "state" -> {
                    val incomingVer = payload.optLong("state_version", snapshot.stateVersion)
                    if (incomingVer < snapshot.stateVersion) {
                        return snapshot.copy(cursor = nextCursor)
                    }
                    val messages = payload.optJSONArray("messages")?.toList(ConversationUserMessage::fromJson)
                        ?: snapshot.messages
                    snapshot.copy(
                        cursor = nextCursor,
                        stateVersion = incomingVer,
                        state = payload.optString("state", snapshot.state),
                        mode = payload.optString("mode", snapshot.mode).ifBlank { snapshot.mode },
                        model = payload.optStringOrNull("model") ?: snapshot.model,
                        effort = payload.optStringOrNull("effort") ?: snapshot.effort,
                        pendingSettings = if (payload.has("pending_settings")) {
                            ConversationSettingsState.fromJson(payload.optJSONObject("pending_settings"))
                        } else snapshot.pendingSettings,
                        appliedSettings = if (payload.has("applied_settings")) {
                            ConversationSettingsState.fromJson(payload.optJSONObject("applied_settings"))
                        } else snapshot.appliedSettings,
                        statusNote = if (payload.has("status_note")) payload.optStringOrNull("status_note") else snapshot.statusNote,
                        lastError = if (payload.has("last_error")) payload.optStringOrNull("last_error") else snapshot.lastError,
                        messages = messages
                    )
                }

                else -> snapshot.copy(cursor = nextCursor)
            }
        }
    }
}
