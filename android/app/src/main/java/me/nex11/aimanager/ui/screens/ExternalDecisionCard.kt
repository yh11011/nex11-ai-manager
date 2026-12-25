package me.nex11.aimanager.ui.screens

import androidx.compose.foundation.layout.*
import androidx.compose.foundation.text.selection.SelectionContainer
import androidx.compose.material3.*
import androidx.compose.runtime.*
import androidx.compose.ui.Modifier
import androidx.compose.ui.unit.dp
import me.nex11.aimanager.data.ConversationRequestItem
import org.json.JSONObject

@Composable
fun ExternalDecisionCard(request: ConversationRequestItem, onSubmit: (JSONObject) -> Unit) {
    val fields = remember(request.id) { mutableStateMapOf<String, String>() }
    var error by remember(request.id) { mutableStateOf<String?>(null) }
    Column(verticalArrangement = Arrangement.spacedBy(8.dp)) {
        Text(request.params.optString("message", "請確認這次操作"))
        if (request.method == "session/request_permission") {
            SelectionContainer { Text(request.params.optJSONObject("toolCall")?.toString(2) ?: "工具要求執行權限") }
            val options = request.params.optJSONArray("options")
            for (i in 0 until (options?.length() ?: 0)) {
                val option = options!!.getJSONObject(i)
                OutlinedButton(onClick = {
                    onSubmit(JSONObject().put("outcome", JSONObject().put("outcome", "selected")
                        .put("optionId", option.getString("optionId"))))
                }, enabled = request.state == "pending") { Text(option.optString("name", option.getString("optionId"))) }
            }
            TextButton(onClick = { onSubmit(JSONObject().put("outcome", JSONObject().put("outcome", "cancelled"))) },
                enabled = request.state == "pending") { Text("取消這次請求") }
        } else {
            val schema = request.params.optJSONObject("requestedSchema")
            val properties = schema?.optJSONObject("properties") ?: JSONObject()
            val required = schema?.optJSONArray("required")
            properties.keys().forEach { key ->
                val spec = properties.getJSONObject(key)
                val label = spec.optString("title", key)
                val choices = spec.optJSONArray("enum")
                Text(label)
                if (choices != null) {
                    for (i in 0 until choices.length()) {
                        val value = choices.get(i).toString()
                        FilterChip(selected = fields[key] == value, onClick = { fields[key] = value }, label = { Text(value) })
                    }
                } else if (spec.optString("type") == "boolean") {
                    Row {
                        FilterChip(selected = fields[key] == "true", onClick = { fields[key] = "true" }, label = { Text("是") })
                        Spacer(Modifier.width(8.dp))
                        FilterChip(selected = fields[key] == "false", onClick = { fields[key] = "false" }, label = { Text("否") })
                    }
                } else {
                    OutlinedTextField(value = fields[key].orEmpty(), onValueChange = { fields[key] = it },
                        label = { Text(label) }, modifier = Modifier.fillMaxWidth())
                }
            }
            error?.let { Text(it, color = MaterialTheme.colorScheme.error) }
            Button(enabled = request.state == "pending", onClick = {
                try {
                    val content = JSONObject()
                    properties.keys().forEach { key ->
                        val spec = properties.getJSONObject(key)
                        val value = fields[key]
                        val mandatory = (0 until (required?.length() ?: 0)).any { required!!.getString(it) == key }
                        require(!mandatory || !value.isNullOrBlank()) { "請填寫 ${spec.optString("title", key)}" }
                        if (!value.isNullOrBlank()) content.put(key, when (spec.optString("type")) {
                            "integer" -> value.toLong()
                            "number" -> value.toDouble().also { require(it.isFinite()) }
                            "boolean" -> value.toBooleanStrict()
                            "object" -> JSONObject(value)
                            "array" -> org.json.JSONArray(value)
                            else -> value
                        })
                    }
                    onSubmit(JSONObject().put("action", "accept").apply {
                        if (request.params.optString("mode") == "form" || schema != null) put("content", content)
                    })
                } catch (e: Exception) { error = e.message ?: "請檢查回答格式" }
            }) { Text("確認並送出") }
            OutlinedButton(onClick = { onSubmit(JSONObject().put("action", "decline")) },
                enabled = request.state == "pending") { Text("拒絕") }
        }
    }
}
