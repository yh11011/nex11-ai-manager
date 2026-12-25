package me.nex11.aimanager.data

/** Only ordinary, unchanged questions may be replayed; the server checks answer identity. */
object AnswerDeliveryPolicy {
    fun canReplay(request: ConversationRequestItem?, originalVersion: String, originalParams: String): Boolean =
        request != null && originalVersion.isNotBlank() && request.version == originalVersion &&
            request.params.toString() == originalParams && request.method == "item/tool/requestUserInput" &&
            request.questions.none { it.isSecret } &&
            request.state in setOf("pending", "answered", "sending", "sent", "resolved")
}
