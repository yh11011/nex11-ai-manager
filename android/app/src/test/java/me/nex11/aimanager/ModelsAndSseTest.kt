package me.nex11.aimanager

import me.nex11.aimanager.data.AuthSessionStore
import me.nex11.aimanager.data.ConversationSnapshot
import me.nex11.aimanager.data.SseConversationClient
import me.nex11.aimanager.data.TaskItem
import me.nex11.aimanager.notifications.NotificationHelper
import org.json.JSONArray
import org.json.JSONObject
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNotNull
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test

class ModelsAndSseTest {

    @Test
    fun offlineAnswersNeverReplayPermissionsSecretsOrChangedRequests() {
        val params = JSONObject().put("questions", JSONArray().put(JSONObject().put("id", "q").put("question", "Choose")))
        val request = me.nex11.aimanager.data.ConversationRequestItem("r", "turn", null,
            "item/tool/requestUserInput", "pending", params, null, 1L, null, "version-1")
        val policy = me.nex11.aimanager.data.AnswerDeliveryPolicy
        assertTrue(policy.canReplay(request, "version-1", params.toString()))
        assertTrue(policy.canReplay(request.copy(state = "resolved"), "version-1", params.toString()))
        assertFalse(policy.canReplay(request.copy(state = "expired"), "version-1", params.toString()))
        assertFalse(policy.canReplay(request.copy(state = "uncertain"), "version-1", params.toString()))
        assertFalse(policy.canReplay(request, "version-2", params.toString()))
        assertFalse(policy.canReplay(request.copy(method = "item/permissions/requestApproval"), "version-1", params.toString()))
        params.getJSONArray("questions").getJSONObject(0).put("isSecret", true)
        assertFalse(policy.canReplay(request, "version-1", params.toString()))
    }

    @Test
    fun normalizeServerUrlAndOrigin() {
        assertEquals("https://nex11.me", AuthSessionStore.normalizeServerUrl("https://nex11.me/ai/"))
        assertEquals("https://nex11.me", AuthSessionStore.normalizeServerUrl("nex11.me"))
        assertEquals("https://nex11.me", AuthSessionStore.extractOrigin("https://nex11.me/ai/api/tasks"))
    }

    @Test
    fun taskParsingAndNotificationClassification() {
        val json = JSONObject()
            .put("id", "t1")
            .put("title", "完整長標題：實作 Android 手機版")
            .put("display_title", "Android 手機版")
            .put("prompt", "請建立原生 Android App")
            .put("status", "waiting_input")
            .put("pending_request_count", 2)
            .put("human_approved", 0)

        val task = TaskItem.fromJson(json)
        assertEquals("Android 手機版", task.effectiveTitle)
        assertTrue(task.needsAttention)

        val spec = NotificationHelper.classifyTaskNotification(task)
        assertNotNull(spec)
        assertEquals(NotificationHelper.CHANNEL_QUESTIONS, spec!!.channelId)

        val delivered = task.copy(status = "delivered", pendingRequestCount = 0, humanApproved = false)
        val reviewSpec = NotificationHelper.classifyTaskNotification(delivered)
        assertNotNull(reviewSpec)
        assertEquals(NotificationHelper.CHANNEL_REVIEWS, reviewSpec!!.channelId)

        val idle = delivered.copy(status = "waiting_input")
        assertEquals(NotificationHelper.CHANNEL_REVIEWS, NotificationHelper.classifyTaskNotification(idle)!!.channelId)
        assertNull(NotificationHelper.classifyTaskNotification(idle.copy(humanApproved = true)))
        val approved = delivered.copy(humanApproved = true)
        assertFalse(approved.needsAttention)
        assertNull(NotificationHelper.classifyTaskNotification(approved))
    }

    @Test
    fun sseDeltaAndStateVersionGuard() {
        val baseJson = JSONObject()
            .put("task_id", "task-1")
            .put("state", "running")
            .put("mode", "plan")
            .put("state_version", 5L)
            .put("cursor", 10L)
            .put("items", JSONArray())
            .put("messages", JSONArray())
            .put("requests", JSONArray())

        val initial = ConversationSnapshot.fromJson("task-1", baseJson)
        assertEquals("plan", initial.mode)
        assertEquals(10L, initial.cursor)

        val delta1 = JSONObject()
            .put("type", "delta")
            .put("item_id", "msg-1")
            .put("kind", "agentMessage")
            .put("delta", "Hello ")
        val after1 = SseConversationClient.applyUpdateEvent(initial, 11L, delta1)
        assertEquals(1, after1.items.size)
        assertEquals("Hello ", after1.items[0].text)

        val delta2 = JSONObject()
            .put("type", "delta")
            .put("item_id", "msg-1")
            .put("kind", "agentMessage")
            .put("delta", "World")
        val after2 = SseConversationClient.applyUpdateEvent(after1, 12L, delta2)
        assertEquals("Hello World", after2.items[0].text)
        assertEquals(12L, after2.cursor)

        // Older state_version should not overwrite mode/state
        val staleState = JSONObject()
            .put("type", "state")
            .put("state_version", 3L)
            .put("state", "starting")
            .put("mode", "direct")
        val afterStale = SseConversationClient.applyUpdateEvent(after2, 13L, staleState)
        assertEquals("running", afterStale.state)
        assertEquals("plan", afterStale.mode)
        assertEquals(5L, afterStale.stateVersion)
    }
}
