package me.nex11.aimanager

import androidx.compose.material3.MaterialTheme
import androidx.compose.ui.test.*
import androidx.compose.ui.test.junit4.createComposeRule
import me.nex11.aimanager.data.ConversationRequestItem
import me.nex11.aimanager.ui.screens.RequestInteractionCard
import org.json.JSONObject
import org.junit.Assert.assertEquals
import org.junit.Rule
import org.junit.Test
import org.junit.runner.RunWith
import org.robolectric.RobolectricTestRunner
import org.robolectric.annotation.Config

@RunWith(RobolectricTestRunner::class)
@Config(sdk = [34])
@org.robolectric.annotation.ConscryptMode(org.robolectric.annotation.ConscryptMode.Mode.OFF)
@org.robolectric.annotation.GraphicsMode(org.robolectric.annotation.GraphicsMode.Mode.LEGACY)
class DecisionUiTest {
    @get:Rule val compose = createComposeRule()
    private fun request(state: String = "pending") = ConversationRequestItem.fromJson(JSONObject("""
        {"id":"question","method":"item/tool/requestUserInput","state":"$state","params":{
        "questions":[{"id":"choice","question":"選擇方向","options":[{"label":"方案 A","description":"保持目前方向"}]}]}}
    """))

    @Test fun explicitChoiceIsRequiredAndSubmitted() {
        var submitted: Map<String, List<String>>? = null
        compose.setContent { MaterialTheme {
            RequestInteractionCard(request(), { submitted = it }, {}, {}, {})
        } }
        compose.onNodeWithText("送出回答").assertIsNotEnabled()
        compose.onNodeWithText("方案 A").performClick()
        compose.onNodeWithText("送出回答").assertIsEnabled().performClick()
        assertEquals(listOf("方案 A"), submitted?.get("choice"))
    }

    @Test fun uncertainAnswerCannotBeBlindlyResubmitted() {
        compose.setContent { MaterialTheme {
            RequestInteractionCard(request("uncertain"), {}, {}, {}, {})
        } }
        compose.onNodeWithText("方案 A").performClick()
        compose.onNodeWithText("送達待確認，請更新狀態").assertIsNotEnabled()
    }
}
